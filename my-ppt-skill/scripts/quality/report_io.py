#!/usr/bin/env python3
"""Shared QA report read/write helpers for mainline QA and workbench adapters."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_report_json(qa_dir: Path, payload: dict) -> Path:
    qa_dir.mkdir(parents=True, exist_ok=True)
    path = qa_dir / "report.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _validated_packages(metrics: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """The packages this QA run recorded a validation for, and any path it recorded twice.

    A duplicated path is reported rather than collapsed: last-write-wins would silently drop the earlier
    block, and that earlier block is the one whose missing or wrong digest a reader would need to see.
    """
    entries: list[tuple[str, dict[str, Any]]] = []
    for value in metrics.values():
        if isinstance(value, dict) and isinstance(value.get("pptx"), str):
            entries.append((str(value["pptx"]), value))
    packages: dict[str, dict[str, Any]] = {}
    duplicated: list[str] = []
    for path, block in entries:
        if path in packages:
            duplicated.append(path)
            continue
        packages[path] = block
    return packages, sorted(set(duplicated))


def _list_for_message(paths: list[str] | None) -> str:
    return "none" if not paths else " ".join(paths)


def load_qa_report_for_run(project_dir: Path, *, require_strict: bool = True) -> dict[str, Any]:
    """Return ``qa/report.json`` only when it provably describes the deliverables on disk now.

    Three things must hold. The report must name the packages it validated, and each named path must still
    sit inside this project and still hash to the digest recorded beside it. It must cover the whole deck:
    the product writes a byte-bound, single-slide report whenever exactly one slide changed, so deck scope
    cannot depend on what the caller asks for. And a caller citing strict must get a report that claims
    strict. Otherwise the status names every reason it found: a report left behind by an earlier pass reads
    exactly like a clean verdict, and a non-``current`` status means *not measurable*, never *no blockers*.
    """
    report_path = project_dir / "qa" / "report.json"
    if not report_path.is_file():
        return {"status": "absent", "reasons": [f"no report at {report_path}"], "report": None}
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"status": "unreadable", "reasons": [f"{report_path}: {exc}"], "report": None}
    if not isinstance(payload, dict):
        return {"status": "unreadable", "reasons": ["report root is not an object"], "report": None}

    metrics = payload.get("metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    packages, duplicated = _validated_packages(metrics)
    declared_raw = metrics.get("checked_pptx_paths")
    declared = [str(item) for item in declared_raw] if isinstance(declared_raw, list) else None
    failures: list[str] = []
    reasons: list[str] = []

    if duplicated:
        failures.append("unbound")
        reasons.append(f"report records the same package twice: {_list_for_message(duplicated)}")

    if declared is None or not packages:
        failures.append("unbound")
        reasons.append(
            "report names no validated package to match bytes against"
            f" (checked_pptx_paths={_list_for_message(declared)},"
            f" validated_packages={_list_for_message(sorted(packages))})"
        )
    else:
        declared_only = sorted(set(declared) - set(packages))
        validated_only = sorted(set(packages) - set(declared))
        if declared_only or validated_only:
            failures.append("unbound")
            reasons.append(
                "report's declared checked packages disagree with what it validated:"
                f" declared without validation [{_list_for_message(declared_only)}]"
                f" validated but undeclared [{_list_for_message(validated_only)}]"
            )
        root = project_dir.resolve()
        for recorded in sorted(set(declared) & set(packages)):
            binding = packages[recorded]
            raw = Path(recorded)
            resolved = (raw if raw.is_absolute() else root / raw).resolve()
            if not resolved.is_relative_to(root):
                failures.append("foreign")
                reasons.append(f"{recorded} resolves to {resolved}, which is outside {project_dir}")
                continue
            recorded_digest = binding.get("sha256")
            if not isinstance(recorded_digest, str):
                failures.append("unbound")
                reasons.append(f"{resolved} was validated without a recorded sha256")
                continue
            if not resolved.is_file():
                failures.append("stale")
                reasons.append(f"{resolved} no longer exists")
                continue
            actual_digest = sha256_file(resolved)
            if actual_digest != recorded_digest:
                failures.append("stale")
                reasons.append(f"{resolved} now hashes to {actual_digest}, report bound {recorded_digest}")

    checked_slide = metrics.get("checked_slide")
    if isinstance(checked_slide, int):
        failures.append("slide_scoped")
        reasons.append(f"report covers slide {checked_slide} only, which is not a deck verdict")

    layered = payload.get("layered_verdict")
    strict_effective = bool(layered.get("strict_effective")) if isinstance(layered, dict) else False
    if require_strict and not strict_effective:
        failures.append("not_strict")
        reasons.append(
            f"report claims strict_effective={strict_effective}, quality_mode={metrics.get('quality_mode')!r}"
        )

    for status in ("foreign", "unbound", "stale", "slide_scoped", "not_strict"):
        if status in failures:
            return {"status": status, "reasons": reasons, "report": payload}
    return {"status": "current", "reasons": [], "report": payload}


def write_report_markdown(qa_dir: Path, markdown: str) -> Path:
    qa_dir.mkdir(parents=True, exist_ok=True)
    path = qa_dir / "report.md"
    path.write_text(markdown, encoding="utf-8")
    return path


def load_report_markdown_excerpt(project_dir: Path, limit: int = 2000) -> str:
    report_path = project_dir / "qa" / "report.md"
    if not report_path.is_file():
        return ""
    content = report_path.read_text(encoding="utf-8", errors="replace")
    return content[-limit:] if len(content) > limit else content
