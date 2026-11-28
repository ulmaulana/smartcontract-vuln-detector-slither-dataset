from hashlib import sha256
import json
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .model import LABELS, bundle_info, training_module
from .schemas import Input

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Identifier = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")]
Label = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_:-]+$")]
Annotation = Literal["positive", "negative", "unknown"]
System = Literal["capstone", "eh"]
Split = Literal["train", "validation"]


def canonical_hash(data) -> str:
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


class Fingerprint(Input):
    source_sha256: Digest
    normalized_sha256: Digest
    template_sha256: Digest


class SplitManifest(Input):
    system: System
    split: Split
    artifact_sha256: Digest
    source_record: str = Field(min_length=1, max_length=500)
    fingerprints: list[Fingerprint] = Field(min_length=1, max_length=150000)


class Category(Input):
    category: Label
    capstone_label: Label
    eh_label: Label
    definition: str = Field(min_length=12, max_length=1000)


class Contract(Input):
    contract_id: Identifier
    source_code: str = Field(min_length=1, max_length=1048576)
    source_sha256: Digest
    annotation: dict[Label, Annotation]
    annotation_source: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def valid_hash(self):
        if not self.source_code.strip() or "\x00" in self.source_code:
            raise ValueError("Source common test harus berupa teks")
        if sha256(self.source_code.encode("utf-8")).hexdigest() != self.source_sha256:
            raise ValueError(f"Hash source berbeda untuk {self.contract_id}")
        return self


class Cohort(Input):
    schema_version: Literal[1]
    title: str = Field(min_length=1, max_length=160)
    capstone_sha256: Digest
    eh_sha256: Digest
    annotation_provenance: str = Field(min_length=1, max_length=2000)
    mapping: list[Category] = Field(min_length=1, max_length=8)
    contracts: list[Contract] = Field(min_length=1, max_length=10000)
    splits: list[SplitManifest] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def validate_cohort(self):
        if self.eh_sha256 == self.capstone_sha256:
            raise ValueError("Baseline EH harus berasal dari model asli yang terpisah")
        for field in ("category", "capstone_label", "eh_label"):
            if len({getattr(item, field) for item in self.mapping}) != len(self.mapping):
                raise ValueError(f"Pemetaan {field} harus unik")
        if not {item.capstone_label for item in self.mapping}.issubset(LABELS):
            raise ValueError("Kategori capstone pada mapping tidak dikenal")
        if len({item.contract_id for item in self.contracts}) != len(self.contracts):
            raise ValueError("ID kontrak common test ganda")
        categories = {item.category for item in self.mapping}
        for contract in self.contracts:
            if set(contract.annotation) != categories:
                raise ValueError(f"Anotasi {contract.contract_id} tidak lengkap")
        keys = {(item.system, item.split) for item in self.splits}
        if len(keys) != 4:
            raise ValueError("Butuh training dan validation dari kedua sistem")
        for item in self.splits:
            required = self.capstone_sha256 if item.system == "capstone" else self.eh_sha256
            if item.artifact_sha256 != required:
                raise ValueError("Identitas split berbeda dari artefak sistem")
        return self


