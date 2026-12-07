from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_", env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://rag@localhost:5432/rag"
    jwt_secret: SecretStr = SecretStr("")
    allow_registration: bool = True
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:1.5b"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    reranker_model: str = ""
    max_upload_bytes: int = Field(10_000_000, ge=1024, le=50_000_000)
    ollama_timeout: float = Field(60, gt=0, le=300)
    context_window: int = Field(4096, ge=2048, le=32768)
    max_output_tokens: int = Field(512, ge=64, le=1024)
    rate_per_minute: int = Field(60, ge=1)
    retention_days: int = Field(90, ge=1)


@lru_cache
def settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
