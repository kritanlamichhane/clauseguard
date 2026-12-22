"""
FYP Ablation Benchmark:
Compares TF-IDF + Logistic Regression (baseline) vs Fine-Tuned Legal-BERT (ONNX)
on Accuracy, Macro-F1, Weighted-F1, and mean inference latency (ms/clause).

Usage:
    python ml/benchmark.py
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score

from backend.pipeline.classifier import predict_clause_type


def benchmark_tfidf_baseline(train_df: pd.DataFrame, test_df: pd.DataFrame):
    vec = TfidfVectorizer(stop_words="english")
    X_train = vec.fit_transform(train_df["text"])
    clf = LogisticRegression(max_iter=1000)
    clf.fit(X_train, train_df["label"])

    start = time.perf_counter()
    X_test = vec.transform(test_df["text"])
    preds = clf.predict(X_test)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    return {
        "model": "TF-IDF + Logistic Regression (Baseline)",
        "accuracy": accuracy_score(test_df["label"], preds),
        "f1_macro": f1_score(test_df["label"], preds, average="macro", zero_division=0),
        "f1_weighted": f1_score(test_df["label"], preds, average="weighted", zero_division=0),
        "latency_ms_per_clause": elapsed_ms / max(len(test_df), 1),
    }


def benchmark_legal_bert_onnx(test_df: pd.DataFrame):
    onnx_path = os.path.join("data", "clause_classifier_onnx", "model.onnx")
    if not os.path.exists(onnx_path):
        return None

    preds = []
    start = time.perf_counter()
    for text in test_df["text"]:
        res = predict_clause_type(text)
        preds.append(res["clause_type"])
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    return {
        "model": "Fine-Tuned Legal-BERT (ONNX)",
        "accuracy": accuracy_score(test_df["label"], preds),
        "f1_macro": f1_score(test_df["label"], preds, average="macro", zero_division=0),
        "f1_weighted": f1_score(test_df["label"], preds, average="weighted", zero_division=0),
        "latency_ms_per_clause": elapsed_ms / max(len(test_df), 1),
    }


def main():
    parser = argparse.ArgumentParser(description="Benchmark ClauseGuard classifiers.")
    parser.add_argument("--splits-dir", default="data/training_data/splits")
    parser.add_argument("--out-md", default="ml/benchmark_results.md")
    args = parser.parse_args()

    train_df = pd.read_csv(os.path.join(args.splits_dir, "train.csv"))
    test_df = pd.read_csv(os.path.join(args.splits_dir, "test.csv"))

    rows = [benchmark_tfidf_baseline(train_df, test_df)]
    onnx_res = benchmark_legal_bert_onnx(test_df)
    if onnx_res:
        rows.append(onnx_res)
    else:
        print("[INFO] data/clause_classifier_onnx/model.onnx not found yet; showing baseline only.")

    lines = [
        "# ClauseGuard Classifier Benchmark",
        "",
        f"Test samples: {len(test_df)}",
        "",
        "| Model | Accuracy | Macro-F1 | Weighted-F1 | Latency (ms/clause) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| {r['model']} | {r['accuracy']:.4f} | {r['f1_macro']:.4f} | {r['f1_weighted']:.4f} | {r['latency_ms_per_clause']:.2f} |"
        )

    report = "\n".join(lines) + "\n"
    with open(args.out_md, "w", encoding="utf-8") as f:
        f.write(report)
    print("\n" + report)


if __name__ == "__main__":
    main()
