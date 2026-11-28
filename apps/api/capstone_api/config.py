from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, make_url

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    app_env: Literal["development", "test", "production"] = "development"
    api_service_token: str = ""
    database_url: str = ""
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "capstone"
    postgres_user: str = "capstone"
    postgres_password: str = ""
    training_result_dir: Path = Path("docs/capstone training result")
    model_bundle_dir: Path | None = None
    inference_n_jobs: int = Field(2, ge=1, le=16)
    max_source_bytes: int = Field(1048576, ge=1024, le=1048576)
    session_ttl_seconds: int = Field(604800, ge=900, le=2592000)
    remember_session_ttl_seconds: int = Field(2592000, ge=86400, le=31536000)
    chroma_host: str = "127.0.0.1"
    chroma_port: int = 8001
    chroma_ssl: bool = False
    chroma_collection: str = "capstone-knowledge"
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_revision: str = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    knowledge_path: Path = Path("docs/knowledge/corpus.json")
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    deepseek_api_key: str = ""
    llm_timeout_seconds: int = Field(60, ge=5, le=120)
    llm_max_retries: int = Field(2, ge=0, le=3)
    rag_top_k: int = Field(5, ge=1, le=8)
    rag_code_max_chars: int = Field(12000, ge=512, le=24000)
    job_lease_seconds: int = Field(120, ge=20, le=600)
    job_heartbeat_seconds: int = Field(20, ge=2, le=90)
    job_poll_seconds: float = Field(0.7, ge=0.15, le=10)

    @model_validator(mode="after")
    def validate_deployment(self):
        if self.app_env == "production" and len(self.api_service_token) < 32:
            raise ValueError("API_SERVICE_TOKEN wajib berisi minimal 32 karakter pada production")
        if self.job_heartbeat_seconds >= self.job_lease_seconds / 2:
            raise ValueError("Heartbeat worker harus lebih pendek dari separuh lease")
        if self.app_env == "production" and self.deepseek_base_url.rstrip("/") != "https://api.deepseek.com":
            raise ValueError("Gunakan URL resmi DeepSeek pada production")
        if self.database_url and make_url(self.database_url).get_backend_name() != "postgresql":
            raise ValueError("Aplikasi ini membutuhkan PostgreSQL")
        return self

    @property
    def db_url(self) -> URL:
        if self.database_url:
            parsed = make_url(self.database_url)
            return parsed.set(drivername="postgresql+psycopg")
        return URL.create(
            "postgresql+psycopg", username=self.postgres_user,
            password=self.postgres_password, host=self.postgres_host,
            port=self.postgres_port, database=self.postgres_db,
        )

    @staticmethod
    def absolute(path: Path) -> Path:
        return (ROOT / path).resolve()


@lru_cache
def settings() -> Settings:
    return Settings()

