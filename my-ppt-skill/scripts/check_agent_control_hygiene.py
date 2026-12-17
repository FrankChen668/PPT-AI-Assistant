#!/usr/bin/env python3
"""Ratchet agent-control document lifecycle without rewriting historical debt."""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent
AGENT_CONTROL_DIR = REPO_ROOT / "docs" / "agent-control"
LIFECYCLE_CUTOFF = date(2026, 8, 9)
PROCESS_PATTERNS = (
    "AI_CHANGE_SPEC-*.md",
    "STAGE_REVIEW-*.md",
    "COMPLETION-*.md",
)
ACTIVE_STATUSES = {"active", "approved", "in_progress", "ready_for_review"}

# Authorization bodies (the "当前唯一执行授权" contract) are the only docs whose
# committed/remote state is machine-verified below. This is deliberately narrow:
# it never invents a second authority, it only checks that a body which DECLARES
# itself the effective source_of_truth is actually reproducible against git facts.
AUTHORIZATION_DOC_TYPE = "next_authority"
MAIN_REF_CANDIDATES = ("origin/main", "upstream/main", "main")
BASELINE_SHA_RE = re.compile(r"\b[0-9a-f]{40}\b")


@dataclass(frozen=True)
class HygieneIssue:
    code: str
    path: str
    message: str


FRONTMATTER_RE = re.compile(r"\A---\s*\n(?P<body>.*?)\n---\s*\n", re.DOTALL)
FIELD_RE = re.compile(r"^(?P<key>[A-Za-z0-9_-]+):\s*(?P<value>.*?)\s*$")


def read_frontmatter(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}
    result: dict[str, str] = {}
    for raw_line in match.group("body").splitlines():
        field = FIELD_RE.match(raw_line)
        if field:
            result[field.group("key")] = field.group("value").strip("\"'")
    return result


