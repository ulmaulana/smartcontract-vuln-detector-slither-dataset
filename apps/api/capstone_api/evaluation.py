from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import Field
from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import active_dep, db_dep, researcher_dep
from .benchmark import Package, audit, canonical_hash, metrics, validate_runner
from .errors import error
from .models import (
    Analysis, EvaluationPrediction, EvaluationRun, EvaluationSample, Explanation,
    RagReview, UatPlan, UatReview,
)
from .schemas import Input

router = APIRouter(prefix="/evaluations", tags=["evaluasi"])
UAT_SCENARIOS = {
    "auth": "Daftar atau masuk",
    "upload": "Unggah file Solidity",
    "paste": "Tempel source Solidity",
    "predictions": "Baca hasil deteksi",
    "mitigation": "Baca mitigasi dan referensi",
    "history": "Buka riwayat analisis",
    "comparison": "Baca laporan perbandingan",
    "error": "Tangani input atau proses yang gagal",
}


class RagReviewInput(Input):
    explanation_id: UUID
    case_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9._:-]+$")
    technical: int = Field(ge=0, le=2)
    grounding: int = Field(ge=0, le=2)
    relevance: int = Field(ge=0, le=2)
    comment: str = Field(default="", max_length=5000)


ParticipantCode = Annotated[str, Field(pattern=r"^[a-zA-Z0-9._:-]{1,100}$")]
UatVersion = Annotated[str, Field(pattern=r"^[a-zA-Z0-9._:-]{1,40}$")]


class UatPlanInput(Input):
    version: UatVersion
    participants: dict[ParticipantCode, Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        min_length=1, max_length=1000,
    )


class UatReviewInput(Input):
    participant: ParticipantCode
    version: UatVersion
    scenario: str = Field(pattern="^(" + "|".join(UAT_SCENARIOS) + ")$")
    accepted: bool
    comment: str = Field(default="", max_length=5000)


def store_package(db: Session, owner: UUID, package: Package) -> EvaluationRun:
    cohort = package.cohort
    audit_data = audit(cohort)
    if not audit_data["included"]:
        raise ValueError("Common test kosong setelah audit overlap")
    runs = {system: validate_runner(cohort, audit_data, getattr(package, system), system)
            for system in ("capstone", "eh")}
    package_hash = canonical_hash(package.model_dump(mode="json"))
    existing = db.scalar(select(EvaluationRun).where(
        EvaluationRun.owner_id == owner, EvaluationRun.package_sha256 == package_hash
    ))
    if existing:
        return existing
    run = EvaluationRun(
        owner_id=owner, title=cohort.title, package_sha256=package_hash,
        manifest_sha256=audit_data["manifest_sha256"], mapping=[item.model_dump() for item in cohort.mapping],
        provenance={
            "annotation": cohort.annotation_provenance,
            **{system: getattr(package, system).model_dump(exclude={"results"}) for system in runs},
        },
        audit=audit_data, metrics=metrics(cohort, runs),
    )
    db.add(run)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(EvaluationRun).where(
            EvaluationRun.owner_id == owner, EvaluationRun.package_sha256 == package_hash
        ))
        if existing:
            return existing
        raise
    exclusions = {item["contract_id"]: item["reason"] for item in audit_data["excluded"]}
    samples = {}
    for contract in cohort.contracts:
        row = EvaluationSample(
            run_id=run.id, contract_id=contract.contract_id, source_sha256=contract.source_sha256,
            annotation=contract.annotation, annotation_source=contract.annotation_source,
            exclusion=exclusions.get(contract.contract_id),
        )
        samples[contract.contract_id] = row
    db.add_all(samples.values())
    db.flush()
    outcomes = []
    for system, rows in runs.items():
        for contract_id, result in rows.items():
            for category in cohort.mapping:
                label = getattr(category, f"{system}_label")
                pred = result.predictions.get(label)
                outcomes.append(EvaluationPrediction(
                    sample_id=samples[contract_id].id, system=system, label=label,
                    status=result.status, duration_ms=result.duration_ms, error_code=result.error_code,
                    predicted=pred.detected if pred else None, score=pred.score if pred else None,
                ))
    db.add_all(outcomes)
    db.commit()
    return run


def visible(auth):
    return or_(
        EvaluationRun.published,
        and_(EvaluationRun.owner_id == auth.user.id, auth.user.role == "researcher"),
    )


def summary(run: EvaluationRun) -> dict:
    return {
        "id": run.id, "title": run.title, "manifest_sha256": run.manifest_sha256,
        "created_at": run.created_at, "published": run.published,
        "contract_count": run.audit["included_count"],
    }


@router.get("")
def list_runs(auth: active_dep, db: db_dep, page: int = Query(1, ge=1, le=10000)):
    condition = visible(auth)
    rows = db.scalars(select(EvaluationRun).where(condition)
                     .order_by(desc(EvaluationRun.created_at), EvaluationRun.id).limit(30)
                     .offset((page - 1) * 30)).all()
    return {"items": [summary(row) for row in rows],
            "total": db.scalar(select(func.count()).select_from(EvaluationRun).where(condition)),
            "page": page, "limit": 30}


