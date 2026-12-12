import pytest
from app.classification import ClassificationHypothesis, validate_hypothesis


@pytest.mark.parametrize(("category", "route"), [("bug", "bug_investigation"), ("new_feature", "product_management"), ("enhancement", "product_management"), ("operational", "configuration_investigation")])
def test_routes_remain_provisional(category, route):
    hypothesis = ClassificationHypothesis(category=category, explanation="Analysis", supporting_evidence=["message:1"], missing_evidence=[], recommended_action="Investigate", possible_duplicate_ids=["candidate"])
    result = validate_hypothesis(hypothesis, [{"id": "message:1", "kind": "user_claim"}], [{"id": "candidate"}])
    assert result["route"] == route and result["status"] == "provisional"
    assert result["duplicate_status"] == "possible" and result["route_status"] == "recommended_not_started"


def test_rejects_invented_evidence_and_duplicates():
    hypothesis = ClassificationHypothesis(category="bug", explanation="Analysis", supporting_evidence=["missing"], missing_evidence=[], recommended_action="Investigate", possible_duplicate_ids=[])
    with pytest.raises(ValueError):
        validate_hypothesis(hypothesis, [], [])
    hypothesis.supporting_evidence = []
    hypothesis.possible_duplicate_ids = ["missing"]
    with pytest.raises(ValueError):
        validate_hypothesis(hypothesis, [], [])
