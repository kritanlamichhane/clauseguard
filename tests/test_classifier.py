import numpy as np
from unittest.mock import MagicMock, patch
import backend.pipeline.classifier as clf_mod
from backend.pipeline.classifier import predict_clause_type, _softmax


def test_predict_clause_type():
    clause = "Either party may terminate this agreement upon 30 days written notice."
    result = predict_clause_type(clause)
    assert isinstance(result, dict)
    assert "clause_type" in result
    assert "confidence" in result
    assert 0.0 <= result["confidence"] <= 1.0


def test_softmax_probabilities_sum_to_one():
    logits = np.array([[2.0, 1.0, 0.1]])
    probs = _softmax(logits)
    assert np.isclose(np.sum(probs), 1.0)
    assert probs[0][0] > probs[0][1] > probs[0][2]


def test_predict_clause_type_onnx_path():
    mock_tokenizer = MagicMock(
        return_value={
            "input_ids": np.array([[101, 2000, 102]], dtype=np.int64),
            "attention_mask": np.array([[1, 1, 1]], dtype=np.int64),
        }
    )
    mock_input_ids = MagicMock()
    mock_input_ids.name = "input_ids"
    mock_mask = MagicMock()
    mock_mask.name = "attention_mask"

    mock_session = MagicMock()
    mock_session.get_inputs.return_value = [mock_input_ids, mock_mask]
    # Highest logit at index 1 -> "termination"
    mock_session.run.return_value = [np.array([[0.1, 4.5, 0.2]], dtype=np.float32)]

    with (
        patch.object(clf_mod, "_init_onnx_classifier", return_value=True),
        patch.object(clf_mod, "_onnx_clf_tokenizer", mock_tokenizer),
        patch.object(clf_mod, "_onnx_clf_session", mock_session),
        patch.object(clf_mod, "_onnx_id2label", {0: "payment", 1: "termination", 2: "warranty"}),
    ):
        res = predict_clause_type("Either party may terminate this agreement.")
        assert res["clause_type"] == "termination"
        assert res["confidence"] > 0.9
