import asyncio
import logging

import aiohttp
from aiohttp import ClientError, ClientTimeout

from config import SourceSettings
from models import ProductRecord

logger = logging.getLogger(__name__)


class OpenFoodFactsPoller:
    def __init__(self, settings: SourceSettings, queue: asyncio.Queue):
        self.settings = settings
        self.queue = queue
        self.session: aiohttp.ClientSession | None = None

    async def run(self, shutdown: asyncio.Event) -> None:
        request_timeout = ClientTimeout(total=self.settings.request_timeout_seconds)
        async with aiohttp.ClientSession(
            timeout=request_timeout,
            headers={"User-Agent": self.settings.user_agent},
        ) as session:
            self.session = session
            while not shutdown.is_set():
                await self.poll_once_safely()
                try:
                    await asyncio.wait_for(shutdown.wait(),
                                           timeout=self.settings.poll_interval_seconds)
                except asyncio.TimeoutError:
                    pass
        self.session = None

    async def poll_once_safely(self) -> None:
        try:
            await self.poll_with_session()
        except (ClientError, asyncio.TimeoutError, ValueError) as poll_error:
            logger.warning("Сбой опроса источника: %s", poll_error)

    async def poll_with_session(self) -> None:
        if self.session is not None:
            await self.poll_all_pages()
            return
        request_timeout = ClientTimeout(total=self.settings.request_timeout_seconds)
        async with aiohttp.ClientSession(
            timeout=request_timeout,
            headers={"User-Agent": self.settings.user_agent},
        ) as session:
            self.session = session
            await self.poll_all_pages()
        self.session = None

    async def poll_all_pages(self) -> None:
        received_count = 0
        for page_number in range(1, self.settings.pages_per_poll + 1):
            payload = await self.fetch_page(page_number)
            products = self.extract_products(payload)
            for raw_product in products:
                await self.enqueue_raw_product(raw_product)
            received_count += len(products)
        if received_count:
            logger.info("Принято %d продуктов за цикл опроса", received_count)

    async def fetch_page(self, page_number: int) -> dict:
        query_params = {**self.settings.query, "page": str(page_number)}
        async with self.session.get(self.settings.url, params=query_params) as response:
            response.raise_for_status()
            return await response.json()

    async def enqueue_raw_product(self, raw_product: dict) -> None:
        try:
            record = ProductRecord.from_raw_product(raw_product)
        except Exception as validation_error:
            logger.warning("Отбракован некорректный продукт: %s (%s)",
                           raw_product.get("code"), validation_error)
            return
        if self.queue.full():
            logger.warning("Очередь переполнена, событие отброшено (backpressure)")
            return
        await self.queue.put(record.model_dump(by_alias=True))

    @staticmethod
    def extract_products(payload: dict) -> list[dict]:
        if not isinstance(payload, dict):
            raise ValueError("Ожидался JSON-объект, получено: %r" % type(payload).__name__)
        products = payload.get("products", [])
        return products if isinstance(products, list) else []


class ReconnectingSourceWorker:
    def __init__(self, poller: OpenFoodFactsPoller, base_delay: float, max_delay: float):
        self.poller = poller
        self.base_delay = base_delay
        self.max_delay = max_delay

    async def run(self, shutdown: asyncio.Event) -> None:
        backoff_delay = self.base_delay
        while not shutdown.is_set():
            try:
                await self.poller.run(shutdown)
                backoff_delay = self.base_delay
            except Exception as critical_error:
                logger.error("Критический сбой воркера (%s). Повтор через %.0f с",
                             critical_error, backoff_delay)
                await asyncio.sleep(backoff_delay)
                backoff_delay = min(backoff_delay * 2, self.max_delay)
