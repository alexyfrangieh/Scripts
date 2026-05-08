from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    environment: Literal["local", "dev", "prod"] = Field(default="local", env="RENDEZVOUS_ENV")
    database_url: str = Field(
        default="postgresql+asyncpg://rendezvous:rendezvous@localhost/rendezvous",
        env="RENDEZVOUS_DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", env="RENDEZVOUS_REDIS_URL")
    log_level: str = Field(default="INFO", env="RENDEZVOUS_LOG_LEVEL")
    lease_ttl_seconds: int = Field(default=19 * 60, env="RENDEZVOUS_LEASE_TTL_S")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings = get_settings()