@router.get("/reviews")
def reviews(auth: researcher_dep, db: db_dep):
    by_case = select(
        RagReview.case_id.label("case_id"),
        func.avg(RagReview.technical).label("technical"),
        func.avg(RagReview.grounding).label("grounding"),
        func.avg(RagReview.relevance).label("relevance"),
    ).where(RagReview.reviewer_id == auth.user.id).group_by(RagReview.case_id).subquery()
    count, technical, grounding, relevance = db.execute(select(
        func.count(), func.avg(by_case.c.technical), func.avg(by_case.c.grounding),
        func.avg(by_case.c.relevance),
    )).one()
    rows = db.execute(select(
        UatReview.version, func.count(), func.count().filter(UatReview.accepted),
    ).where(UatReview.recorder_id == auth.user.id).group_by(UatReview.version)).all()
    recorded = {version: (total, accepted) for version, total, accepted in rows}
    plans = db.scalars(select(UatPlan).where(UatPlan.recorder_id == auth.user.id)
                       .order_by(UatPlan.created_at.desc())).all()
    uat = []
    for plan in plans:
        total, accepted = recorded.get(plan.version, (0, 0))
        expected = len(plan.participants) * len(plan.scenarios)
        uat.append({
            "version": plan.version, "recorded": total, "accepted": accepted,
            "participants": len(plan.participants), "expected": expected,
            "acceptance": accepted / expected if total == expected else None,
        })
    return {
        "rag": {
            "cases": count, "target_cases": 30, "target_per_dimension": 1.5,
            "technical": technical, "grounding": grounding, "relevance": relevance,
        },
        "uat": uat,
        "scenarios": UAT_SCENARIOS,
    }


@router.get("/{run_id}")
def run_detail(run_id: UUID, auth: active_dep, db: db_dep,
               page: int = Query(1, ge=1, le=10000)):
    run = db.scalar(select(EvaluationRun).where(EvaluationRun.id == run_id, visible(auth)))
    if not run:
        raise error(404, "evaluation_not_found", "Laporan evaluasi tidak ditemukan")
    samples = db.scalars(select(EvaluationSample).where(EvaluationSample.run_id == run.id)
                         .order_by(EvaluationSample.contract_id).offset((page - 1) * 25).limit(25)).all()
    outcomes = {}
    if samples:
        for item in db.scalars(select(EvaluationPrediction)
                               .where(EvaluationPrediction.sample_id.in_([sample.id for sample in samples]))
                               .order_by(EvaluationPrediction.system, EvaluationPrediction.label)):
            outcomes.setdefault(item.sample_id, []).append({
                "system": item.system, "label": item.label, "status": item.status,
                "predicted": item.predicted, "score": item.score, "duration_ms": item.duration_ms,
                "error_code": item.error_code,
            })
    return {**summary(run), "mapping": run.mapping, "metrics": run.metrics,
            "provenance": run.provenance,
            "audit": {key: run.audit[key] for key in (
                "included_count", "excluded_count", "split_manifests", "policy",
            )},
            "samples": [{
                "contract_id": sample.contract_id, "source_sha256": sample.source_sha256,
                "annotation": sample.annotation, "annotation_source": sample.annotation_source,
                "exclusion": sample.exclusion, "predictions": outcomes.get(sample.id, []),
            } for sample in samples],
            "page": page, "limit": 25}


@router.post("/import", status_code=201)
def import_run(body: Package, auth: researcher_dep, db: db_dep):
    try:
        row = store_package(db, auth.user.id, body)
    except (ValueError, OSError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Bundle capstone tidak tersedia"
        raise error(422, "invalid_evaluation_package", message) from exc
    return summary(row)


def commit_review(db: Session, row):
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise error(409, "review_exists", "Penilaian untuk kasus atau skenario ini sudah tersimpan") from exc
    return {"id": row.id, "created_at": row.created_at}


@router.post("/rag-reviews", status_code=201)
def rag_review(body: RagReviewInput, auth: researcher_dep, db: db_dep):
    row = db.scalar(select(Explanation).join(Analysis, Analysis.id == Explanation.analysis_id).where(
        Explanation.id == body.explanation_id, Analysis.owner_id == auth.user.id,
        Explanation.status == "completed",
    ))
    if row is None:
        raise error(404, "explanation_not_found", "Revisi penjelasan selesai tidak ditemukan di akun ini")
    return commit_review(db, RagReview(reviewer_id=auth.user.id, **body.model_dump()))


@router.post("/uat-reviews", status_code=201)
def uat_review(body: UatReviewInput, auth: researcher_dep, db: db_dep):
    plan = db.get(UatPlan, (auth.user.id, body.version))
    if plan is None:
        raise error(409, "uat_plan_required", "Tetapkan protokol UAT untuk versi ini terlebih dahulu")
    if body.participant not in plan.participants or body.scenario not in plan.scenarios:
        raise error(422, "outside_uat_plan", "Kode partisipan atau skenario di luar protokol UAT")
    return commit_review(db, UatReview(recorder_id=auth.user.id, **body.model_dump()))
