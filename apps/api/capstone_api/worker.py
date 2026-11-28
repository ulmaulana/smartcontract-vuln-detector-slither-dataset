from dataclasses import dataclass
from datetime import timedelta
import logging
import os
import signal
import socket
from threading import Event, Thread
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .config import settings
from .db import session
from .model import Detector
from .models import Analysis, Citation, Explanation, Job, Prediction, WorkerState, now
from .rag import RagResult, RagService

log = logging.getLogger("capstone.worker")
MAX_LEASE_ATTEMPTS = 3


@dataclass(frozen=True)
class Work:
    id: UUID
    token: UUID
    analysis_id: UUID
    kind: str
    revision: int
    source: str
    source_model_sha256: str
    predictions: list[dict]


class Worker:
    def __init__(self, detector: Detector, rag: RagService | None = None):
        self.cfg = settings()
        self.detector = detector
        self.rag = rag or RagService(self.cfg)
        self.worker_id = f"{socket.gethostname()[:36]}:{os.getpid()}:{uuid4().hex[:12]}"

    def heartbeat(self, db: Session) -> None:
        statement = insert(WorkerState).values(
            worker_id=self.worker_id, bundle_sha256=self.detector.info.sha256, last_seen=now()
        )
        db.execute(statement.on_conflict_do_update(
            index_elements=[WorkerState.worker_id], set_={"last_seen": now()}
        ))

    @staticmethod
    def revision(db: Session, analysis_id: UUID, revision: int) -> Explanation:
        return db.scalars(select(Explanation).where(
            Explanation.analysis_id == analysis_id, Explanation.revision == revision,
        )).one()

    def claim(self) -> Work | None:
        with session() as db:
            current = now()
            job = db.scalar(select(Job).where(or_(
                and_(Job.status == "queued", Job.next_run_at <= current),
                and_(Job.status == "running", Job.lease_expires_at <= current),
            )).order_by(Job.next_run_at, Job.created_at)
                .with_for_update(skip_locked=True).limit(1))
            self.heartbeat(db)
            if job is None:
                db.commit()
                return None
            analysis = db.get(Analysis, job.analysis_id, with_for_update=True)
            if job.attempt >= MAX_LEASE_ATTEMPTS:
                self.failure(db, job, analysis, "worker_lease_exhausted")
                db.commit()
                return None
            token = uuid4()
            job.status = "running"
            job.lease_owner = self.worker_id
            job.lease_token = token
            job.lease_expires_at = current + timedelta(seconds=self.cfg.job_lease_seconds)
            job.attempt += 1
            predictions = []
            if job.kind == "classify":
                analysis.classification_status = "processing"
            else:
                analysis.rag_status = "processing"
                explanation = self.revision(db, analysis.id, job.revision)
                explanation.status = "processing"
                explanation.stage = "starting"
                explanation.stage_at = current
                predictions = [
                    {"label": row.label, "score": row.score, "threshold": row.threshold}
                    for row in db.scalars(select(Prediction).where(
                        Prediction.analysis_id == analysis.id, Prediction.detected,
                    ).order_by(Prediction.label_index))
                ]
            work = Work(job.id, token, analysis.id, job.kind, job.revision, analysis.source_code,
                        analysis.model_sha256, predictions)
            db.commit()
            return work

    def renew(self, work: Work, finished: Event):
        while not finished.wait(self.cfg.job_heartbeat_seconds):
            try:
                with session() as db:
                    updated = db.execute(update(Job).where(
                        Job.id == work.id, Job.lease_token == work.token, Job.status == "running",
                        Job.lease_expires_at > now(),
                    ).values(lease_expires_at=now() + timedelta(seconds=self.cfg.job_lease_seconds)))
                    if updated.rowcount != 1:
                        return
                    self.heartbeat(db)
                    db.commit()
            except SQLAlchemyError as exc:
                log.warning("Perpanjangan lease gagal: %s", type(exc).__name__)

    def lock_current(self, db: Session, work: Work) -> Job | None:
        return db.scalar(select(Job).where(
            Job.id == work.id, Job.lease_token == work.token, Job.status == "running",
            Job.lease_expires_at > now(),
        ).with_for_update())

    @staticmethod
    def finish(job: Job, status: str, code: str | None = None):
        job.status = status
        job.error_code = code
        job.lease_owner = None
        job.lease_token = None
        job.lease_expires_at = None

    def failure(self, db: Session, job: Job, analysis: Analysis, code: str):
        if job.kind == "classify":
            analysis.classification_status = "failed"
            analysis.rag_status = "not_applicable"
            analysis.error_code = code
        else:
            explanation = self.revision(db, analysis.id, job.revision)
            explanation.status = "failed"
            explanation.stage = "done"
            explanation.stage_at = now()
            explanation.error_code = code
            analysis.rag_status = "failed"
        self.finish(job, "failed", code)

    def persist_classification(self, work: Work, predictions: list[dict]):
        with session() as db:
            job = self.lock_current(db, work)
            if job is None:
                return
            row = db.get(Analysis, work.analysis_id, with_for_update=True)
            db.add_all(Prediction(analysis_id=row.id, **item) for item in predictions)
            row.classification_status = "completed"
            # RAG waits for an explicit user request (POST /explanations).
            row.rag_status = ("not_requested" if any(item["detected"] for item in predictions)
                              else "not_applicable")
            self.finish(job, "completed")
            db.commit()

    def progress(self, work: Work, stage: str):
        """Record the live RAG stage; only the current lease holder may write it."""
        try:
            with session() as db:
                if self.lock_current(db, work) is None:
                    return
                revision = self.revision(db, work.analysis_id, work.revision)
                revision.stage = stage
                revision.stage_at = now()
                db.commit()
        except SQLAlchemyError as exc:
            log.warning("Tahap RAG gagal dicatat: %s", type(exc).__name__)

    def persist_rag(self, work: Work, result: RagResult):
        with session() as db:
            job = self.lock_current(db, work)
            if job is None:
                return
            row = db.get(Analysis, work.analysis_id, with_for_update=True)
            revision = self.revision(db, row.id, work.revision)
            revision.status = result.status
            revision.stage = "done"
            revision.stage_at = now()
            revision.items = result.items
            revision.provenance = result.provenance
            revision.error_code = result.error_code
            row.rag_status = result.status
            db.add_all(Citation(explanation_id=revision.id, **item) for item in result.citations)
            self.finish(job, "failed" if result.status == "failed" else "completed", result.error_code)
            db.commit()

    def step(self) -> bool:
        work = self.claim()
        if work is None:
            return False
        finished = Event()
        heartbeat = Thread(target=self.renew, args=(work, finished), daemon=True)
        heartbeat.start()
        failure_code = None
        try:
            if work.kind == "classify":
                if work.source_model_sha256 != self.detector.info.sha256:
                    failure_code = "model_version_changed"
                else:
                    self.persist_classification(work, self.detector.predict(work.source))
            else:
                self.persist_rag(work, self.rag.explain(
                    work.source, work.predictions, progress=lambda stage: self.progress(work, stage),
                ))
        except SQLAlchemyError:
            raise
        except Exception as exc:
            log.error("Pekerjaan %s gagal: %s", work.kind, type(exc).__name__)
            failure_code = "classification_failed" if work.kind == "classify" else "rag_failed"
        finally:
            finished.set()
            heartbeat.join(timeout=1)
        if failure_code:
            with session() as db:
                job = self.lock_current(db, work)
                if job is not None:
                    self.failure(db, job, db.get(Analysis, work.analysis_id, with_for_update=True), failure_code)
                    db.commit()
        return True


def main():
    logging.basicConfig(level=logging.INFO)
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    worker = Worker(Detector())
    log.info("Worker siap, bundle %s", worker.detector.info.sha256[:12])
    try:
        while not stop.is_set():
            try:
                busy = worker.step()
                if not busy:
                    stop.wait(worker.cfg.job_poll_seconds)
            except SQLAlchemyError as exc:
                log.warning("Database worker belum siap: %s", type(exc).__name__)
                stop.wait(2)
    finally:
        worker.rag.client.close()


if __name__ == "__main__":
    main()
