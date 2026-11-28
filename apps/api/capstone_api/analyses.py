from datetime import date, datetime, time
from zoneinfo import ZoneInfo
from hashlib import sha256
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query
from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .auth import active_dep, db_dep
from .errors import error
from .model import LABELS, bundle_info
from .models import Analysis, Citation, Explanation, Job, Prediction, now
from .schemas import (
    AnalysisDetail, AnalysisList, AnalysisListItem, AnalysisSummary,
    ExplanationResponse, SourceInput,
)

router = APIRouter(prefix="/analyses", tags=["analisis"])
idem_header = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96,
                                          pattern=r"^[A-Za-z0-9._-]+$")]


def owned(db: Session, owner: UUID, analysis_id: UUID, lock: bool = False) -> Analysis:
    query = select(Analysis).where(Analysis.id == analysis_id, Analysis.owner_id == owner)
    if lock:
        query = query.with_for_update()
    row = db.scalar(query)
    if not row:
        raise error(404, "analysis_not_found", "Analisis tidak ditemukan")
    return row


def create(db: Session, owner: UUID, body: SourceInput, key: str | None,
           parent_id: UUID | None = None) -> Analysis:
    request = {**body.model_dump(), "parent_id": str(parent_id) if parent_id else None}
    request_hash = sha256(json.dumps(request, sort_keys=True).encode("utf-8")).hexdigest()
    if key:
        existing = db.scalar(select(Analysis).where(
            Analysis.owner_id == owner, Analysis.idempotency_key == key,
        ))
        if existing:
            if existing.request_sha256 != request_hash:
                raise error(409, "idempotency_conflict", "Kunci pengiriman sudah dipakai untuk input lain")
            return existing
    try:
        info = bundle_info()
    except (OSError, ValueError, KeyError) as exc:
        raise error(503, "model_unavailable", "Bundle model belum tersedia") from exc
    statement = insert(Analysis).values(
        owner_id=owner, parent_id=parent_id, **body.model_dump(),
        source_sha256=sha256(body.source_code.encode("utf-8")).hexdigest(),
        model_sha256=info.sha256, model_snapshot=info.public(),
        idempotency_key=key, request_sha256=request_hash,
    )
    if key:
        statement = statement.on_conflict_do_nothing(constraint="uq_analysis_idempotency")
    row_id = db.scalar(statement.returning(Analysis.id))
    if row_id is None:
        existing = db.scalar(select(Analysis).where(
            Analysis.owner_id == owner, Analysis.idempotency_key == key
        ))
        if existing is None or existing.request_sha256 != request_hash:
            raise error(409, "idempotency_conflict", "Kunci pengiriman sudah dipakai untuk input lain")
        return existing
    db.add(Job(analysis_id=row_id, kind="classify"))
    row = db.get(Analysis, row_id)
    db.commit()
    return row


@router.post("", status_code=202, response_model=AnalysisSummary)
def submit(body: SourceInput, auth: active_dep, db: db_dep, key: idem_header = None):
    return create(db, auth.user.id, body, key)


@router.get("", response_model=AnalysisList)
def history(
    auth: active_dep, db: db_dep, q: str = Query("", max_length=160),
    page: int = Query(1, ge=1, le=100000), limit: int = Query(20, ge=1, le=100),
    status: str | None = Query(None, pattern="^(queued|processing|completed|failed)$"),
    label: str | None = Query(None), date_from: date | None = Query(None),
    date_to: date | None = Query(None),
):
    if label and label not in LABELS:
        raise error(422, "unknown_label", "Kategori tidak dikenal")
    if date_from and date_to and date_from > date_to:
        raise error(422, "invalid_dates", "Tanggal mulai harus mendahului tanggal akhir")
    conditions = [Analysis.owner_id == auth.user.id]
    if q.strip():
        conditions.append(Analysis.filename.icontains(q.strip(), autoescape=True))
    if status:
        conditions.append(Analysis.classification_status == status)
    if date_from:
        conditions.append(Analysis.created_at >= datetime.combine(date_from, time.min, ZoneInfo("Asia/Jakarta")))
    if date_to:
        conditions.append(Analysis.created_at <= datetime.combine(date_to, time.max, ZoneInfo("Asia/Jakarta")))
    if label:
        conditions.append(exists().where(
            Prediction.analysis_id == Analysis.id, Prediction.label == label, Prediction.detected,
        ))
    detected = select(func.count()).where(
        Prediction.analysis_id == Analysis.id, Prediction.detected,
    ).scalar_subquery()
    total = db.scalar(select(func.count()).select_from(Analysis).where(*conditions))
    rows = db.execute(select(Analysis, detected.label("detected_count")).where(*conditions)
                      .order_by(Analysis.created_at.desc(), Analysis.id.desc())
                      .offset((page - 1) * limit).limit(limit)).all()
    return {
        "items": [AnalysisListItem(**AnalysisSummary.model_validate(row).model_dump(),
                                  detected_count=count) for row, count in rows],
        "total": total, "page": page, "limit": limit,
    }


