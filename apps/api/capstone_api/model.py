from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import importlib
import json
import math
from pathlib import Path
import sys

from .config import settings
from .source_check import is_scannable

LABELS = (
    "access_control", "arithmetic", "other", "reentrancy",
    "unchecked_calls", "locked_ether", "bad_randomness", "double_spending",
)


def bundle_path() -> Path:
    cfg = settings()
    return cfg.absolute(cfg.model_bundle_dir or cfg.training_result_dir / "bundles/tfidf_xgboost")


def training_module(name: str):
    root = settings().absolute(settings().training_result_dir)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    module = importlib.import_module(name)
    if Path(module.__file__).resolve().parent != root:
        raise RuntimeError(f"Modul training {name} berasal dari lokasi yang tidak sesuai")
    return module


@dataclass(frozen=True)
class BundleInfo:
    sha256: str
    manifest: dict

    def public(self) -> dict:
        return {
            "sha256": self.sha256,
            "variant": "tfidf_xgboost",
            "name": "TF-IDF + XGBoost",
            "schema_version": str(self.manifest["schema_version"]),
            "n_features": self.manifest["n_features"],
            "labels": [
                {"label": label, "threshold": threshold}
                for label, threshold in zip(LABELS, self.manifest["thresholds"], strict=True)
            ],
        }


@lru_cache
def bundle_info() -> BundleInfo:
    raw = (bundle_path() / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    thresholds = manifest.get("thresholds", [])
    if (
        manifest.get("variant") != "tfidf_xgboost"
        or tuple(manifest.get("labels", [])) != LABELS
        or len(thresholds) != len(LABELS)
        or not all(isinstance(t, (int, float)) and 0 < t < 1 for t in thresholds)
    ):
        raise ValueError("Manifest tidak sesuai dengan delapan keluaran TF-IDF + XGBoost")
    return BundleInfo(sha256(raw).hexdigest(), manifest)


class Detector:
    def __init__(self):
        self.info = bundle_info()
        self.pipeline = training_module("comparison_pipeline")
        self.bundle = self.pipeline.load_comparison_bundle(
            bundle_path(), device="cpu", n_jobs=settings().inference_n_jobs
        )
        if self.bundle["manifest"] != self.info.manifest:
            raise RuntimeError("Manifest berubah saat bundle dimuat")

    def predict(self, source: str) -> list[dict]:
        # Reuse the export path, including source normalization, sparse float32 and column order.
        import pandas as pd

        if not is_scannable(source):
            raise ValueError("Source memuat terlalu banyak string atau komentar yang tidak ditutup")
        column = self.info.manifest["config"]["source_col"]
        frame = pd.DataFrame({column: [source]})
        features = self.pipeline._prediction_features(self.bundle, frame, None, None, [], [], None)
        predictions = []
        for index, (label, threshold, model) in enumerate(
            zip(LABELS, self.info.manifest["thresholds"], self.bundle["models"], strict=True)
        ):
            score = float(model.predict_proba(features)[0, 1])
            if not math.isfinite(score) or not 0 <= score <= 1:
                raise ValueError("Skor model di luar rentang")
            predictions.append({
                "label": label, "label_index": index, "score": score,
                "threshold": threshold, "detected": score >= threshold,
            })
        return predictions
