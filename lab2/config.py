import os
import tomllib
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.toml"


class SourceSettings(BaseModel):
    url: str
    user_agent: str
    poll_interval_seconds: float = 10.0
    pages_per_poll: int = 2
    request_timeout_seconds: float = 20.0
    retry_base_delay_seconds: float = 1.0
    retry_max_delay_seconds: float = 60.0
    query: dict[str, str] = Field(default_factory=dict)


class MongoDbSettings(BaseModel):
    uri: str
    database: str
    collection: str


class BatchingSettings(BaseModel):
    queue_max_size: int = 5000
    batch_size: int = 100
    flush_interval_seconds: float = 3.0
    write_retry_attempts: int = 3
    write_retry_base_delay_seconds: float = 1.0


class LoggingSettings(BaseModel):
    level: str = "INFO"


class AppConfig(BaseModel):
    source: SourceSettings
    mongodb: MongoDbSettings
    batching: BatchingSettings = Field(default_factory=BatchingSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)


def load_config(config_path: Path | None = None) -> AppConfig:
    # Путь к конфигурации: аргумент > переменная окружения LAB2_CONFIG_PATH >
    # config.toml рядом с кодом. Переменная позволяет запускать сервис с
    # другим набором параметров (например, отладочным), не трогая рабочий файл.
    path = config_path or Path(os.environ.get("LAB2_CONFIG_PATH", "") or DEFAULT_CONFIG_PATH)
    with open(path, "rb") as config_file:
        raw_config = tomllib.load(config_file)
    return AppConfig.model_validate(raw_config)
