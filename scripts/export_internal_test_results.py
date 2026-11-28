"""Ekspor hasil test internal Slither (n=1.687, 8 label) dari notebook training yang sudah dieksekusi.

Skrip ini tidak melatih, tidak memprediksi ulang, dan tidak memilih threshold. Semua angka dibaca dari
output HTML notebook (In[9], In[10], In[11], In[12]). TP dan TN diturunkan secara eksak dari bilangan bulat
yang tercatat: TP = positive_support - FN, TN = negative_support - FP. Setiap metrik turunan dicocokkan
dengan nilai 4 desimal yang dicetak notebook; ekspor dibatalkan jika ada yang tidak cocok.

Pemakaian (dari root repo):
    .venv\\Scripts\\python.exe -I scripts/export_internal_test_results.py --notebook "<path ipynb>"
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

EXPECTED_NOTEBOOK_SHA256 = "49cea214ca78c0d1f9c48a0118e9edda4e5d1a687a957f0dfccf9cecf2a7f72e"
LABELS = ["access_control", "arithmetic", "other", "reentrancy", "unchecked_calls",
          "locked_ether", "bad_randomness", "double_spending"]
N_TEST = 1687
HYBRID = "hybrid_codebert_xgboost"
TOL = 0.00005 + 1e-9  # nilai notebook dibulatkan ke 4 desimal


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self._row, self._cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._cell = ""

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append(self._cell.strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell += data


def _cell(nb, execution_count):
    cells = [c for c in nb["cells"] if c["cell_type"] == "code" and c.get("execution_count") == execution_count]
    if len(cells) != 1:
        raise SystemExit(f"In[{execution_count}] tidak ditemukan tepat satu kali")
    return cells[0]


def _html_tables(cell):
    out = []
    for output in cell.get("outputs", []):
        html = output.get("data", {}).get("text/html")
        if html:
            parser = _Tables()
            parser.feed("".join(html))
            for table in parser.tables:
                header, *rows = table
                out.append([dict(zip(header, row)) for row in rows])
    return out


def _stream(cell):
    return "".join("".join(o.get("text", "")) for o in cell.get("outputs", []) if o.get("output_type") == "stream")


def _check(name, computed, recorded, failures):
    if abs(computed - float(recorded)) > TOL:
        failures.append(f"{name}: dihitung {computed:.6f}, tercatat {recorded}")


def _div(a, b):
    return a / b if b else float("nan")


def _counts(pos, neg, fp, fn):
    tp, tn = pos - fn, neg - fp
    if min(tp, tn) < 0:
        raise SystemExit("Hitungan negatif; tabel sumber tidak konsisten")
    precision, recall = _div(tp, tp + fp), _div(tp, tp + fn)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": precision, "recall": recall,
            "f1": _div(2 * tp, 2 * tp + fp + fn), "accuracy": (tp + tn) / (pos + neg)}


def _summary(per_label):
    tp, fp, fn, tn = (sum(r[k] for r in per_label.values()) for k in ("tp", "fp", "fn", "tn"))
    n = len(per_label)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "micro_precision": _div(tp, tp + fp), "micro_recall": _div(tp, tp + fn),
            "micro_f1": _div(2 * tp, 2 * tp + fp + fn),
            "macro_precision": sum(r["precision"] for r in per_label.values()) / n,
            "macro_recall": sum(r["recall"] for r in per_label.values()) / n,
            "macro_f1": sum(r["f1"] for r in per_label.values()) / n,
            "label_wise_accuracy": (tp + tn) / (tp + fp + fn + tn),
            "hamming_loss": (fp + fn) / (tp + fp + fn + tn)}


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--notebook", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path("docs/evaluation/test-internal-slither"))
    args = parser.parse_args()

    raw = args.notebook.read_bytes()
    notebook_sha = hashlib.sha256(raw).hexdigest()
    if notebook_sha != EXPECTED_NOTEBOOK_SHA256:
        raise SystemExit(f"SHA-256 notebook {notebook_sha} berbeda dari notebook acuan")
    nb = json.loads(raw.decode("utf-8"))
    failures = []

    # In[12]: ringkasan 4 varian, dan FP/FN per label per varian pada test.
    t12 = _html_tables(_cell(nb, 12))
    summary_rec = {r["variant"]: r for r in t12[0]}
    per_label_rec = t12[2]
    if set(summary_rec) != {HYBRID, "tfidf_xgboost", "codebert_xgboost", "structural_xgboost"}:
        raise SystemExit("Ringkasan In[12] tidak memuat empat varian yang diharapkan")
    for variant, row in summary_rec.items():
        if int(row["n_rows"]) != N_TEST or int(row["n_labels"]) != len(LABELS):
            raise SystemExit(f"{variant}: n_rows/n_labels bukan {N_TEST}/{len(LABELS)}")

    variants = {}
    for row in per_label_rec:
        if row["split"] != "test" or row["reference_variant"] != HYBRID or int(row["n_unknown"]) != 0:
            raise SystemExit("Baris per_label_deltas di luar cakupan test/hybrid atau memuat unknown")
        pos, neg = int(row["positive_support"]), int(row["negative_support"])
        if pos + neg != N_TEST:
            raise SystemExit(f"{row['label']}: support tidak berjumlah {N_TEST}")
        for role in ("reference", "comparator"):
            variant = row[f"{role}_variant"]
            counts = _counts(pos, neg, int(row[f"{role}_fp"]), int(row[f"{role}_fn"]))
            counts.update(positive_support=pos, negative_support=neg)
            previous = variants.setdefault(variant, {}).get(row["label"])
            if previous is not None and previous != counts:
                failures.append(f"{variant}/{row['label']}: FP/FN berbeda antarblok perbandingan")
            variants[variant][row["label"]] = counts
            for metric in ("precision", "recall", "f1"):
                _check(f"{variant}/{row['label']}/{metric}", counts[metric], row[f"{role}_{metric}"], failures)

    for variant, per_label in variants.items():
        if list(per_label) != LABELS:
            raise SystemExit(f"{variant}: urutan atau himpunan label berbeda")
        agg = _summary(per_label)
        for metric in ("micro_f1", "macro_f1", "macro_precision", "macro_recall", "label_wise_accuracy", "hamming_loss"):
            _check(f"{variant}/{metric}", agg[metric], summary_rec[variant][metric], failures)
        variants[variant] = {"per_label": per_label, "aggregate": agg}

    # In[11]: metrik per kelas hybrid (sumber independen dari In[12]) untuk pemeriksaan silang.
    for row in _html_tables(_cell(nb, 11))[1]:
        label = row.get("")
        if label in LABELS:
            hybrid = variants[HYBRID]["per_label"][label]
            for metric in ("accuracy", "precision", "recall", "f1"):
                _check(f"{HYBRID}/{label}/{metric} (In[11])", hybrid[metric], row[metric], failures)

    # Threshold terpilih: hybrid dari log In[9], pembanding dan ablasi dari tabel In[10].
    thresholds = {HYBRID: {}}
    for label, value in re.findall(r"^\s*(\w+): best iteration \d+, threshold ([0-9.]+)", _stream(_cell(nb, 9)), re.M):
        thresholds[HYBRID][label] = float(value)
    train_n = validation_n = None
    for row in _html_tables(_cell(nb, 10))[0]:
        thresholds.setdefault(row["variant"], {})[row["label"]] = float(row["threshold"])
        train_n, validation_n = int(row["train_n"]), int(row["validation_n"])
    for variant in variants:
        if list(thresholds.get(variant, {})) != LABELS:
            raise SystemExit(f"Threshold {variant} tidak lengkap")

    manifest = json.loads(Path("docs/capstone training result/bundles/tfidf_xgboost/manifest.json").read_text("utf-8"))
    if dict(zip(manifest["labels"], manifest["thresholds"])) != thresholds["tfidf_xgboost"]:
        failures.append("Threshold TF-IDF di notebook berbeda dari manifest bundle aplikasi")

    if failures:
        raise SystemExit("Pemeriksaan konsistensi gagal:\n" + "\n".join(failures))

    args.out.mkdir(parents=True, exist_ok=True)
    tfidf = variants["tfidf_xgboost"]
    rows = []
    for label, r in tfidf["per_label"].items():
        rows.append({"label": label, "threshold": thresholds["tfidf_xgboost"][label],
                     "positive_support": r["positive_support"], "negative_support": r["negative_support"],
                     "tp": r["tp"], "fp": r["fp"], "fn": r["fn"], "tn": r["tn"],
                     "precision": round(r["precision"], 4), "recall": round(r["recall"], 4),
                     "f1": round(r["f1"], 4), "accuracy": round(r["accuracy"], 4)})
    agg = tfidf["aggregate"]
    rows.append({"label": "TOTAL_GABUNGAN_MICRO", "threshold": "",
                 "positive_support": agg["tp"] + agg["fn"], "negative_support": agg["fp"] + agg["tn"],
                 "tp": agg["tp"], "fp": agg["fp"], "fn": agg["fn"], "tn": agg["tn"],
                 "precision": round(agg["micro_precision"], 4), "recall": round(agg["micro_recall"], 4),
                 "f1": round(agg["micro_f1"], 4), "accuracy": round(agg["label_wise_accuracy"], 4)})
    _write_csv(args.out / "tfidf_xgboost_confusion_per_label.csv", rows)

    design = {
        HYBRID: ("ablasi: model lengkap", "CodeBERT frozen (1536: mean+max pooling 768+768) + struktural (50: AST, semantik, CFG, IR Slither, call graph)", 1586, "tidak ada"),
        "codebert_xgboost": ("ablasi: tanpa struktural", "CodeBERT frozen (1536)", 1536, "50 fitur struktural"),
        "structural_xgboost": ("ablasi: tanpa embedding", "struktural (50)", 50, "1536 fitur embedding CodeBERT"),
        "tfidf_xgboost": ("pembanding leksikal, di luar ablasi", "TF-IDF unigram+bigram (10000), vocabulary/IDF dari train", 10000, "tidak berlaku; representasi berbeda, bukan subset fitur hybrid"),
    }
    ablation = []
    for variant in (HYBRID, "codebert_xgboost", "structural_xgboost", "tfidf_xgboost"):
        role, features, n_features, removed = design[variant]
        a = variants[variant]["aggregate"]
        ablation.append({"variant": variant, "peran": role, "fitur_masukan": features, "n_fitur": n_features,
                         "fitur_dilepas": removed, "macro_f1": summary_rec[variant]["macro_f1"],
                         "micro_f1": summary_rec[variant]["micro_f1"],
                         "tp_total": a["tp"], "fp_total": a["fp"], "fn_total": a["fn"], "tn_total": a["tn"]})
    _write_csv(args.out / "ablation_f1_test.csv", ablation)

    _write_csv(args.out / "thresholds_validation_by_variant.csv",
               [{"variant": v, **{label: thresholds[v][label] for label in LABELS}}
                for v in (HYBRID, "codebert_xgboost", "structural_xgboost", "tfidf_xgboost")])

    provenance = {
        "notebook": args.notebook.name, "notebook_sha256": notebook_sha,
        "cells": {"In[9]": "log threshold hybrid", "In[10]": "threshold dan train_n/validation_n varian pembanding",
                  "In[11]": "metrik per kelas hybrid (pemeriksaan silang)",
                  "In[12]": "summary.csv, paired_deltas.csv, per_label_deltas.csv dari COMPARISON_REPORT/test"},
        "split": {"test_n": N_TEST, "train_n": train_n, "validation_n": validation_n, "n_labels": len(LABELS)},
        "derivation": "TP = positive_support - FN; TN = negative_support - FP; FP, FN, dan support dibaca dari per_label_deltas (In[12])",
        "consistency_checks": "lulus: precision/recall/F1 per label, macro/micro, label-wise accuracy, Hamming loss cocok dengan nilai 4 desimal notebook; FP/FN hybrid konsisten di 3 blok; per kelas hybrid cocok dengan In[11]; threshold TF-IDF sama dengan manifest bundle aplikasi",
        "tfidf_bundle_manifest_sha256": hashlib.sha256(
            Path("docs/capstone training result/bundles/tfidf_xgboost/manifest.json").read_bytes()).hexdigest(),
    }
    (args.out / "provenance.json").write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + "\n", "utf-8")
    print(json.dumps({"tfidf_total": {k: agg[k] for k in ("tp", "fp", "fn", "tn")},
                      "files": sorted(p.name for p in args.out.iterdir())}, indent=2))


if __name__ == "__main__":
    main()
