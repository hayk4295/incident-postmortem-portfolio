#!/usr/bin/env python3
"""Validate a local incident draft and generate a blameless postmortem."""
import argparse
from datetime import date, datetime, timezone
from html import escape
import json
from pathlib import Path
import re
import sys

MAX_FILE = 512 * 1024
ID = re.compile(r"[A-Z][A-Z0-9-]{1,39}")
PLACEHOLDERS = {"tbd", "unassigned", "unknown", "n/a", "none", "-"}
MILESTONES = ("started", "detected", "mitigated", "resolved")


def field(obj, key, limit=1000):
    value = obj.get(key)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError(f"{key} must be a nonblank string up to {limit} characters")
    value = value.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f"{key} must be a single line without control characters")
    return value


def array(obj, key, low=1, high=100):
    value = obj.get(key)
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise ValueError(f"{key} must contain {low}–{high} items")
    return value


def rows(obj, key, low=1, high=100):
    out = array(obj, key, low, high)
    if not all(isinstance(row, dict) for row in out):
        raise ValueError(f"{key} items must be objects")
    return out


def timestamp(raw):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})", raw):
        raise ValueError("timestamps need a date, seconds and explicit UTC offset")
    try:
        dt = datetime.fromisoformat(raw.removesuffix("Z") + ("+00:00" if raw.endswith("Z") else ""))
        return dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError("invalid timestamp") from None


def utc(dt):
    return dt.isoformat().replace("+00:00", "Z")


def calendar_date(raw):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        raise ValueError("action due dates must use YYYY-MM-DD")
    return date.fromisoformat(raw)


def id_value(obj, key):
    value = field(obj, key, 40)
    if not ID.fullmatch(value):
        raise ValueError(f"{key} must be an uppercase ID such as INC-001")
    return value


def detail_record(record, positions):
    status = field(record, "status", 16)
    if status not in {"open", "in-progress", "done"}:
        raise ValueError("action status must be open, in-progress or done")
    owner = field(record, "owner", 120)
    if owner.casefold() in PLACEHOLDERS:
        raise ValueError("follow-up action needs an accountable owner/team")
    due = calendar_date(field(record, "due", 10))
    if due < positions["resolved"].date():
        raise ValueError("follow-up due date cannot precede the UTC resolution date")
    evidence = None
    if status == "done":
        evidence = field(record, "verification", 500)
    return {"id": id_value(record, "id"), "action": field(record, "action", 400),
            "owner": owner, "due": due.isoformat(), "status": status, "verification": evidence}


def prepare(data):
    if not isinstance(data, dict):
        raise ValueError("incident input must be an object")
    key = id_value(data, "incident_id")
    impact = field(data, "impact")
    severity = field(data, "severity", 12)
    if severity not in {"low", "medium", "high", "critical"}:
        raise ValueError("severity must be low, medium, high or critical")
    raw_times = data.get("milestones")
    if not isinstance(raw_times, dict) or set(raw_times) != set(MILESTONES):
        raise ValueError("milestones must contain exactly started, detected, mitigated and resolved")
    positions = {name: timestamp(field(raw_times, name, 64)) for name in MILESTONES}
    if any(positions[a] > positions[b] for a, b in zip(MILESTONES, MILESTONES[1:])):
        raise ValueError("milestones must follow started → detected → mitigated → resolved")
    narrative = data.get("analysis")
    if not isinstance(narrative, dict):
        raise ValueError("analysis must be an object")
    confidence = field(narrative, "confidence", 16)
    if confidence not in {"confirmed", "suspected", "unknown"}:
        raise ValueError("analysis confidence must be confirmed, suspected, or unknown")
    source = field(narrative, "evidence") if confidence == "confirmed" else None
    cause = field(narrative, "summary")
    observations = []
    for event in rows(data, "events", 0):
        moment = timestamp(field(event, "at", 64))
        if not positions["started"] <= moment <= positions["resolved"]:
            raise ValueError("event is outside the incident window")
        observations.append((moment, field(event, "observation")))
    actions = [detail_record(r, positions) for r in rows(data, "actions")]
    if len({r["id"] for r in actions}) < len(actions):
        raise ValueError("duplicate follow-up action ID")
    actions.sort(key=lambda r: (r["due"], r["id"]))

    def seconds(end, start):
        return (positions[end] - positions[start]).total_seconds()

    return {
        "incident_id": key, "title": field(data, "title", 160), "severity": severity,
        "summary": field(data, "summary"), "impact": impact,
        "milestones": {k: utc(v) for k, v in positions.items()},
        "duration_seconds": {
            "time_to_detect": seconds("detected", "started"),
            "detect_to_mitigate": seconds("mitigated", "detected"),
            "time_to_resolve": seconds("resolved", "started"),
        },
        "analysis": {"confidence": confidence, "summary": cause, "evidence": source},
        "events": [{"at": utc(a), "observation": b} for a, b in sorted(observations)],
        "actions": actions,
    }


def inline(value):
    # Escape markup in locally supplied text; no HTML, script or Markdown links.
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", escape(str(value), quote=False))


def markdown(doc):
    out = [
        f"# {inline(doc['incident_id'])}: {inline(doc['title'])}",
        "", "**Severity:** " + doc["severity"], "", "## Summary", "",
        inline(doc["summary"]), "", "## Impact", "", inline(doc["impact"]),
        "", "## Milestones", "",
    ]
    out.extend(f"- **{k.title()}:** {v}" for k, v in doc["milestones"].items())
    out.extend(f"- **{k.replace('_', ' ').title()}:** {v:g} seconds"
               for k, v in doc["duration_seconds"].items())
    out += ["", "## Observations", ""]
    out.extend(f"- {x['at']}: {inline(x['observation'])}" for x in doc["events"])
    if not doc["events"]:
        out.append("No additional observations supplied.")
    analysis = doc["analysis"]
    out += ["", "## Cause assessment", "", f"**Confidence:** {analysis['confidence']}",
            "", inline(analysis["summary"])]
    if analysis["evidence"]:
        out += ["", "**Supporting evidence:** " + inline(analysis["evidence"])]
    out += ["", "## Follow-up actions", "",
            "| ID | Action | Owner | Due (UTC date) | Status | Verification |",
            "| --- | --- | --- | --- | --- | --- |"]
    for r in doc["actions"]:
        values = tuple(inline(r[k] or "Not completed") for k in ("id","action","owner","due","status","verification"))
        out.append("| " + " | ".join(values) + " |")
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path, help="UTF-8 local incident draft")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)
    try:
        with args.draft.open("rb") as handle:
            raw = handle.read(MAX_FILE+1)
        if len(raw) > MAX_FILE:
            raise ValueError("draft exceeds 512 KiB")
        doc = prepare(json.loads(raw))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"Invalid incident draft: {exc}", file=sys.stderr)
        return 2
    print(markdown(doc) if args.format == "markdown" else json.dumps(doc, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
