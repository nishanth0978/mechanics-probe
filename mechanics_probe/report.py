"""Shareable reports and comparisons for the built-in evaluation pack."""

from dataclasses import asdict
import json
from math import isfinite
from stat import S_ISREG

from . import __version__
from .cases import BY_ID, GRADES, PACK, VARIANTS, Grade, consistency, grade, strict_json
from .client import STATUSES


MAX_REPORT_BYTES = 64 * 1024
SCHEMA = 1
OUTCOMES = GRADES | {"truncated", "no_text", "stopped_early"}
PAIR_STATES = {"consistent", "inconsistent", "unavailable"}
MODES = {"chat", "stream"}
TOKEN_RANGE = (16, 4096)
TIMEOUT_RANGE = (1, 180)


def run(client, model, cases, max_tokens, stream):
    catalog = client.models()
    selection = "unavailable"
    if catalog.observation.status == "ok":
        selection = "listed" if model in catalog.ids else "not_listed"
    report = {
        "schema": SCHEMA,
        "tool_version": __version__,
        "pack": PACK,
        "mode": "stream" if stream else "chat",
        "max_tokens": max_tokens,
        "timeout_s": client.timeout,
        "discovery": {
            **asdict(catalog.observation),
            "model_count": len(catalog.ids) if catalog.observation.status == "ok" else None,
            "selection": selection,
        },
        "cases": [],
    }
    for case in cases:
        pair = {"id": case.id}
        values = []
        for variant in VARIANTS:
            completion = client.complete(model, case.prompt(variant), max_tokens, stream)
            graded = _grade_completion(case, completion)
            pair[variant] = {
                **asdict(completion.observation),
                "outcome": graded.status if graded else None,
                "finish": completion.finish,
                "first_text_ms": completion.first_text_ms,
                "termination": completion.termination,
                "reasoning_seen": completion.reasoning_seen,
                "completion_tokens": completion.completion_tokens,
            }
            values.append(graded.comparable_value if graded else None)
        pair["consistency"] = consistency(case, *values)
        report["cases"].append(pair)
    return report


def _grade_completion(case, completion):
    if completion.observation.status != "ok":
        return None
    if completion.finish == "length":
        return Grade("truncated")
    if completion.blocked_output or completion.finish not in (None, "stop"):
        return Grade("stopped_early")
    if not completion.text.strip():
        return Grade("no_text")
    return grade(case, completion.text)


def save(report, path):
    # Serialize before opening so invalid content can't leave a partial report.
    encoded = json.dumps(report, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as target:
        target.write(encoded)


def _enum(value, allowed):
    return isinstance(value, str) and value in allowed


def _timing(value):
    return type(value) in (int, float) and 0 <= value <= 360_000 and isfinite(value)


def _valid_variant(row):
    return (
        isinstance(row, dict)
        and _enum(row.get("status"), STATUSES)
        and (row.get("outcome") is None if row["status"] != "ok"
             else _enum(row.get("outcome"), OUTCOMES))
        and _timing(row.get("elapsed_ms"))
        and (row.get("first_text_ms") is None
             or (row["status"] == "ok" and _timing(row["first_text_ms"])
                 and row["first_text_ms"] <= row["elapsed_ms"]))
    )


def _comparison_key(report):
    return (
        report["pack"], report["mode"], report["max_tokens"], report["timeout_s"],
        tuple(pair["id"] for pair in report["cases"]),
    )


def load(path):
    if not S_ISREG(path.stat().st_mode):
        raise ValueError("report must be a regular file")
    with path.open("rb") as source:
        raw = source.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError("report exceeds the size limit")
    try:
        report = strict_json(raw)
    except (ValueError, RecursionError):
        raise ValueError("report is not valid JSON") from None
    if (not isinstance(report, dict) or type(report.get("schema")) is not int
            or report["schema"] != SCHEMA or report.get("pack") != PACK
            or not _enum(report.get("mode"), MODES)):
        raise ValueError("report schema, pack or mode is unsupported")
    for key, bounds in (("max_tokens", TOKEN_RANGE), ("timeout_s", TIMEOUT_RANGE)):
        value = report.get(key)
        if type(value) is not int or not bounds[0] <= value <= bounds[1]:
            raise ValueError("report has invalid run settings")
    rows = report.get("cases")
    if not isinstance(rows, list) or not 1 <= len(rows) <= len(BY_ID):
        raise ValueError("report has an invalid case list")
    seen = set()
    for pair in rows:
        if (not isinstance(pair, dict) or not _enum(pair.get("id"), BY_ID)
                or pair["id"] in seen or not _enum(pair.get("consistency"), PAIR_STATES)
                or not all(_valid_variant(pair.get(variant)) for variant in VARIANTS)):
            raise ValueError("report has an invalid case result")
        seen.add(pair["id"])
    return report


def _outcome(row):
    return row.get("outcome") or row["status"]


def _measure(row):
    http = f", HTTP {row['http_status']}" if row["http_status"] is not None else ""
    text = f"{_outcome(row)} ({row['elapsed_ms']:.1f} ms{http})"
    if row["first_text_ms"] is not None:
        text += f", first text {row['first_text_ms']:.1f} ms"
    if row["completion_tokens"] is not None:
        text += f", {row['completion_tokens']} server-reported tokens"
    if row["termination"] == "finish_then_eof":
        text += ", finish + EOF"
    if row["outcome"] == "no_text" and row["reasoning_seen"]:
        text += ", separate reasoning observed"
    return text


def summary(report):
    discovery = report["discovery"]
    discovery_line = f"Model discovery: {discovery['status']}"
    if discovery["http_status"] is not None:
        discovery_line += f" (HTTP {discovery['http_status']})"
    if discovery["model_count"] is not None:
        selection = "listed" if discovery["selection"] == "listed" else "not listed"
        discovery_line += f", {discovery['model_count']} available, selected model {selection}"
    yield discovery_line
    for pair in report["cases"]:
        yield f"{pair['id']}  {pair['consistency']}"
        for variant in VARIANTS:
            yield f"  {variant:<10} {_measure(pair[variant])}"
    total = len(report["cases"])
    passed = sum(pair[variant]["outcome"] == "pass"
                 for pair in report["cases"] for variant in VARIANTS)
    consistent = sum(pair["consistency"] == "consistent" for pair in report["cases"])
    yield f"{passed}/{total * 2} answers passed, {consistent}/{total} pairs consistent"


def exit_code(report):
    rows = report["cases"]
    if any(pair[variant]["status"] != "ok" for pair in rows for variant in VARIANTS):
        return 2
    if any(pair["consistency"] != "consistent" or
           any(pair[variant]["outcome"] != "pass" for variant in VARIANTS) for pair in rows):
        return 1
    return 0


def compare(before, after):
    if _comparison_key(before) != _comparison_key(after):
        raise ValueError("reports must use the same pack, mode, cases, token cap and timeout")
    yield "Delta is after minus before. Reports omit the model and server settings."
    for old, new in zip(before["cases"], after["cases"]):
        yield f"{old['id']}  {old['consistency']} -> {new['consistency']}"
        for variant in VARIANTS:
            left, right = old[variant], new[variant]
            text = f"  {variant:<10} {_outcome(left)} -> {_outcome(right)}"
            if left["status"] == right["status"] == "ok":
                delta = right["elapsed_ms"] - left["elapsed_ms"]
                text += f", elapsed {delta:+.1f} ms"
                if left.get("first_text_ms") is not None and right.get("first_text_ms") is not None:
                    delta = right["first_text_ms"] - left["first_text_ms"]
                    text += f", first text {delta:+.1f} ms"
            yield text
