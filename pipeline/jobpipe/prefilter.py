"""Rule-based pre-filter: cheap discards before any LLM call.

Rules live in versioned YAML files (pipeline/rules/prefilter_vN.yaml). The version used is
stored on each job, so a discard can always be traced back to the exact rule set.

Unlike v1, there is no per-run cap here: v1 kept the first 15 jobs and silently dropped the
rest. In v2, jobs that pass stay QUEUED and score_with_claude takes at most
MAX_EVALUATIONS_PER_RUN of them; the rest wait for the next run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Rule:
    name: str
    field: str
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class RuleSet:
    version: str
    rules: tuple[Rule, ...]
    discard_closed_postings: bool


@dataclass(frozen=True)
class PrefilterResult:
    passed: bool
    reason: str | None  # e.g. "title: Senior Data Engineer", "years: 3+ years", "closed"


_FIELDS = {"title", "seniority_level", "description"}


def load_rules(path: Path) -> RuleSet:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    rules = []
    for item in data["rules"]:
        if item["field"] not in _FIELDS:
            raise ValueError(f"Rule {item['name']!r}: unknown field {item['field']!r}")
        rules.append(Rule(item["name"], item["field"], re.compile(item["pattern"], re.IGNORECASE)))
    return RuleSet(
        version=str(data["version"]),
        rules=tuple(rules),
        discard_closed_postings=bool(data.get("discard_closed_postings", False)),
    )


def apply_prefilter(
    rules: RuleSet,
    *,
    title: str,
    seniority_level: str,
    description: str,
    is_closed: bool,
) -> PrefilterResult:
    if rules.discard_closed_postings and is_closed:
        return PrefilterResult(False, "closed")
    values = {
        "title": title or "",
        "seniority_level": seniority_level or "",
        "description": description or "",
    }
    for rule in rules.rules:
        match = rule.pattern.search(values[rule.field])
        if match:
            # The level and title rules report the whole field (as v1 did); years the match.
            shown = match.group(0) if rule.field == "description" else values[rule.field]
            return PrefilterResult(False, f"{rule.name}: {shown.strip()}")
    return PrefilterResult(True, None)
