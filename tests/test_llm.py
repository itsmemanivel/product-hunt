from product_hunt.llm import _normalize_model_data, _response_json
from product_hunt.schemas import ClusterAssignments, Observation, Opportunity, RejectionReview


class Response:
    content = "```json\n{\"source\": \"rss\"}\n```"


def test_response_json_unwraps_markdown_json():
    assert _response_json(Response()) == {"source": "rss"}


def test_observation_normalizes_model_vocabulary():
    value = _normalize_model_data(Observation, {
        "kind": "feature request",
        "willingness_to_pay": None,
        "severity": "minor",
        "commercial_signal": None,
    })
    assert value["kind"] == "context"
    assert value["willingness_to_pay"] == "unknown"
    assert value["severity"] == "low"
    assert value["commercial_signal"] == "unknown"


def test_opportunity_normalizes_scores_and_review():
    value = _normalize_model_data(Opportunity, {
        "score": {"demand": 0.5, "frequency": 0.2},
        "review": "hold",
    })
    assert value["score"]["demand"] == 8
    assert value["score"]["frequency"] == 2
    assert value["review"]["free"] == "hold"


def test_opportunity_supplies_missing_nested_defaults():
    value = _normalize_model_data(Opportunity, {
        "problem": "Manual work",
    })
    assert value["cluster"] == "unclustered"
    assert value["customer"] == "Unknown customer"
    assert value["score"]["payment"] == 0
    assert value["review"]["platform"] == "hold"


def test_opportunity_normalizes_null_and_numeric_text_fields():
    value = _normalize_model_data(Opportunity, {
        "customer": None,
        "gap": 0,
        "score": {},
        "review": {},
    })
    assert value["customer"] == "Unknown customer"
    assert value["gap"] == "0"


def test_cluster_assignments_normalizes_bare_array_and_missing_fields():
    value = _normalize_model_data(ClusterAssignments, {
        "assignments": [{"observation_id": "obs-1"}],
    })
    assert value["assignments"][0]["observation_id"] == "obs-1"
    assert value["assignments"][0]["cluster"] == "unclustered"
    assert value["assignments"][0]["aliases"] == []


def test_cluster_assignments_converts_model_lists_to_strings():
    value = _normalize_model_data(ClusterAssignments, {
        "assignments": [
            {"observation_id": "obs-1", "cluster": []},
            {"observation_id": "obs-2", "cluster": ["texturesloadslowdriving"]},
        ],
    })
    assert value["assignments"][0]["cluster"] == "unclustered"
    assert value["assignments"][1]["cluster"] == "texturesloadslowdriving"


def test_rejection_review_supplies_safe_defaults():
    value = _normalize_model_data(RejectionReview, {
        "free": None,
        "summary": 123,
    })
    assert value["free"] == "None"
    assert value["platform"] == "hold"
    assert value["summary"] == "123"
