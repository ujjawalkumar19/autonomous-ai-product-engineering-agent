from app.investigation_agent import Hypothesis, investigate
from app.investigation_planner import Proposal
from app.sandbox_runner import SandboxResult


def test_bounded_agent_records_real_tool_results_and_cited_hypothesis():
    plan = iter([Proposal(action="READ_FILE", reason="Inspect logic", target="app.py"), Proposal(action="RUN_TESTS", reason="Reproduce", target=""), Proposal(action="CONCLUDE", reason="Evidence collected", target="")])
    calls = []
    events = []
    def runner(**kwargs):
        calls.append(kwargs["action"])
        return SandboxResult(1 if kwargs["action"] == "test" else 0, "actual output", False)
    def hypothesis(_context, evidence):
        return Hypothesis(explanation="Possible cause", supporting_evidence_ids=[e["id"] for e in evidence], contradictions=[], unresolved_questions=[])
    result = investigate("issue", lambda kind, data: events.append((kind, data)), planner=lambda *_: next(plan), runner=runner, hypothesis_fn=hypothesis)
    assert calls == ["read_source", "test"]
    assert result["status"] == "hypothesis_proposed"
    assert [kind for kind, _ in events].count("tool.completed") == 2
    assert events[-1][1]["status"] == "unverified"


def test_agent_rejects_unapproved_file_and_invented_citations():
    events = []
    result = investigate("issue", lambda kind, data: events.append(kind), planner=lambda *_: Proposal(action="READ_FILE", reason="Inspect", target="../../secret"), runner=lambda **_: (_ for _ in ()).throw(AssertionError("must not execute")))
    assert result["status"] == "needs_review" and "tool.rejected" in events
    plan = iter([Proposal(action="READ_FILE", reason="Inspect", target="app.py"), Proposal(action="RUN_TESTS", reason="Test", target=""), Proposal(action="CONCLUDE", reason="Done", target="")])
    result = investigate("issue", lambda *_: None, planner=lambda *_: next(plan), runner=lambda **kw: SandboxResult(1 if kw["action"] == "test" else 0, "output", False), hypothesis_fn=lambda *_: Hypothesis(explanation="Claim", supporting_evidence_ids=["invented"], contradictions=[], unresolved_questions=[]))
    assert result["status"] == "needs_review"
