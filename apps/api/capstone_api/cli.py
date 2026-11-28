import argparse
import json
from pathlib import Path
from time import perf_counter
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select

from .benchmark import Cohort, Package, RunnerResults, audit, fingerprint
from .config import settings
from .db import session
from .evaluation import UAT_SCENARIOS, UatPlanInput, store_package
from .model import Detector
from .models import EvaluationRun, UatPlan, User


def load(path: Path, schema):
    return schema.model_validate_json(path.read_bytes())


def write(path: Path, payload: dict):
    if path.exists():
        raise ValueError(f"File keluaran sudah ada: {path}")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def predictions(cohort: Cohort, checked: dict) -> RunnerResults:
    if not checked["included_count"]:
        raise ValueError("Common test kosong setelah audit")
    detector = Detector()
    included = {row["contract_id"] for row in checked["included"]}
    mapped = {item.capstone_label for item in cohort.mapping}
    results = []
    for contract in cohort.contracts:
        if contract.contract_id not in included:
            continue
        start = perf_counter()
        try:
            found = {row["label"]: {"detected": row["detected"], "score": row["score"]}
                     for row in detector.predict(contract.source_code) if row["label"] in mapped}
            data = {"status": "ok", "predictions": found}
        except Exception:
            data = {"status": "failed", "error_code": "classification_failed"}
        results.append({
            **data, "contract_id": contract.contract_id, "source_sha256": contract.source_sha256,
            "duration_ms": round((perf_counter() - start) * 1000),
        })
    return RunnerResults(
        system="capstone", artifact_sha256=detector.info.sha256, manifest_sha256=checked["manifest_sha256"],
        runner_version="capstone-api/1.0.0 (TF-IDF + XGBoost 3.0.5)",
        preprocessing="comparison_pipeline._prediction_features dari bundle asli, CSR float32, threshold validation",
        results=results,
    )


def researcher(db, email):
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise ValueError("Akun tidak ditemukan. Daftarkan akun terlebih dahulu.")
    return user


def main():
    parser = argparse.ArgumentParser(description="Administrasi dan common test Capstone")
    sub = parser.add_subparsers(dest="command", required=True)
    grant = sub.add_parser("grant-researcher")
    grant.add_argument("email")
    indexing = sub.add_parser("index-knowledge")
    indexing.set_defaults(command="index-knowledge")

    for command in ("cohort-schema", "runner-schema", "package-schema"):
        schema = sub.add_parser(command)
        schema.add_argument("output", type=Path)
    split = sub.add_parser("fingerprint-split")
    split.add_argument("system", choices=["capstone", "eh"])
    split.add_argument("split", choices=["train", "validation"])
    split.add_argument("artifact_sha256")
    split.add_argument("source_record")
    split.add_argument("sources", type=Path, help="Folder file Solidity dari split yang asli")
    split.add_argument("output", type=Path)
    for command in ("audit", "predict-capstone"):
        stage = sub.add_parser(command)
        stage.add_argument("cohort", type=Path)
        stage.add_argument("output", type=Path)
    pack = sub.add_parser("package")
    pack.add_argument("cohort", type=Path)
    pack.add_argument("capstone", type=Path)
    pack.add_argument("eh", type=Path)
    pack.add_argument("output", type=Path)
    importer = sub.add_parser("import")
    importer.add_argument("email")
    importer.add_argument("package", type=Path)
    plan = sub.add_parser("register-uat")
    plan.add_argument("email")
    plan.add_argument("version")
    plan.add_argument("participants", type=Path)
    publish = sub.add_parser("publish")
    publish.add_argument("email")
    publish.add_argument("run_id", type=UUID)
    args = parser.parse_args()

    try:
        command = args.command
        if command == "index-knowledge":
            from .rag import Retriever

            retriever = Retriever(settings())
            print(f"{len(retriever.chunks)} chunk terindeks di {retriever.collection_name}")
        elif command in ("cohort-schema", "runner-schema", "package-schema"):
            schema = {"cohort-schema": Cohort, "runner-schema": RunnerResults, "package-schema": Package}[command]
            write(args.output, schema.model_json_schema())
        elif command == "fingerprint-split":
            from .benchmark import SplitManifest

            if not args.sources.is_dir():
                raise ValueError("Folder source split tidak ditemukan")
            sources = sorted(path for path in args.sources.rglob("*.sol") if path.is_file())
            rows = [fingerprint(path.read_bytes().decode("utf-8")) for path in sources]
            split = SplitManifest(
                system=args.system, split=args.split, artifact_sha256=args.artifact_sha256,
                source_record=args.source_record, fingerprints=rows,
            )
            write(args.output, split.model_dump(mode="json"))
        elif command in ("audit", "predict-capstone"):
            cohort = load(args.cohort, Cohort)
            checked = audit(cohort)
            output = checked if command == "audit" else predictions(cohort, checked).model_dump(mode="json")
            write(args.output, output)
            print(f"Manifest {checked['manifest_sha256']}: {checked['included_count']} dipakai, "
                  f"{checked['excluded_count']} dikeluarkan")
        elif command == "package":
            from .benchmark import validate_runner

            cohort = load(args.cohort, Cohort)
            capstone = load(args.capstone, RunnerResults)
            eh = load(args.eh, RunnerResults)
            checked = audit(cohort)
            validate_runner(cohort, checked, capstone, "capstone")
            validate_runner(cohort, checked, eh, "eh")
            package = Package(schema_version=1, cohort=cohort, capstone=capstone, eh=eh)
            write(args.output, package.model_dump(mode="json"))
        else:
            with session() as db:
                user = researcher(db, args.email)
                if command == "grant-researcher":
                    user.role = "researcher"
                    db.commit()
                    print(f"Peran pengelola diaktifkan: {user.email}")
                    return
                if user.role != "researcher":
                    raise ValueError("Akun ini belum memiliki peran pengelola")
                if command == "register-uat":
                    body = UatPlanInput(
                        version=args.version, participants=json.loads(args.participants.read_text(encoding="utf-8")),
                    )
                    if db.get(UatPlan, (user.id, body.version)) is not None:
                        raise ValueError("Protokol untuk versi ini sudah dibekukan")
                    db.add(UatPlan(recorder_id=user.id, version=body.version,
                                   participants=body.participants, scenarios=UAT_SCENARIOS))
                    db.commit()
                    print(f"Protokol {body.version}: {len(body.participants) * len(UAT_SCENARIOS)} penilaian")
                    return
                if command == "import":
                    result = store_package(db, user.id, load(args.package, Package))
                    print(f"Laporan tersimpan: {result.id}")
                else:
                    run = db.scalar(select(EvaluationRun).where(
                        EvaluationRun.id == args.run_id, EvaluationRun.owner_id == user.id
                    ))
                    if run is None:
                        raise ValueError("Laporan milik akun tidak ditemukan")
                    run.published = True
                    db.commit()
                    print(f"Laporan dipublikasikan dalam aplikasi: {run.id}")
    except ValidationError as exc:
        fields = ", ".join(".".join(str(part) for part in item["loc"]) for item in exc.errors()[:6])
        parser.exit(2, f"Schema tidak valid pada {fields}\n")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
