from pathlib import Path
import shutil

import numpy as np
import pandas as pd
import pytest

from capstone_api.model import Detector, LABELS, bundle_path


SOURCE = """pragma solidity ^0.8.20;

contract BalanceView {
    mapping(address => uint256) private balances;
    function read(address account) external view returns (uint256) {
        return balances[account];
    }
}
"""


@pytest.fixture(scope="module")
def detector():
    return Detector()


def test_predict_matches_frozen_training_pipeline(detector):
    column = detector.info.manifest["config"]["source_col"]
    expected_features = detector.pipeline._prediction_features(
        detector.bundle, pd.DataFrame({column: [SOURCE]}), None, None, [], [], None,
    )
    assert expected_features.shape == (1, 10000)
    assert expected_features.dtype == np.float32
    expected_scores = [float(model.predict_proba(expected_features)[0, 1])
                       for model in detector.bundle["models"]]
    actual = detector.predict(SOURCE)
    assert tuple(row["label"] for row in actual) == LABELS
    assert [row["score"] for row in actual] == pytest.approx(expected_scores, abs=1e-8)
    assert all(row["detected"] == (row["score"] >= row["threshold"]) for row in actual)


def test_modified_artifact_is_rejected(detector, tmp_path: Path):
    path = tmp_path / "model"
    shutil.copytree(bundle_path(), path)
    with (path / "tfidf.json").open("a", encoding="utf-8") as file:
        file.write("\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        detector.pipeline.load_comparison_bundle(path)
