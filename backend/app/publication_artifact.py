"""Validate and reconstruct the single permitted fixture patch."""
import hashlib
import re

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?:.*)\n$")
SECRET = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9_]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b|\bAKIA[A-Z0-9]{16}\b")


def apply_fixture_diff(source: str, diff: str) -> str:
    if len(source.encode()) > 100000 or len(diff.encode()) > 200000:
        raise ValueError("Artifact exceeds size limit")
    if not source.endswith("\n") or not diff.endswith("\n"):
        raise ValueError("Only newline-terminated text is supported")
    lines = diff.splitlines(keepends=True)
    if len(lines) < 3 or lines[:2] != ["--- a/app.py\n", "+++ b/app.py\n"]:
        raise ValueError("Only modifications to app.py are allowed")
    original = source.splitlines(keepends=True)
    output = []
    cursor = 0
    index = 2
    while index < len(lines):
        match = HUNK.fullmatch(lines[index])
        if not match:
            raise ValueError("Invalid diff hunk or additional file")
        old_start, old_count, new_start, new_count = (int(match.group(1)), int(match.group(2) or 1), int(match.group(3)), int(match.group(4) or 1))
        target = old_start - 1 if old_count else old_start
        if target < cursor or target > len(original):
            raise ValueError("Overlapping or invalid hunks")
        output.extend(original[cursor:target])
        cursor = target
        if new_start != len(output) + (0 if new_count == 0 else 1):
            raise ValueError("Inconsistent new-file hunk position")
        index += 1
        removed = added = 0
        while index < len(lines) and lines[index][:1] in {" ", "+", "-"}:
            line = lines[index]
            if line.startswith("--- ") or line.startswith("+++ "):
                raise ValueError("Additional file is forbidden")
            if line[0] in " -":
                if cursor >= len(original) or original[cursor] != line[1:]:
                    raise ValueError("Patch does not match source")
                cursor += 1
                removed += 1
            if line[0] in " +":
                output.append(line[1:])
                added += 1
            index += 1
        if removed != old_count or added != new_count:
            raise ValueError("Incorrect hunk lengths")
    output.extend(original[cursor:])
    result = "".join(output)
    if result == source:
        raise ValueError("Patch has no changes")
    if SECRET.search(result):
        raise ValueError("Candidate contains a blocked credential pattern")
    return result


def verified_artifact(events):
    start = next((i for i in range(len(events) - 1, -1, -1) if events[i].event_type == "repair.authorised"), None)
    if start is None:
        raise ValueError("Missing repair authorisation")
    prior = events[:start]
    events = events[start:]
    completed = next((e for e in reversed(events) if e.event_type == "repair.completed" and e.details.get("status") == "fixture_passed"), None)
    if not completed:
        raise ValueError("No passing fixture repair")
    digest = completed.details.get("sha256")
    diff = completed.details.get("diff")
    if not isinstance(diff, str) or not isinstance(digest, str) or hashlib.sha256(diff.encode()).hexdigest() != digest:
        raise ValueError("Patch digest mismatch")
    passed = next((e for e in reversed(events) if e.event_type == "patch.tested" and e.details.get("sha256") == digest and e.details.get("exit_code") == 0 and not e.details.get("timed_out")), None)
    proposed = next((e for e in reversed(events) if e.event_type == "patch.proposed" and e.details.get("sha256") == digest and e.details.get("diff") == diff), None)
    baseline = next((e for e in reversed(events) if e.event_type == "reproduction" and e.details.get("exit_code") == 1 and not e.details.get("timed_out")), None)
    if not passed or not proposed or not baseline or passed.details.get("number") != proposed.details.get("number"):
        raise ValueError("Missing matching test or baseline evidence")
    hypothesis = next((e for e in reversed(prior) if e.event_type == "hypothesis.proposed"), None)
    references = set(hypothesis.details.get("supporting_evidence_ids", [])) if hypothesis else set()
    source_event = next((e for e in reversed(prior) if e.event_type == "tool.completed" and e.details.get("id") in references and e.details.get("action") == "READ_FILE" and e.details.get("target") == "app.py" and e.details.get("exit_code") == 0), None)
    if not source_event or not isinstance(source_event.details.get("output"), str):
        raise ValueError("Missing source evidence")
    source = source_event.details["output"]
    return {"digest": digest, "diff": diff, "source": source, "candidate": apply_fixture_diff(source, diff), "attempt": passed.details["number"], "test_output": str(passed.details.get("output", ""))[:12000], "baseline_output": str(baseline.details.get("output", ""))[:12000], "reasoning": str(proposed.details.get("reasoning", ""))[:4000]}
