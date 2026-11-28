import json
import threading
import time
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

from kafka import KafkaConsumer

CONSUMER_POLL_TIMEOUT_MS = 1000
RECONNECT_DELAY_SECONDS = 2.0


@dataclass(frozen=True)
class MetricPoint:
    source_timestamp: float
    value: float


@dataclass(frozen=True)
class StreamSnapshot:
    points: list[MetricPoint]
    latency_samples_ms: list[float]
    seconds_since_last_message: float | None
    connection_error: str | None


class KafkaStreamWorker:
    """Фоновый поток чтения топика Kafka с потокобезопасным кольцевым буфером."""

    def __init__(
        self,
        bootstrap_servers: Sequence[str],
        topic: str,
        group_id: str,
        value_field: str,
        buffer_size: int,
        latency_history_size: int,
    ) -> None:
        self._bootstrap_servers = list(bootstrap_servers)
        self._topic = topic
        self._group_id = group_id
        self._value_field = value_field
        self._buffer: deque[MetricPoint] = deque(maxlen=buffer_size)
        self._latency_samples_ms: deque[float] = deque(maxlen=latency_history_size)
        self._lock = threading.Lock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._last_message_monotonic: float | None = None
        self._connection_error: str | None = None

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(
            target=self._consume_until_stopped, name="kafka-consumer", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def get_snapshot(self) -> StreamSnapshot:
        with self._lock:
            seconds_since_last_message = (
                time.monotonic() - self._last_message_monotonic
                if self._last_message_monotonic is not None
                else None
            )
            return StreamSnapshot(
                points=list(self._buffer),
                latency_samples_ms=list(self._latency_samples_ms),
                seconds_since_last_message=seconds_since_last_message,
                connection_error=self._connection_error,
            )

    def _consume_until_stopped(self) -> None:
        while self._running:
            try:
                consumer = self._build_consumer()
            except Exception as error:
                self._store_connection_error(error)
                time.sleep(RECONNECT_DELAY_SECONDS)
                continue
            try:
                self._store_connection_error(None)
                self._poll_messages(consumer)
            except Exception as error:
                self._store_connection_error(error)
                time.sleep(RECONNECT_DELAY_SECONDS)
            finally:
                consumer.close()

    def _build_consumer(self) -> KafkaConsumer:
        return KafkaConsumer(
            self._topic,
            bootstrap_servers=self._bootstrap_servers,
            group_id=self._group_id,
            auto_offset_reset="latest",
            consumer_timeout_ms=CONSUMER_POLL_TIMEOUT_MS,
        )

    def _poll_messages(self, consumer: KafkaConsumer) -> None:
        while self._running:
            for message in consumer:
                if not self._running:
                    break
                self._handle_message(message)

    def _handle_message(self, message) -> None:
        try:
            payload = json.loads(message.value.decode("utf-8"))
            point = MetricPoint(
                source_timestamp=float(payload["timestamp"]),
                value=float(payload[self._value_field]),
            )
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            return
        receive_time = time.time()
        latency_ms = max(0.0, (receive_time - point.source_timestamp) * 1000.0)
        with self._lock:
            self._buffer.append(point)
            self._latency_samples_ms.append(latency_ms)
            self._last_message_monotonic = time.monotonic()

    def _store_connection_error(self, error: Exception | None) -> None:
        message = None if error is None else f"{type(error).__name__}: {error}"
        with self._lock:
            self._connection_error = message
