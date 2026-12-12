import unittest

from app.requirements_engine import Fact, Status, decide, validate


class ValidatorTests(unittest.TestCase):
    def test_missing_and_priority(self):
        gaps = validate("investigate", [Fact("objective", "Fix dashboard", "message")])
        self.assertEqual(decide(gaps), ("ASK_USER", "affected_component"))

    def test_complete_report_proceeds_without_root_cause(self):
        facts = [Fact("objective", "Fix", "1"), Fact("affected_component", "Dashboard", "1"), Fact("observed_behavior", "Empty", "1"), Fact("root_cause", "Database", "1", "hypothesis")]
        self.assertEqual(decide(validate("investigate", facts))[0], "PROCEED_TO_NEXT_WORKFLOW")

    def test_conflicts_and_corrections(self):
        facts = [Fact("objective", "A", "1"), Fact("objective", "B", "2")]
        self.assertEqual(validate("investigate", facts)[0].status, Status.CONFLICT)
        facts[0] = Fact("objective", "A", "1", superseded=True)
        self.assertEqual(validate("investigate", facts)[0].status, Status.SATISFIED)

    def test_unknown_is_not_repeated(self):
        gaps = validate("investigate", [], {"objective", "affected_component", "observed_behavior"})
        self.assertEqual(decide(gaps)[0], "REQUEST_HUMAN_REVIEW")

    def test_inference_does_not_satisfy(self):
        gaps = validate("investigate", [Fact("objective", "Fix", "1", "hypothesis")])
        self.assertEqual(gaps[0].status, Status.MISSING)


if __name__ == "__main__":
    unittest.main()
