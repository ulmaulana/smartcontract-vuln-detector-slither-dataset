from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index,
    Integer, String, Text, UniqueConstraint, Uuid, false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="user", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    remember: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class LoginLimit(Base):
    __tablename__ = "login_limits"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class Analysis(Base):
    __tablename__ = "analyses"
    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key", name="uq_analysis_idempotency"),
        Index("ix_analysis_owner_created", "owner_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("analyses.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(160))
    source_code: Mapped[str] = mapped_column(Text)
    source_sha256: Mapped[str] = mapped_column(String(64))
    input_method: Mapped[str] = mapped_column(String(16))
    model_sha256: Mapped[str] = mapped_column(String(64))
    model_snapshot: Mapped[dict] = mapped_column(JSONB)
    idempotency_key: Mapped[str | None] = mapped_column(String(96))
    request_sha256: Mapped[str] = mapped_column(String(64))
    classification_status: Mapped[str] = mapped_column(String(24), default="queued")
    rag_status: Mapped[str] = mapped_column(String(32), default="pending")
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Prediction(Base):
    __tablename__ = "analysis_predictions"
    __table_args__ = (
        UniqueConstraint("analysis_id", "label_index", name="uq_analysis_label_index"),
        CheckConstraint("score >= 0 AND score <= 1", name="ck_pred_score"),
        CheckConstraint("threshold >= 0 AND threshold <= 1", name="ck_pred_threshold"),
    )
    analysis_id: Mapped[UUID] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), primary_key=True)
    label: Mapped[str] = mapped_column(String(40), primary_key=True)
    label_index: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)
    threshold: Mapped[float] = mapped_column(Float)
    detected: Mapped[bool] = mapped_column(Boolean)


class Explanation(Base):
    __tablename__ = "explanations"
    __table_args__ = (UniqueConstraint("analysis_id", "revision", name="uq_explanation_revision"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    analysis_id: Mapped[UUID] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    stage: Mapped[str | None] = mapped_column(String(32))
    stage_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items: Mapped[list] = mapped_column(JSONB, default=list)
    provenance: Mapped[dict] = mapped_column(JSONB, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Citation(Base):
    __tablename__ = "explanation_citations"
    __table_args__ = (UniqueConstraint("explanation_id", "label", "chunk_id", name="uq_explanation_citation"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    explanation_id: Mapped[UUID] = mapped_column(ForeignKey("explanations.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(40))
    chunk_id: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(240))
    url: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    distance: Mapped[float] = mapped_column(Float)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("analysis_id", "kind", "revision", name="uq_job_stage"),
        Index("ix_job_due", "status", "next_run_at"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    analysis_id: Mapped[UUID] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    lease_owner: Mapped[str | None] = mapped_column(String(80))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class WorkerState(Base):
    __tablename__ = "worker_states"
    worker_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    bundle_sha256: Mapped[str] = mapped_column(String(64))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"
    chunk_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    title: Mapped[str] = mapped_column(String(240))
    url: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    corpus_version: Mapped[str] = mapped_column(String(64))
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (UniqueConstraint("owner_id", "package_sha256", name="uq_eval_package"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    package_sha256: Mapped[str] = mapped_column(String(64))
    manifest_sha256: Mapped[str] = mapped_column(String(64))
    provenance: Mapped[dict] = mapped_column(JSONB)
    mapping: Mapped[list] = mapped_column(JSONB)
    audit: Mapped[dict] = mapped_column(JSONB)
    metrics: Mapped[dict] = mapped_column(JSONB)
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EvaluationSample(Base):
    __tablename__ = "evaluation_samples"
    __table_args__ = (UniqueConstraint("run_id", "contract_id", name="uq_eval_contract"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"), index=True)
    contract_id: Mapped[str] = mapped_column(String(120))
    source_sha256: Mapped[str] = mapped_column(String(64))
    annotation: Mapped[dict] = mapped_column(JSONB)
    annotation_source: Mapped[str] = mapped_column(Text)
    exclusion: Mapped[str | None] = mapped_column(String(80))


class EvaluationPrediction(Base):
    __tablename__ = "evaluation_predictions"
    __table_args__ = (UniqueConstraint("sample_id", "system", "label", name="uq_eval_prediction"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    sample_id: Mapped[UUID] = mapped_column(ForeignKey("evaluation_samples.id", ondelete="CASCADE"), index=True)
    system: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(64))
    predicted: Mapped[bool | None] = mapped_column(Boolean)
    score: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(80))


class RagReview(Base):
    __tablename__ = "rag_reviews"
    __table_args__ = (UniqueConstraint("reviewer_id", "case_id", name="uq_rag_case"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    explanation_id: Mapped[UUID] = mapped_column(ForeignKey("explanations.id", ondelete="CASCADE"))
    case_id: Mapped[str] = mapped_column(String(100))
    technical: Mapped[int] = mapped_column(Integer)
    grounding: Mapped[int] = mapped_column(Integer)
    relevance: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class UatPlan(Base):
    __tablename__ = "uat_plans"
    recorder_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[str] = mapped_column(String(40), primary_key=True)
    participants: Mapped[dict] = mapped_column(JSONB)
    scenarios: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class UatReview(Base):
    __tablename__ = "uat_reviews"
    __table_args__ = (UniqueConstraint("recorder_id", "participant", "version", "scenario", name="uq_uat_scoped_review"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    recorder_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    participant: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(40))
    scenario: Mapped[str] = mapped_column(String(80))
    accepted: Mapped[bool] = mapped_column(Boolean)
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

