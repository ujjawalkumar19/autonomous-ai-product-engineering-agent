import pytest
from pydantic import ValidationError
from app.operational_comparison import RestrictionEvidence, compare_restrictions


@pytest.mark.parametrize(("policy", "config", "observed", "expected"), [("19:00", "19:00", "19:00", "intentional_restriction"), ("21:00", "19:00", "19:00", "configuration_mismatch"), ("21:00", "21:00", "19:00", "potential_bug")])
def test_policy_configuration_comparison(policy, config, observed, expected):
    assert compare_restrictions(RestrictionEvidence(policy_cutoff=policy, configuration_cutoff=config, observed_cutoff=observed)).outcome == expected


def test_invalid_time_rejected():
    with pytest.raises(ValidationError):
        RestrictionEvidence(policy_cutoff="25:00", configuration_cutoff="19:00", observed_cutoff="19:00")
