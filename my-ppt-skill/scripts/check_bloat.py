#!/usr/bin/env python3
"""Mechanical half of the codebase bloat governance contract.

The frozen threshold lives in ``docs/architecture/codebase-bloat-governance.md``
and is parsed from that document instead of copied here, so the docs and the
gate can never drift into two definitions. Scope is *source assets*: repo-
tracked plus pending (not git-ignored) production Python. Test files,
experiments, generated project runs and workspace artifacts are excluded (see
``SOURCE_ASSET_ANCHOR_EXCLUSIONS`` / ``SOURCE_ASSET_SEGMENT_EXCLUSIONS``).

Enforcement is intentionally split to match what can be attributed:

- Blocking (freeze-split): a source asset above the freeze threshold fails
  unless it appears in ``bloat_baseline.json`` with a recorded line count, and
  an exempt asset may never grow past its recorded baseline. Existing
  violations therefore do not auto-escalate into refactor tasks, but every new
  violation and every growth is blocked.
- Advisory: the ">800 lines needs a split plan" and ">1500 lines only bug
  fixes" rules are Owner/Reviewer judgements about the *intent* of a change;
  a file-count check cannot attribute that, so this script does not pretend to
  enforce them. Ownership is recorded in the governance doc and in
  ``docs/meta-model/ai-control-checks.md``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
REPO_ROOT = ROOT.parent
GOVERNANCE_DOC = REPO_ROOT / "docs" / "architecture" / "codebase-bloat-governance.md"
BASELINE_PATH = SCRIPT_DIR / "bloat_baseline.json"

FREEZE_RULE_RE = re.compile(r"over\s+([\d,]{3,7})\s+lines\s+enters\s+freeze-split")
SPLIT_PLAN_RULE_RE = re.compile(r"over\s+([\d,]{3,7})\s+lines\s+needs\s+a\s+split\s+plan")
HOTSPOT_RULE_RE = re.compile(r"over\s+([\d,]{3,7})\s+lines\s+only\s+accepts\s+bug\s+fixes")

# Source-asset boundaries. Judgements are made per file category defined in the
# governance doc: experiments, generated runs and test files are not source
# assets, so their line counts never gate production.
SOURCE_ASSET_ANCHOR_EXCLUSIONS: tuple[str, ...] = (
    "my-ppt-skill/projects/",  # Generated project runs / benchmark fixtures
    "exports/",
    "qa/",
    "svg_output/",
    "svg_final/",
    "tmp/",
)
SOURCE_ASSET_SEGMENT_EXCLUSIONS: tuple[str, ...] = (
    "experiments/",  # Experiment category
    "tasks/",  # Workbench task run artifacts
)


class BloatThresholds(NamedTuple):
    freeze: int
    split_plan: int | None
    hotspot: int | None


class BloatOutcome(NamedTuple):
    failures: list[str]
    over_limit: list[tuple[str, int]]
    freeze: int


def _read_int(raw: str) -> int:
    return int(raw.replace(",", ""))


def load_bloat_thresholds(doc_text: str) -> BloatThresholds:
    """Read thresholds from the governance doc; never fall back to defaults."""
    freeze_match = FREEZE_RULE_RE.search(doc_text)
    if freeze_match is None:
        raise RuntimeError(
            "cannot attribute freeze-split threshold: no 'over N lines ... freeze-split' "
            f"rule found in {GOVERNANCE_DOC}"
        )
    split_match = SPLIT_PLAN_RULE_RE.search(doc_text)
    hotspot_match = HOTSPOT_RULE_RE.search(doc_text)
    return BloatThresholds(
        freeze=_read_int(freeze_match.group(1)),
        split_plan=_read_int(split_match.group(1)) if split_match else None,
        hotspot=_read_int(hotspot_match.group(1)) if hotspot_match else None,
    )


def _is_excluded(rel_path: str) -> bool:
    if rel_path.startswith(SOURCE_ASSET_ANCHOR_EXCLUSIONS):
        return True
    if any(seg in f"/{rel_path}" for seg in SOURCE_ASSET_SEGMENT_EXCLUSIONS):
        return True
    if "/tests/" in f"/{rel_path}":
        return True
    name = rel_path.rsplit("/", 1)[-1]
    return name.startswith("test_") or name == "conftest.py"


def count_file_lines(path: Path) -> int:
    return len(path.read_bytes().splitlines())


def _git_lines(repo_root: Path, args: list[str]) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {(result.stderr or result.stdout).strip()}")
    return [line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()]


def source_asset_counts(repo_root: Path = REPO_ROOT) -> dict[str, int]:
    """Line counts for candidate source assets in the working tree.

    Candidates are repo-tracked Python plus pending Python that is not
    git-ignored (``git ls-files --others --exclude-standard``), so a
    not-yet-committed oversized file is caught in the local run, not only
    after it lands on main, while ignored generated artifacts stay out by
    ``.gitignore``. ``_is_excluded`` enforces the source-asset category
    boundary on top of that. Counting always reads the working-tree file, so
    local edits to hotspots are measured before commit.
    """
    rel_paths = _git_lines(repo_root, ["ls-files", "--", "*.py"]) + _git_lines(
        repo_root, ["ls-files", "--others", "--exclude-standard", "--", "*.py"]
    )
    counts: dict[str, int] = {}
    for rel in sorted(set(rel_paths)):
        if not rel.endswith(".py") or _is_excluded(rel):
            continue
        path = repo_root / rel
        if not path.is_file():
            continue
        counts[rel] = count_file_lines(path)
    return counts


def _load_baseline(path: Path) -> tuple[dict[str, int], list[str]]:
    if not path.exists():
        raise RuntimeError(f"missing bloat baseline file: {path}")
    payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    raw_items = payload.get("exempt")
    if not isinstance(raw_items, list):
        raise RuntimeError(f"bloat baseline 'exempt' must be a list: {path}")
    exempt: dict[str, int] = {}
    seen: set[str] = set()
    failures: list[str] = []
    for item in raw_items:
        if not isinstance(item, dict):
            failures.append(f"bloat_baseline: invalid exempt entry (not an object): {item!r}")
            continue
        rel = str(item.get("path", "")).strip().replace("\\", "/")
        baseline = item.get("baseline_lines")
        if not rel or not isinstance(baseline, int) or baseline < 0:
            failures.append(f"bloat_baseline: invalid exempt entry (need path + baseline_lines): {item!r}")
            continue
        if rel in seen:
            failures.append(f"bloat_baseline: duplicate exempt path: {rel}")
            continue
        seen.add(rel)
        exempt[rel] = baseline
    return exempt, failures


def check_bloat(
    counts: dict[str, int],
    thresholds: BloatThresholds,
    baseline: dict[str, int],
    baseline_name: str = BASELINE_PATH.name,
) -> BloatOutcome:
    """Compare source-asset line counts against the freeze threshold plus baseline."""
    failures: list[str] = []
    over_limit: list[tuple[str, int]] = []
    for rel, lines in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if lines <= thresholds.freeze:
            continue
        recorded = baseline.get(rel)
        if recorded is None:
            failures.append(
                f"NEW FREEZE-SPLIT VIOLATION: {rel} has {lines} lines "
                f"(threshold: over {thresholds.freeze} lines, "
                f"source: {GOVERNANCE_DOC.name}); split the file or get an "
                "explicit baseline entry from the Owner"
            )
            continue
        over_limit.append((rel, lines))
        if lines > recorded:
            failures.append(
                f"BASELINE GROWTH: {rel} grew to {lines} lines beyond its recorded "
                f"baseline {recorded} in {baseline_name}; exempt hotspots "
                "accept extraction work, not net growth"
            )
    orphan_baselines = sorted(set(baseline) - set(counts))
    for rel in orphan_baselines:
        failures.append(
            f"STALE BASELINE: bloat_baseline exempts '{rel}' but it is no longer "
            "a tracked source asset; remove the entry or restore the file"
        )
    return BloatOutcome(failures=failures, over_limit=over_limit, freeze=thresholds.freeze)


def run_check(repo_root: Path = REPO_ROOT, baseline_path: Path = BASELINE_PATH) -> BloatOutcome:
    doc_path = repo_root / "docs" / "architecture" / "codebase-bloat-governance.md"
    thresholds = load_bloat_thresholds(doc_path.read_text(encoding="utf-8"))
    counts = source_asset_counts(repo_root)
    baseline, baseline_failures = _load_baseline(baseline_path)
    outcome = check_bloat(counts, thresholds, baseline, baseline_name=baseline_path.name)
    return BloatOutcome(
        failures=baseline_failures + outcome.failures,
        over_limit=outcome.over_limit,
        freeze=thresholds.freeze,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--baseline", type=Path, default=BASELINE_PATH)
    args = parser.parse_args(argv)
    try:
        outcome = run_check(args.repo_root, args.baseline)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr, flush=True)
        return 1
    print(f"bloat check: freeze threshold {outcome.freeze} lines (source: {GOVERNANCE_DOC})")
    if outcome.over_limit:
        print(f"current over-limit (baseline-exempt, {len(outcome.over_limit)}):")
        for rel, lines in outcome.over_limit:
            print(f"  - {rel}: {lines} lines")
    else:
        print("current over-limit: none")
    if outcome.failures:
        print(f"bloat check FAILED with {len(outcome.failures)} issue(s):", file=sys.stderr)
        for failure in outcome.failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1
    print("bloat check passed (no new violations, no baseline growth).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