def parse_updated(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def iter_top_level_process_docs(agent_control_dir: Path) -> list[Path]:
    paths: set[Path] = set()
    for pattern in PROCESS_PATTERNS:
        paths.update(agent_control_dir.glob(pattern))
    return sorted(path for path in paths if path.is_file())


def check_agent_control_lifecycle(
    agent_control_dir: Path = AGENT_CONTROL_DIR,
    cutoff: date = LIFECYCLE_CUTOFF,
) -> list[HygieneIssue]:
    issues: list[HygieneIssue] = []
    active_current: list[Path] = []

    for path in iter_top_level_process_docs(agent_control_dir):
        metadata = read_frontmatter(path)
        status = metadata.get("status", "").strip().lower()
        updated = parse_updated(metadata.get("updated"))

        # Ratchet only new/updated process docs. Historical debt before the cutoff
        # is intentionally not converted into a surprise all-repo migration.
        if updated is None or updated < cutoff:
            continue

        if status == "completed":
            issues.append(
                HygieneIssue(
                    "completed-process-doc-in-active-control",
                    str(path.relative_to(agent_control_dir.parent.parent)),
                    "Completed process records must move to docs/agent-control/archive/ before merge-ready.",
                )
            )

        if path.name.startswith("AI_CHANGE_SPEC-") and status in ACTIVE_STATUSES:
            active_current.append(path)

    if len(active_current) > 1:
        issues.append(
            HygieneIssue(
                "multiple-active-change-specs",
                "docs/agent-control",
                "At most one post-cutoff active AI_CHANGE_SPEC-* may live at the top level; "
                "split future work into backlog/research or archive completed records.",
            )
        )

    return issues


def _run_git(repo_root: Path, args: list[str]) -> tuple[int, str]:
    """Run a git command rooted at repo_root; never raise, callers decide meaning."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, ValueError):
        return 127, ""
    return proc.returncode, proc.stdout.strip()


def _is_git_repo(repo_root: Path) -> bool:
    code, _ = _run_git(repo_root, ["rev-parse", "--is-inside-work-tree"])
    return code == 0


def _resolve_main_ref(repo_root: Path) -> str | None:
    for ref in MAIN_REF_CANDIDATES:
        code, _ = _run_git(repo_root, ["rev-parse", "--verify", "--quiet", ref])
        if code == 0:
            return ref
    return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def iter_authorization_bodies(agent_control_dir: Path) -> list[Path]:
    """Return top-level docs that declare themselves the execution-authorization body."""
    bodies: list[Path] = []
    for path in sorted(agent_control_dir.glob("*.md")):
        if not path.is_file():
            continue
        metadata = read_frontmatter(path)
        if metadata.get("doc_type", "").strip().lower() == AUTHORIZATION_DOC_TYPE:
            bodies.append(path)
    return bodies


def _declares_effective_authority(metadata: dict[str, str]) -> bool:
    status = metadata.get("status", "").strip().lower()
    source_of_truth = metadata.get("source_of_truth", "").strip().lower() == "true"
    return source_of_truth and status in ACTIVE_STATUSES


def _rev_list_count(repo_root: Path, sha: str, main_ref: str) -> int | None:
    """Best-effort rev-list count for diagnostic detail; None when not computable."""
    code, out = _run_git(repo_root, ["rev-list", "--count", f"{sha}..{main_ref}"])
    return int(out) if code == 0 and out.isdigit() else None


def _baseline_sha(text: str) -> str | None:
    """Extract a frozen 40-hex execution baseline from the EXECUTION_BASELINE line.

    Returns None when the body does not pin a concrete revision (e.g. it says
    "resolve latest origin/main at G0"), in which case there is no frozen baseline
    to reconcile and the remote relationship is intentionally not judged.
    """
    for raw_line in text.splitlines():
        if raw_line.strip().startswith("EXECUTION_BASELINE:"):
            match = BASELINE_SHA_RE.search(raw_line)
            if match:
                return match.group(0)
    return None


def check_authorization_body_integrity(
    repo_root: Path,
    agent_control_dir: Path = AGENT_CONTROL_DIR,
) -> list[HygieneIssue]:
    """Verify each declared-effective authorization body against reproducible git facts.

    Only two machine-checkable conditions are applied, and only to a body that
    itself declares it is the active source_of_truth authorization:
      A. the body must be committed (no uncommitted diff) so the effective contract
         is a recorded revision, not a floating local rewrite; and
      B. if the body pins a concrete EXECUTION_BASELINE revision, that revision must
         exist and be an ancestor of the remote main it claims, so the declared clean
         baseline can actually be established. A body explicitly downgraded out of the
         active/source_of_truth set is skipped, which is the sanctioned "make it an
         un-effective draft" escape. "Behind" is deliberately NOT a hard failure: any
         committed body pinning a concrete sha is >=1 behind its own recording commit,
         and main legitimately advances during a gate's lifetime, so behind-count is an
         Owner judgment (superseded) rather than a mechanical violation.
    """
    if not _is_git_repo(repo_root):
        return []

    issues: list[HygieneIssue] = []
    main_ref = _resolve_main_ref(repo_root)

    for path in iter_authorization_bodies(agent_control_dir):
        metadata = read_frontmatter(path)
        if not _declares_effective_authority(metadata):
            continue

        try:
            rel = path.relative_to(repo_root).as_posix()
        except ValueError:
            rel = str(path)

        # Condition A: uncommitted diff on a body that claims effective authority.
        code, porcelain = _run_git(repo_root, ["status", "--porcelain", "--", rel])
        if code == 0 and porcelain:
            _, numstat = _run_git(repo_root, ["diff", "--numstat", "--", rel])
            added = deleted = 0
            for line in numstat.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2:
                    if parts[0].isdigit():
                        added = int(parts[0])
                    if parts[1].isdigit():
                        deleted = int(parts[1])
            untracked = porcelain.startswith("??")
            scale = "全新未跟踪文件" if untracked else f"+{added}/-{deleted} 行未提交差异"
            issues.append(
                HygieneIssue(
                    "authorization-body-uncommitted",
                    rel,
                    "声明为有效执行授权正文(source_of_truth+active)存在未提交差异"
                    f"({scale})；授权正文必须先固化为可核对修订，或显式降级为未生效草稿。",
                )
            )

        # Condition B: pinned baseline vs remote main (only when a concrete sha is declared).
        if main_ref is None:
            continue
        sha = _baseline_sha(_read_text(path))
        if sha is None:
            continue
        code, _ = _run_git(repo_root, ["cat-file", "-e", f"{sha}^{{commit}}"])
        if code != 0:
            issues.append(
                HygieneIssue(
                    "authorization-baseline-unresolvable",
                    rel,
                    f"正文冻结的执行基线 {sha[:12]} 在本仓库不可解析，无法建立声明的干净基线。",
                )
            )
            continue
        code, _ = _run_git(repo_root, ["merge-base", "--is-ancestor", sha, main_ref])
        if code != 0:
            behind_ref = _rev_list_count(repo_root, sha, main_ref)
            detail = (
                f"（与 {main_ref} 分叉，rev-list {sha}..{main_ref} = {behind_ref}）"
                if behind_ref is not None
                else ""
            )
            issues.append(
                HygieneIssue(
                    "authorization-baseline-off-mainline",
                    rel,
                    f"正文冻结的执行基线 {sha[:12]} 不是 {main_ref} 的祖先{detail}，"
                    "无法按正文声明建立干净基线；该授权正文属陈旧或与远端主线分叉的本地改写，"
                    "需重绑最新基线后提交，或显式降级为未生效草稿。",
                )
            )

    return issues


def main() -> int:
    issues = check_agent_control_lifecycle()
    issues = issues + check_authorization_body_integrity(REPO_ROOT, AGENT_CONTROL_DIR)
    if issues:
        print("Agent-control hygiene check failed:", file=sys.stderr)
        for issue in issues:
            print(f"- [{issue.code}] {issue.path}: {issue.message}", file=sys.stderr)
        return 1
    print("Agent-control hygiene check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
