import asyncio
import logging

from pymongo import UpdateOne
from pymongo.errors import AutoReconnect, BulkWriteError, ServerSelectionTimeoutError
from pymongo.results import BulkWriteResult

logger = logging.getLogger(__name__)


class MongoBulkPersister:
    def __init__(self, collection, batch_size: int, flush_interval: float,
                 retry_attempts: int, retry_base_delay: float):
        self.collection = collection
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self.retry_attempts = retry_attempts
        self.retry_base_delay = retry_base_delay

    async def run(self, queue: asyncio.Queue, shutdown: asyncio.Event) -> None:
        batch: list[dict] = []
        loop = asyncio.get_running_loop()
        last_flush = loop.time()

        while not (shutdown.is_set() and queue.empty() and not batch):
            timeout = max(0.1, self.flush_interval - (loop.time() - last_flush))
            try:
                event = await asyncio.wait_for(queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                event = None

            if event is not None:
                batch.append(event)
                queue.task_done()

            elapsed_since_flush = loop.time() - last_flush
            should_flush_by_size = len(batch) >= self.batch_size
            should_flush_by_time = bool(batch) and elapsed_since_flush >= self.flush_interval

            if should_flush_by_size or should_flush_by_time:
                await self.flush_batch(batch)
                batch.clear()
                last_flush = loop.time()

        if batch:
            await self.flush_batch(batch)

    async def flush_batch(self, batch: list[dict]) -> None:
        operations = [
            UpdateOne(
                # Фильтр upsert на шардированной коллекции обязан содержать
                # полный ключ шардирования — иначе mongos не может решить,
                # на какой шард маршрутизировать потенциальную вставку, и
                # возвращает ошибку 61 (could not extract exact shard key).
                # Значения ключа дублируют $setOnInsert, поэтому поведение
                # на не-шардированной коллекции не меняется.
                {"_id": document["_id"],
                 "category_id": document["category_id"],
                 "modified_at": document["modified_at"]},
                {"$setOnInsert": document},
                upsert=True,
            )
            for document in batch
        ]
        result = await self.write_with_retries(operations)
        if result is not None:
            persisted = result.upserted_count + result.inserted_count
            logger.info("Пакет записан в MongoDB: %d операций, %d новых документов",
                        len(operations), persisted)

    async def write_with_retries(self, operations: list[UpdateOne]) -> BulkWriteResult | None:
        for attempt in range(1, self.retry_attempts + 1):
            try:
                return await self.collection.bulk_write(operations, ordered=False)
            except BulkWriteError as bulk_error:
                # Ошибки уровня документа (например, код 61 — upsert без ключа
                # шардирования) детерминированы: повтор даст тот же результат,
                # поэтому ретраи не выполняются.
                logger.error("Отклонено сервером (ошибок: %d, коды %s), пакет из %d документов потерян",
                             len(bulk_error.details.get("writeErrors", [])),
                             sorted({we.get("code") for we in bulk_error.details.get("writeErrors", [])}),
                             len(operations))
                return None
            except (AutoReconnect, ServerSelectionTimeoutError, TimeoutError) as transient_error:
                delay = min(self.retry_base_delay * 2 ** (attempt - 1), 30.0)
                logger.error("Сбой записи (попытка %d/%d): %s; пауза %.1f с",
                             attempt, self.retry_attempts, transient_error, delay)
                if attempt == self.retry_attempts:
                    logger.error("Пакет из %d документов потерян после %d попыток",
                                 len(operations), self.retry_attempts)
                    return None
                await asyncio.sleep(delay)
        return None
