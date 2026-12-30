from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .errors import error
from .source_check import is_scannable


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def email_format(cls, value: str) -> str:
        import re

        email = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_\x60{|}~-]{1,64}@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}", email):
            raise ValueError("Alamat email tidak valid")
        if ".." in email or email.startswith(".") or ".@" in email:
            raise ValueError("Alamat email tidak valid")
        return email


class Profile(Input):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Nama memuat karakter yang tidak valid")
        return value


class Register(Credentials, Profile):
    pass


class Login(Credentials):
    remember: bool = False


class ChangePassword(Input):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    email: str
    role: str


class LoginResponse(BaseModel):
    user: UserResponse
    token: str
    expires_at: datetime
    remember: bool


class SourceInput(Input):
    filename: str
    source_code: str
    input_method: Literal["upload", "paste"]

    @field_validator("filename", mode="before")
    @classmethod
    def strip_filename(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("filename")
    @classmethod
    def valid_filename(cls, value: str) -> str:
        if (not 5 <= len(value) <= 160 or not value.lower().endswith(".sol")
                or any(c in value for c in ("/", "\\", ":"))
                or any(ord(c) < 32 or ord(c) == 127 for c in value)):
            raise ValueError("Gunakan nama file Solidity dengan ekstensi .sol")
        return value

    @field_validator("source_code")
    @classmethod
    def valid_source(cls, value: str) -> str:
        from .config import settings

        if not value.strip():
            raise ValueError("Kode Solidity masih kosong")
        if any(ord(char) < 32 and char not in "\r\n\t" for char in value):
            raise ValueError("Input harus berupa teks Solidity UTF-8")
        try:
            size = len(value.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise ValueError("Input harus berupa teks Solidity UTF-8") from exc
        if size > settings().max_source_bytes:
            raise error(413, "source_too_large", "Ukuran kode melebihi batas yang diizinkan")
        if not is_scannable(value):
            raise error(422, "unclosed_source",
                        "Kode memuat banyak string atau komentar yang tidak ditutup. Periksa kembali kode Solidity.")
        return value


class PredictionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    label: str
    label_index: int
    score: float
    threshold: float
    detected: bool


class CitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    label: str
    chunk_id: str
    title: str
    url: str
    excerpt: str
    content_sha256: str
    distance: float


class ExplanationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    revision: int
    status: str
    stage: str | None = None
    stage_at: datetime | None = None
    items: list[dict]
    provenance: dict
    citations: list[CitationResponse]
    error_code: str | None
    created_at: datetime


class AnalysisSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    filename: str
    parent_id: UUID | None
    classification_status: str
    rag_status: str
    created_at: datetime
    updated_at: datetime


class AnalysisListItem(AnalysisSummary):
    detected_count: int


class AnalysisList(BaseModel):
    items: list[AnalysisListItem]
    total: int
    page: int
    limit: int


class AnalysisDetail(AnalysisSummary):
    source_code: str
    source_sha256: str
    input_method: str
    model_sha256: str
    model_snapshot: dict
    error_code: str | None
    predictions: list[PredictionResponse]
    explanations: list[ExplanationResponse]
