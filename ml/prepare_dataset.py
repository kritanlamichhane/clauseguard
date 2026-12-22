"""
Prepare a balanced, real-world legal clause dataset by combining Hugging Face
LexGLUE (LEDGAR) contract provisions with ClauseGuard's local clauses.csv.

Usage:
    python ml/prepare_dataset.py --max-per-class 600
"""

import argparse
import json
import os
from typing import Dict, Optional

import pandas as pd
from sklearn.model_selection import train_test_split

# Map LexGLUE/LEDGAR label names (lowercased) to ClauseGuard's 11 core categories
LEDGAR_TO_CLAUSEGUARD: Dict[str, str] = {
    "terminations": "termination",
    "termination": "termination",
    "payments": "payment",
    "payment": "payment",
    "fees": "payment",
    "indemnifications": "indemnification",
    "indemnification": "indemnification",
    "indemnity": "indemnification",
    "confidentiality": "confidentiality",
    "confidential_information": "confidentiality",
    "governing_laws": "governing_law",
    "governing_law": "governing_law",
    "warranties": "warranty",
    "representations_and_warranties": "warranty",
    "force_majeure": "force_majeure",
    "intellectual_property": "ip",
    "ip": "ip",
    "limitation_of_liability": "liability",
    "liability": "liability",
    "limitations_of_liability": "liability",
    "non_competition": "noncompete",
    "non_compete": "noncompete",
    "non_solicitation": "noncompete",
    "severability": "miscellaneous",
    "entire_agreements": "miscellaneous",
    "amendments": "miscellaneous",
    "notices": "miscellaneous",
}


def _map_ledgar_label(raw_label_name: str) -> Optional[str]:
    norm = raw_label_name.strip().lower().replace(" ", "_").replace("-", "_")
    if norm in LEDGAR_TO_CLAUSEGUARD:
        return LEDGAR_TO_CLAUSEGUARD[norm]
    for key, target in LEDGAR_TO_CLAUSEGUARD.items():
        if key in norm:
            return target
    return None


def main():
    parser = argparse.ArgumentParser(description="Prepare ClauseGuard Transformer dataset.")
    parser.add_argument("--max-per-class", type=int, default=600, help="Max samples per class from LEDGAR.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--local-csv", default="data/training_data/clauses.csv")
    parser.add_argument("--out-dir", default="data/training_data/splits")
    args = parser.parse_args()

    from datasets import load_dataset

    print("Loading LexGLUE (LEDGAR) dataset from Hugging Face...")
    ds = load_dataset("coastalcph/lex_glue", "ledgar")
    label_names = ds["train"].features["label"].names

    rows = []
    for split_name in ("train", "validation", "test"):
        for item in ds[split_name]:
            mapped = _map_ledgar_label(label_names[item["label"]])
            if mapped:
                text = " ".join(item["text"].split())
                if len(text) >= 30:
                    rows.append({"text": text, "label": mapped, "source": "ledgar"})

    ledgar_df = pd.DataFrame(rows)
    if not ledgar_df.empty:
        sampled_groups = [
            g.sample(n=min(len(g), args.max_per_class), random_state=args.seed)
            for _, g in ledgar_df.groupby("label")
        ]
        ledgar_df = pd.concat(sampled_groups, ignore_index=True)
        print(f"Sampled {len(ledgar_df)} LEDGAR clauses across {ledgar_df['label'].nunique()} classes.")

    if os.path.exists(args.local_csv):
        local_df = pd.read_csv(args.local_csv)[["text", "label"]].copy()
        local_df["source"] = "clauseguard_local"
        combined = pd.concat([ledgar_df, local_df], ignore_index=True)
    else:
        combined = ledgar_df

    combined = combined.drop_duplicates(subset=["text"]).reset_index(drop=True)

    train_parts, val_parts, test_parts = [], [], []
    for _, grp in combined.groupby("label"):
        grp = grp.sample(frac=1.0, random_state=args.seed).reset_index(drop=True)
        n = len(grp)
        if n >= 10:
            tr, tmp = train_test_split(grp, test_size=0.2, random_state=args.seed)
            va, te = train_test_split(tmp, test_size=0.5, random_state=args.seed)
        elif n >= 3:
            va = grp.iloc[:1]
            te = grp.iloc[1:2]
            tr = grp.iloc[2:]
        else:
            tr, va, te = grp, grp.iloc[0:0], grp.iloc[0:0]
        train_parts.append(tr)
        val_parts.append(va)
        test_parts.append(te)

    train_df = pd.concat(train_parts, ignore_index=True).sample(frac=1.0, random_state=args.seed)
    val_df = pd.concat(val_parts, ignore_index=True)
    test_df = pd.concat(test_parts, ignore_index=True)

    os.makedirs(args.out_dir, exist_ok=True)
    train_df.to_csv(os.path.join(args.out_dir, "train.csv"), index=False)
    val_df.to_csv(os.path.join(args.out_dir, "val.csv"), index=False)
    test_df.to_csv(os.path.join(args.out_dir, "test.csv"), index=False)

    labels = sorted(combined["label"].unique().tolist())
    label_map = {
        "label2id": {lbl: idx for idx, lbl in enumerate(labels)},
        "id2label": {str(idx): lbl for idx, lbl in enumerate(labels)},
    }
    with open(os.path.join(args.out_dir, "label_map.json"), "w", encoding="utf-8") as f:
        json.dump(label_map, f, indent=2)

    print(f"Saved splits to {args.out_dir}: train={len(train_df)}, val={len(val_df)}, test={len(test_df)}")
    print("\nClass distribution (total):")
    print(combined["label"].value_counts())


if __name__ == "__main__":
    main()
