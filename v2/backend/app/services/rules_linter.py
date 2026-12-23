"""Deterministic, zero-latency resolution rule-trap linter.

Preserves FULL trailing rules text — never truncates appended Polymarket UMA clarifications.
"""
import re
from typing import Any

CLARIFICATION_HEADER_RE = re.compile(
    r"(?:^|\n)\s*(?:#{1,3}\s*)?(?:\*\*)?(?:clarification|update|amendment|uma clarification|note\s*\d*)\s*[:\-–]",
    re.IGNORECASE,
)

RULE_PATTERNS: list[tuple[str, str, str, re.Pattern[str], str]] = [
    (
        "subjective_authority",
        "high",
        "Subjective / discretionary wording",
        re.compile(r"\b(sole discretion|consensus of credible reporting|credible reporting|broadly agreed|widely reported)\b", re.I),
        "Resolution hinges on judgment or consensus reporting rather than a single machine-verifiable feed.",
    ),
    (
        "cancel_50_50",
        "high",
        "Cancellation / 50-50 settlement clause",
        re.compile(r"\b(50[\s\-–]?50|50/50|0\.5\b|postponed|cancel(?:led|ed)|abandoned|voided)\b", re.I),
        "Delays, cancellations, or unresolved edge cases can force a 50-50 split or adverse settlement.",
    ),
    (
        "one_touch_barrier",
        "high",
        "One-touch / intraday barrier condition",
        re.compile(r"\b(at any time|intraday|touches?|reaches?|hits?|prints? at or (?:above|below)|briefly)\b", re.I),
        "Triggered by a single wick/touch before expiry — behaves differently from a close/expiration digital market.",
    ),
    (
        "timezone_cutoff",
        "medium",
        "Explicit timezone / exact cutoff",
        re.compile(r"\b(\d{1,2}:\d{2}\s*(?:AM|PM)?\s*(?:ET|EST|EDT|UTC|GMT|PT|PST|PDT)|by\s+11:59\s*PM|12:00\s*AM)\b", re.I),
        "Verify the exact hour and timezone against the displayed end date to avoid off-by-one-day traps.",
    ),
    (
        "official_source_delay",
        "medium",
        "Official confirmation / revision lag",
        re.compile(r"\b(official(?:ly)?\s+(?:announcement|release|published|confirmed|results?)|final revised|preliminary)\b", re.I),
        "Informal media calls may NOT resolve the market; capital can stay locked waiting for the named official release.",
    ),
    (
        "dispute_lockup",
        "low",
        "Potential UMA dispute / revision window",
        re.compile(r"\b(uma|optimistic oracle|dispute|revised|recount|certified)\b", re.I),
        "Ambiguous or contested outcomes can trigger oracle disputes that tie up capital past endDate.",
    ),
]


def _extract_quote(text: str, start: int, end: int, radius: int = 80) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    snippet = text[lo:hi].replace("\n", " ").strip()
    snippet = re.sub(r"\s+", " ", snippet)
    if lo > 0:
        snippet = "…" + snippet
    if hi < len(text):
        snippet = snippet + "…"
    return snippet


def _extract_clarifications(text: str) -> list[str]:
    matches = list(CLARIFICATION_HEADER_RE.finditer(text))
    if not matches:
        return []
    clarifications: list[str] = []
    for idx, match in enumerate(matches):
        seg_start = match.start()
        seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(text), seg_start + 1200)
        block = re.sub(r"\s+", " ", text[seg_start:seg_end]).strip()
        if block:
            clarifications.append(block)
    return clarifications


def lint_resolution_rules(
    title: str,
    description: str,
    resolution_source: str = "",
    end_date: str = "",
    updated_at: str = "",
) -> dict[str, Any]:
    """Deterministically inspect FULL title + description + source without truncating trailing text."""
    full_text = (description or "").strip()
    combined = f"{title or ''}\n{full_text}"
    flags: list[dict[str, Any]] = []

    clarifications = _extract_clarifications(full_text)
    if clarifications:
        flags.append(
            {
                "code": "uma_clarification",
                "severity": "high",
                "title": f"Appended clarification/update detected ({len(clarifications)})",
                "quote": clarifications[-1][:360],
                "explanation": "Polymarket appends post-launch clarifications at the tail of rules. Read the latest block carefully before trading.",
            }
        )

    for code, severity, label, pattern, explanation in RULE_PATTERNS:
        m = pattern.search(combined)
        if m:
            flags.append(
                {
                    "code": code,
                    "severity": severity,
                    "title": label,
                    "quote": _extract_quote(combined, m.start(), m.end()),
                    "explanation": explanation,
                }
            )

    if not (resolution_source or "").strip():
        flags.append(
            {
                "code": "missing_resolution_source",
                "severity": "medium",
                "title": "No structured resolutionSource field",
                "quote": "",
                "explanation": "Verify the primary settlement source directly inside the market description text.",
            }
        )

    if not full_text:
        flags.append(
            {
                "code": "empty_rules",
                "severity": "high",
                "title": "Empty resolution rules text",
                "quote": "",
                "explanation": "Do not trade until official resolution criteria are loaded and verified.",
            }
        )

    severities = {f["severity"] for f in flags}
    if "high" in severities:
        risk_level = "high"
    elif "medium" in severities:
        risk_level = "medium"
    else:
        risk_level = "low"

    return {
        "risk_level": risk_level,
        "flag_count": len(flags),
        "flags": flags,
        "clarifications": clarifications,
        "full_rules_chars": len(full_text),
        "resolution_source": (resolution_source or "").strip(),
        "end_date": end_date,
        "updated_at": updated_at,
    }
