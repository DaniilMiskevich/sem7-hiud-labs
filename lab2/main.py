import asyncio
import logging
import signal
import sys

from pymongo import AsyncMongoClient

from config import load_config
from pipeline import MongoBulkPersister
from worker import OpenFoodFactsPoller, ReconnectingSourceWorker

logger = logging.getLogger("main")


def configure_logging(level: str) -> None:
    # На Windows stdout по умолчанию в консольной кодировке (cp1251/cp866):
    # названия продуктов с не-латинскими символами (CJK, эмодзи) в нее не
    # кодируются, и logging падает с "--- Logging error ---". Форсируем UTF-8
    # с заменой некодируемых символов вместо исключения; PowerShell перенаправляет
    # корректно (при просмотре через Get-Content файл читается как есть).
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        stream=sys.stdout,
    )


async def run_service() -> None:
    config = load_config()
    configure_logging(config.logging.level)
    logger.info("Запуск сервиса потокового сбора данных (вариант 18, Open Food Facts)")

    shutdown = asyncio.Event()
    install_signal_handlers(shutdown)

    event_queue = asyncio.Queue(maxsize=config.batching.queue_max_size)

    mongo_client = AsyncMongoClient(config.mongodb.uri)
    collection = mongo_client[config.mongodb.database][config.mongodb.collection]

    persister = MongoBulkPersister(
        collection=collection,
        batch_size=config.batching.batch_size,
        flush_interval=config.batching.flush_interval_seconds,
        retry_attempts=config.batching.write_retry_attempts,
        retry_base_delay=config.batching.write_retry_base_delay_seconds,
    )

    poller = OpenFoodFactsPoller(settings=config.source, queue=event_queue)
    source_worker = ReconnectingSourceWorker(
        poller=poller,
        base_delay=config.source.retry_base_delay_seconds,
        max_delay=config.source.retry_max_delay_seconds,
    )

    tasks = [
        asyncio.create_task(source_worker.run(shutdown), name="source-worker"),
        asyncio.create_task(persister.run(event_queue, shutdown), name="bulk-persister"),
    ]

    await shutdown.wait()
    logger.info("Получен сигнал остановки, завершение после сброса буферов")
    await asyncio.gather(*tasks)
    await mongo_client.close()
    logger.info("Сервис остановлен")


def install_signal_handlers(shutdown: asyncio.Event) -> None:
    for signal_name in ("SIGINT", "SIGTERM"):
        if not hasattr(signal, signal_name):
            continue
        sig = getattr(signal, signal_name)
        try:
            asyncio.get_running_loop().add_signal_handler(sig, shutdown.set)
        except NotImplementedError:
            # Windows (Proactor-цикл): цикловой API не реализован, ставим
            # обработчик через signal.signal. Он выполняется вне контекста
            # цикла, поэтому будим событие через call_soon_threadsafe.
            # SIGINT ловится как Ctrl+C в консоли и стоп-сигнал от SCM/nssm;
            # SIGTERM на Windows не доставляется — обработчик безвреден.
            loop = asyncio.get_running_loop()
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(shutdown.set))


if __name__ == "__main__":
    try:
        asyncio.run(run_service())
    except KeyboardInterrupt:
        pass