@router.get("/{analysis_id}", response_model=AnalysisDetail)
def detail(analysis_id: UUID, auth: active_dep, db: db_dep):
    row = owned(db, auth.user.id, analysis_id)
    predictions = db.scalars(select(Prediction).where(Prediction.analysis_id == row.id)
                            .order_by(Prediction.label_index)).all()
    revisions = db.scalars(select(Explanation).where(Explanation.analysis_id == row.id)
                          .order_by(Explanation.revision.desc())).all()
    citations: dict[UUID, list] = {}
    if revisions:
        for citation in db.scalars(select(Citation).where(
            Citation.explanation_id.in_([revision.id for revision in revisions])
        ).order_by(Citation.label, Citation.distance, Citation.chunk_id)):
            citations.setdefault(citation.explanation_id, []).append(citation)
    return AnalysisDetail(
        **AnalysisSummary.model_validate(row).model_dump(),
        source_code=row.source_code, source_sha256=row.source_sha256, input_method=row.input_method,
        model_sha256=row.model_sha256, model_snapshot=row.model_snapshot, error_code=row.error_code,
        predictions=predictions,
        explanations=[ExplanationResponse(
            id=rev.id, revision=rev.revision, status=rev.status, stage=rev.stage,
            stage_at=rev.stage_at, items=rev.items,
            provenance=rev.provenance, citations=citations.get(rev.id, []),
            error_code=rev.error_code, created_at=rev.created_at,
        ) for rev in revisions],
    )


@router.post("/{analysis_id}/rerun", status_code=202, response_model=AnalysisSummary)
def rerun(analysis_id: UUID, auth: active_dep, db: db_dep, key: idem_header = None):
    parent = owned(db, auth.user.id, analysis_id)
    body = SourceInput(filename=parent.filename, source_code=parent.source_code,
                       input_method=parent.input_method)
    return create(db, auth.user.id, body, key, parent.id)


@router.post("/{analysis_id}/explanations", status_code=202, response_model=AnalysisSummary)
@router.post("/{analysis_id}/explanations/retry", status_code=202, response_model=AnalysisSummary)
def request_explanation(analysis_id: UUID, auth: active_dep, db: db_dep):
    """Queue a new explanation revision. RAG only runs when the user asks for it."""
    row = owned(db, auth.user.id, analysis_id, lock=True)
    if row.classification_status != "completed" or row.rag_status == "not_applicable":
        raise error(409, "rag_not_applicable", "Belum ada temuan untuk dijelaskan")
    if row.rag_status in {"pending", "processing"}:
        raise error(409, "rag_active", "Penjelasan sedang diproses")
    latest = db.scalar(select(func.max(Explanation.revision)).where(Explanation.analysis_id == row.id))
    revision = (latest or 0) + 1
    row.rag_status = "pending"
    row.updated_at = now()
    db.add_all([
        Explanation(analysis_id=row.id, revision=revision, stage="queued", stage_at=now()),
        Job(analysis_id=row.id, kind="rag", revision=revision),
    ])
    db.commit()
    return row