class Decision(Input):
    detected: bool
    score: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class ContractResult(Input):
    contract_id: Identifier
    source_sha256: Digest
    status: Literal["ok", "failed"]
    duration_ms: int = Field(ge=0, le=86400000)
    predictions: dict[Label, Decision] = Field(default_factory=dict)
    error_code: str | None = Field(default=None, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")

    @model_validator(mode="after")
    def validate_status(self):
        if self.status == "failed" and (self.predictions or not self.error_code):
            raise ValueError("Hasil gagal harus memiliki kode kegagalan dan tanpa prediksi")
        if self.status == "ok" and (not self.predictions or self.error_code):
            raise ValueError("Hasil berhasil harus memiliki prediksi dan tanpa kode kegagalan")
        return self


class RunnerResults(Input):
    system: System
    artifact_sha256: Digest
    manifest_sha256: Digest
    runner_version: str = Field(min_length=1, max_length=220)
    preprocessing: str = Field(min_length=1, max_length=1000)
    results: list[ContractResult] = Field(min_length=1, max_length=10000)


class Package(Input):
    schema_version: Literal[1]
    cohort: Cohort
    capstone: RunnerResults
    eh: RunnerResults


FINGERPRINT_KEYS = ("source_sha256", "normalized_sha256", "template_sha256")


def fingerprint(source: str) -> Fingerprint:
    pipeline = training_module("dataset_pipeline")
    exact, normalized = pipeline.source_hashes(source)
    return Fingerprint(
        source_sha256=exact, normalized_sha256=normalized, template_sha256=pipeline.template_hash(source)
    )


def audit(cohort: Cohort) -> dict:
    if cohort.capstone_sha256 != bundle_info().sha256:
        raise ValueError("Manifest capstone berbeda dari bundle terpasang")
    split_sets = {}
    split_records = []
    for item in cohort.splits:
        key = f"{item.system}:{item.split}"
        split_sets[key] = {field: {getattr(row, field) for row in item.fingerprints}
                           for field in FINGERPRINT_KEYS}
        split_records.append({"split": key, "records": len(item.fingerprints),
                              "sha256": canonical_hash(item.model_dump(mode="json")),
                              "source_record": item.source_record})
    exclusions = []
    included = []
    seen = {field: set() for field in FINGERPRINT_KEYS}
    for contract in cohort.contracts:
        hashes = fingerprint(contract.source_code).model_dump()
        overlap = [f"{split}:{field}" for split, values in split_sets.items()
                   for field, digest in hashes.items() if digest in values[field]]
        duplicate = [field for field, digest in hashes.items() if digest in seen[field]]
        if overlap or duplicate:
            exclusions.append({"contract_id": contract.contract_id, "source_sha256": contract.source_sha256,
                               "reason": "split_overlap" if overlap else "cohort_duplicate",
                               "matches": overlap or duplicate})
            continue
        for field, value in hashes.items():
            seen[field].add(value)
        included.append({"contract_id": contract.contract_id, "source_sha256": contract.source_sha256})
    frozen = {
        "input_sha256": canonical_hash(cohort.model_dump(mode="json")),
        "included": included, "excluded": exclusions,
        "split_manifests": split_records,
    }
    return {
        **frozen, "manifest_sha256": canonical_hash(frozen),
        "included_count": len(included), "excluded_count": len(exclusions),
        "policy": "exact, normalized, template",
    }


def validate_runner(
    cohort: Cohort, audit_data: dict, runner: RunnerResults, system: System,
) -> dict[str, ContractResult]:
    if runner.system != system or runner.manifest_sha256 != audit_data["manifest_sha256"]:
        raise ValueError(f"Hasil {system} tidak menggunakan manifest common test yang sama")
    expected_sha = cohort.capstone_sha256 if system == "capstone" else cohort.eh_sha256
    if runner.artifact_sha256 != expected_sha:
        raise ValueError(f"Artefak runner {system} berbeda dari split")
    expected = {item["contract_id"]: item["source_sha256"] for item in audit_data["included"]}
    mapped = {getattr(item, f"{system}_label") for item in cohort.mapping}
    thresholds = {item["label"]: item["threshold"] for item in bundle_info().public()["labels"]}
    rows = {}
    for row in runner.results:
        if row.contract_id in rows or expected.get(row.contract_id) != row.source_sha256:
            raise ValueError(f"Hasil ganda atau hash source tidak cocok untuk {row.contract_id}")
        if row.status == "ok" and set(row.predictions) != mapped:
            raise ValueError(f"Pemetaan prediksi {system} tidak lengkap untuk {row.contract_id}")
        if system == "capstone" and row.status == "ok":
            for label, decision in row.predictions.items():
                if decision.score is None or decision.detected != (decision.score >= thresholds[label]):
                    raise ValueError(f"Threshold capstone tidak cocok untuk {row.contract_id}")
        rows[row.contract_id] = row
    if set(rows) != set(expected):
        raise ValueError(f"Jumlah hasil {system} berbeda dari common test setelah audit")
    return rows


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def classification(tp, fn, fp, tn):
    if not (tp + fn and tn + fp):
        return None
    return {
        "tp": tp, "fn": fn, "fp": fp, "tn": tn, "support": tp + fn + fp + tn,
        "accuracy": ratio(tp + tn, tp + fn + fp + tn), "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn),
    }


def metrics(cohort: Cohort, runs: dict[str, dict[str, ContractResult]]) -> dict:
    contracts = {item.contract_id: item for item in cohort.contracts}
    systems = {}
    for system, rows in runs.items():
        categories = {}
        duration = sum(row.duration_ms for row in rows.values())
        failures = [{"contract_id": row.contract_id, "error_code": row.error_code}
                    for row in rows.values() if row.status == "failed"]
        for mapping in cohort.mapping:
            tp = fn = fp = tn = positive = negative = unknown = failed_labeled = 0
            native_label = getattr(mapping, f"{system}_label")
            for row in rows.values():
                truth = contracts[row.contract_id].annotation[mapping.category]
                if truth == "unknown":
                    unknown += 1
                    continue
                positive += int(truth == "positive")
                negative += int(truth == "negative")
                if row.status == "failed":
                    failed_labeled += 1
                    continue
                detected = row.predictions[native_label].detected
                tp += int(truth == "positive" and detected)
                fn += int(truth == "positive" and not detected)
                fp += int(truth == "negative" and detected)
                tn += int(truth == "negative" and not detected)
            categories[mapping.category] = {
                "positive": positive, "negative": negative, "unknown": unknown,
                "failed_labeled": failed_labeled, "valid_labeled": tp + fn + fp + tn,
                "operational_tp": tp, "operational_fn": positive - tp,
                "operational_recall": ratio(tp, positive),
                "decision_success": ratio(tp + tn, positive + negative),
                "classification": classification(tp, fn, fp, tn),
            }
        eligible = [row["classification"] for row in categories.values() if row["classification"]]
        macro = {}
        for metric in ("accuracy", "precision", "recall", "f1"):
            values = [row[metric] for row in eligible if row[metric] is not None]
            macro[metric] = {"value": ratio(sum(values), len(values)), "categories": len(values)}
        aggregate = {key: sum(row[key] for row in eligible) for key in ("tp", "fn", "fp", "tn")}
        systems[system] = {
            "assigned": len(rows), "processed": len(rows) - len(failures),
            "coverage": ratio(len(rows) - len(failures), len(rows)), "duration_ms": duration,
            "failures": failures, "categories": categories,
            "micro": classification(**aggregate), "macro": macro,
            "eligible_categories": len(eligible),
        }
    return systems
