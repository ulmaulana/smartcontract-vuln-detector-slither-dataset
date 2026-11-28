from hashlib import sha256

import pytest

from capstone_api.benchmark import Cohort, RunnerResults, audit, fingerprint, metrics, validate_runner
from capstone_api.model import bundle_info


def fixture():
    safe_sources = [
        "contract Arithmetic { function value(uint x) external pure returns (uint) {return x + 4;} }",
        "contract Constant { uint public counter = 32; }",
        "contract View { function info() public view returns(address){return address(this);} }",
        "contract Codes { bytes32 public key; constructor(bytes32 x) { key=x; } }",
        "contract Duplicate { uint public counter = 33; }",
    ]
    model_sha = bundle_info().sha256
    eh_sha = "a" * 64
    contracts = [{
        "contract_id": f"test-{i}", "source_code": code, "source_sha256": sha256(code.encode()).hexdigest(),
        "annotation": {"arithmetic": state}, "annotation_source": "Fixture pengujian lokal",
    } for i, (code, state) in enumerate(zip(
        safe_sources, ["positive", "negative", "unknown", "positive", "negative"], strict=True,
    ))]
    split_metadata = [
        (system, split, model_sha if system == "capstone" else eh_sha)
        for system in ("capstone", "eh") for split in ("train", "validation")
    ]
    cohort = Cohort(
        schema_version=1, title="Fixture", capstone_sha256=model_sha, eh_sha256=eh_sha,
        annotation_provenance="Fixture pengujian metrik", mapping=[{
            "category": "arithmetic", "capstone_label": "arithmetic", "eh_label": "EH_arithmetic",
            "definition": "Kategori kerentanan aritmetika",
        }],
        contracts=contracts,
        splits=[{
            "system": system, "split": split, "artifact_sha256": digest,
            "source_record": "Fixture split", "fingerprints": [
                fingerprint("contract WithFlag { bool public enabled; }")
            ],
        } for system, split, digest in split_metadata],
    )
    return cohort


def test_audit_dedup_and_invalid_results():
    cohort = fixture()
    checked = audit(cohort)
    assert checked["included_count"] == 4
    assert checked["excluded"][0]["reason"] == "cohort_duplicate"
    cohort.splits[0].fingerprints.append(fingerprint(cohort.contracts[0].source_code))
    assert audit(cohort)["excluded"][0]["reason"] == "split_overlap"
    runner = RunnerResults(
        system="eh", artifact_sha256=cohort.eh_sha256, manifest_sha256=checked["manifest_sha256"],
        runner_version="fixture", preprocessing="fixture",
        results=[{"contract_id": "test-0", "source_sha256": "b" * 64, "status": "failed",
                  "duration_ms": 5, "error_code": "fixture_failed"}],
    )
    with pytest.raises(ValueError, match="hash source"):
        validate_runner(cohort, checked, runner, "eh")


def test_metrics_distinguish_unknown_and_failed():
    cohort = fixture()
    checked = audit(cohort)
    rows = []
    for i, contract in enumerate(cohort.contracts[:4]):
        result = dict(contract_id=contract.contract_id, source_sha256=contract.source_sha256, duration_ms=5)
        if i == 3:
            result.update(status="failed", error_code="fixture_failed")
        else:
            result.update(status="ok", predictions={"EH_arithmetic": {"detected": i != 1}})
        rows.append(result)
    runner = RunnerResults(
        system="eh", artifact_sha256=cohort.eh_sha256, manifest_sha256=checked["manifest_sha256"],
        runner_version="fixture", preprocessing="fixture", results=rows,
    )
    validated = validate_runner(cohort, checked, runner, "eh")
    result = metrics(cohort, {"eh": validated})["eh"]
    category = result["categories"]["arithmetic"]
    assert result["coverage"] == 0.75
    assert category["operational_recall"] == 0.5
    assert category["unknown"] == 1
    assert category["failed_labeled"] == 1
    assert category["classification"]["support"] == 2
    assert category["classification"]["f1"] == 1
