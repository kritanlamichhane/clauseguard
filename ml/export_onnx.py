"""
Export fine-tuned Legal-BERT classifier to ONNX (with optional INT8 dynamic quantization)
into data/clause_classifier_onnx/ for fast CPU inference in ClauseGuard.

Usage:
    python ml/export_onnx.py --quantize
"""

import argparse
import os
import shutil

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer


def main():
    parser = argparse.ArgumentParser(description="Export fine-tuned clause classifier to ONNX.")
    parser.add_argument("--model-dir", default="models/legal-bert-clause-classifier")
    parser.add_argument("--onnx-dir", default="data/clause_classifier_onnx")
    parser.add_argument("--max-length", type=int, default=256)
    parser.add_argument("--quantize", action="store_true", help="Apply dynamic INT8 quantization.")
    args = parser.parse_args()

    os.makedirs(args.onnx_dir, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(args.model_dir)
    model = AutoModelForSequenceClassification.from_pretrained(args.model_dir)
    model.eval()
    model.cpu()

    dummy = tokenizer(
        "Either party may terminate this Agreement upon thirty days written notice.",
        padding="max_length",
        truncation=True,
        max_length=args.max_length,
        return_tensors="pt",
    )

    fp32_path = os.path.join(args.onnx_dir, "model_fp32.onnx" if args.quantize else "model.onnx")
    torch.onnx.export(
        model,
        (dummy["input_ids"], dummy["attention_mask"]),
        fp32_path,
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamic_axes={
            "input_ids": {0: "batch_size", 1: "seq_len"},
            "attention_mask": {0: "batch_size", 1: "seq_len"},
            "logits": {0: "batch_size"},
        },
        opset_version=17,
        dynamo=False,
    )

    if args.quantize:
        from onnxruntime.quantization import QuantType, quantize_dynamic

        final_path = os.path.join(args.onnx_dir, "model.onnx")
        quantize_dynamic(fp32_path, final_path, weight_type=QuantType.QInt8)
        os.remove(fp32_path)
        print(f"Exported quantized INT8 ONNX model to {final_path}")
    else:
        print(f"Exported FP32 ONNX model to {fp32_path}")

    tokenizer.save_pretrained(args.onnx_dir)
    label_map_src = os.path.join(args.model_dir, "label_map.json")
    if os.path.exists(label_map_src):
        shutil.copy2(label_map_src, os.path.join(args.onnx_dir, "label_map.json"))


if __name__ == "__main__":
    main()
