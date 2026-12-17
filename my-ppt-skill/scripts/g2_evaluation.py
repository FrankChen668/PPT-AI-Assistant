"""Small, file-based contracts shared by the G2 fixed and blind runners."""

from __future__ import annotations

import hashlib
import json
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from quality.report_io import sha256_file

COHORT_ROLES = {"diagnosis", "regression", "holdout"}
COHORT_FAMILIES = {"reconstruction", "generation"}
MEASUREMENT_DIMENSIONS = (
    "structural_correctness",
    "visual_quality",
    "editability",
    "similarity_fidelity",
    "native_delivery",
)
MEASUREMENT_STATUSES = {
    "pass",
    "fail",
    "reviewed",
    "pending",
    "not_measured",
    "not_applicable",
}


def validate_cohort_entry(entry: dict[str, Any]) -> dict[str, Any]:
    sample_id = str(entry.get("sample_id") or "").strip()
    role = str(entry.get("role") or "").strip().lower()
    family = str(entry.get("family") or "").strip().lower()
    exposure = str(entry.get("exposure") or "").strip().lower()
    if not sample_id:
        raise ValueError("cohort entry requires sample_id")
    if role not in COHORT_ROLES:
        raise ValueError(f"unsupported cohort role: {role or '(empty)'}")
    if family not in COHORT_FAMILIES:
        raise ValueError(f"unsupported cohort family: {family or '(empty)'}")
    if role == "holdout":
        if exposure == "seen":
            raise ValueError("seen sample cannot be holdout")
        if exposure != "sealed_unseen":
            raise ValueError("holdout requires sealed_unseen exposure")
    return {"sample_id": sample_id, "role": role, "family": family, "exposure": exposure}


def build_measurement(**dimensions: tuple[str, str]) -> dict[str, dict[str, str]]:
    if set(dimensions) != set(MEASUREMENT_DIMENSIONS):
        raise ValueError("measurement must include all measurement dimensions separately")
    result: dict[str, dict[str, str]] = {}
    for name in MEASUREMENT_DIMENSIONS:
        status, evidence = dimensions[name]
        normalized = str(status).strip().lower()
        if normalized not in MEASUREMENT_STATUSES:
            raise ValueError(f"unsupported measurement status for {name}: {status}")
        result[name] = {"status": normalized, "evidence": str(evidence).strip()}
    return result


@dataclass(frozen=True)
class FileSnapshot:
    path: str
    sha256: str


@dataclass(frozen=True)
class FileChange:
    path: str
    change: str
    before_sha256: str | None
    sha256: str | None


def snapshot_files(root: Path) -> tuple[FileSnapshot, ...]:
    if not root.is_dir():
        return ()
    return tuple(
        FileSnapshot(path.relative_to(root).as_posix(), sha256_file(path))
        for path in sorted(root.rglob("*"))
        if path.is_file()
    )


def changed_files(
    before: tuple[FileSnapshot, ...], after: tuple[FileSnapshot, ...]
) -> tuple[FileChange, ...]:
    before_by_path = {record.path: record for record in before}
    after_by_path = {record.path: record for record in after}
    changes: list[FileChange] = []
    for path in sorted(before_by_path.keys() | after_by_path.keys()):
        old = before_by_path.get(path)
        new = after_by_path.get(path)
        if old is None:
            changes.append(FileChange(path, "created", None, new.sha256 if new else None))
        elif new is None:
            changes.append(FileChange(path, "deleted", old.sha256, None))
        elif old.sha256 != new.sha256:
            changes.append(FileChange(path, "modified", old.sha256, new.sha256))
    return tuple(changes)


def _snapshot_records(records: tuple[FileSnapshot, ...]) -> list[dict[str, str]]:
    return [{"path": record.path, "sha256": record.sha256} for record in records]


def _change_records(records: tuple[FileChange, ...]) -> list[dict[str, Any]]:
    return [
        {
            "path": record.path,
            "change": record.change,
            "before_sha256": record.before_sha256,
            "sha256": record.sha256,
        }
        for record in records
    ]


def code_identity(repo_root: Path) -> dict[str, Any]:
    root = repo_root.resolve()
    code_paths = ["workbench", "my-ppt-skill/scripts", "my-ppt-skill/tests", "docs/architecture/semantic-spine.json"]
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        tracked_diff = subprocess.run(
            ["git", "diff", "--binary", "HEAD", "--", *code_paths], cwd=root, capture_output=True, check=True
        ).stdout
        tracked_paths = subprocess.run(
            ["git", "diff", "--name-only", "HEAD", "--", *code_paths],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        untracked_paths = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "--", *code_paths],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return {"revision": "unavailable", "working_tree_dirty": "unavailable", "working_tree_diff_sha256": "unavailable"}
    paths = sorted(set(tracked_paths + untracked_paths))
    records = [
        {"path": name.replace("\\", "/"), "sha256": sha256_file(root / name) if (root / name).is_file() else "deleted"}
        for name in paths
    ]
    diff_payload = tracked_diff + json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
    diff_sha256 = hashlib.sha256(diff_payload).hexdigest()
    return {
        "revision": revision,
        "working_tree_dirty": bool(paths),
        "working_tree_diff_sha256": diff_sha256,
        "code_sha256": hashlib.sha256(f"{revision}:{diff_sha256}".encode("utf-8")).hexdigest(),
    }


def _display_path(path: Path, roots: list[Path]) -> str:
    resolved = path.resolve()
    for root in roots:
        try:
            return resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    return path.name


def _file_records(paths: list[Path]) -> list[dict[str, str]]:
    roots = [path.resolve().parent for path in paths]
    records = [
        {"path": _display_path(path, roots), "sha256": sha256_file(path)}
        for path in paths
        if path.is_file()
    ]
    return sorted(records, key=lambda record: record["path"])


def _records_digest(records: list[dict[str, str]]) -> str:
    payload = json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def evaluator_bundle_sha256(paths: list[Path]) -> str:
    return _records_digest(_file_records(paths))


def evaluator_bundle_paths(skill_dir: Path, *, include_blind_review: bool = False) -> list[Path]:
    relative_paths = [
        "scripts/g2_evaluation.py",
        "scripts/run_fixed_baseline.py",
        "scripts/qa_project.py",
        "scripts/lint_svg_layout.py",
        "scripts/safe_area_profiles.py",
        "scripts/auto_copyfit_svg.py",
        "scripts/aesthetic_critic.py",
        "scripts/svg_quality_checker.py",
        "scripts/build_project.py",
        "scripts/svg_to_pptx.py",
        "scripts/pipeline/stages.py",
        # Carries `load_qa_report_for_run`: the refusal that decides whether a strict-QA reading belongs to
        # this run. Editing it can change what an arm reports, so it is part of the evaluator identity.
        "scripts/quality/report_io.py",
        # Measures the source-side typography geometry the Typography Gate is graded against, and
        # freezes it. Editing the instrument can change what an arm claims about the source.
        "scripts/pipeline/source_ink.py",
        "scripts/experiments/g3_typography_freeze.py",
    ]
    if include_blind_review:
        relative_paths.extend(
            ["scripts/run_blind_eval_baseline.py", "scripts/export_blind_manual_review_queue.py"]
        )
    return [skill_dir / relative for relative in relative_paths]


def evaluator_bundle_record(paths: list[Path]) -> dict[str, Any]:
    files = _file_records(paths)
    return {"sha256": _records_digest(files), "files": files}


def measurement_for_runner(*, mode: str, status: str, family: str) -> dict[str, dict[str, str]]:
    delivered = str(status).strip().lower()
    delivery_status = delivered if mode == "release-safe" and delivered in {"pass", "fail"} else "not_measured"
    return build_measurement(
        structural_correctness=("not_measured", "fixed runner does not isolate structural correctness"),
        visual_quality=("not_measured", "requires human visual review"),
        editability=("not_measured", "requires native-object inspection"),
        similarity_fidelity=(
            "not_applicable" if family == "generation" else "not_measured",
            "not applicable to generation" if family == "generation" else "no fidelity evaluator attached",
        ),
        native_delivery=(
            delivery_status,
            f"{mode} runner exit status: {status}" if delivery_status != "not_measured" else "mode does not measure native delivery",
        ),
    )


def build_run_identity(
    *,
    experiment_id: str | None = None,
    run_id: str | None = None,
    started_at: str | None = None,
    code: dict[str, Any],
    runtime_component: str,
    sample: dict[str, Any],
    sample_context: dict[str, Any] | None = None,
    input_files: list[Path],
    prompt: str | None,
    prompt_variant_id: str | None = None,
    generation: dict[str, Any],
    evaluator_files: list[Path],
    output_files: list[Path],
    native_render_files: list[Path] | None = None,
    input_snapshot: tuple[FileSnapshot, ...] | None = None,
    output_changes: tuple[FileChange, ...] | None = None,
) -> dict[str, Any]:
    cohort = validate_cohort_entry(sample)
    sample_details = dict(sample_context or cohort)
    sample_digest = hashlib.sha256(
        json.dumps(sample_details, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if input_snapshot is not None and input_files:
        raise ValueError("provide input_snapshot or input_files, not both")
    if output_changes is not None and output_files:
        raise ValueError("provide output_changes or output_files, not both")
    inputs = _snapshot_records(input_snapshot) if input_snapshot is not None else _file_records(input_files)
    outputs = _change_records(output_changes) if output_changes is not None else _file_records(output_files)
    evaluators = _file_records(evaluator_files)
    prompt_record = (
        {"status": "available", "sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest()}
        if prompt is not None
        else {"status": "not_applicable"}
    )
    generation_record = dict(generation)
    required_generation_facts = {"provider", "model", "params", "fallback_used"}
    missing_generation_facts = required_generation_facts - set(generation_record)
    if missing_generation_facts:
        raise ValueError(f"run identity missing generation facts: {', '.join(sorted(missing_generation_facts))}")
    generation_record.setdefault("actual_model_version", "unavailable")
    params = generation_record.get("params")
    generation_record["params_sha256"] = (
        hashlib.sha256(json.dumps(params, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        if params is not None
        else None
    )
    generation_record.setdefault(
        "actual_provider", generation_record.get("provider") if generation_record.get("status") != "unavailable" else None
    )
    generation_record.setdefault(
        "actual_model", generation_record.get("model") if generation_record.get("status") != "unavailable" else None
    )
    generation_record.setdefault("actual_fallback_used", generation_record.get("fallback_used"))
    native_records = _file_records(native_render_files or [])
    evaluator_digest = _records_digest(evaluators)
    input_digest = hashlib.sha256(
        json.dumps(
            {"files": inputs, "sample_contract_sha256": sample_digest},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    output_digest = _records_digest(outputs)
    resolved_experiment_id = experiment_id or "unassigned"
    prompt_hash = prompt_record.get("sha256")
    native_render_hash = _records_digest(native_records) if native_records else None
    return {
        "schema": "g2-run-identity-v1",
        "run_id": run_id or str(uuid.uuid4()),
        "experiment_id": resolved_experiment_id,
        "experiment_id_status": "provided" if experiment_id else "unassigned",
        "started_at": started_at,
        "code": dict(code),
        "code_sha": code.get("code_sha256", code.get("revision", "unavailable")),
        "code_dirty_state_or_diff_hash": {
            "dirty": code.get("working_tree_dirty", "unavailable"),
            "diff_sha256": code.get("working_tree_diff_sha256", "unavailable"),
        },
        "runtime_component": runtime_component,
        "runtime_component_id": runtime_component,
        "sample": {**cohort, "contract": sample_details, "contract_sha256": sample_digest},
        "sample_id": cohort["sample_id"],
        "input": {"files": inputs, "sha256": input_digest},
        "input_hash": input_digest,
        "prompt": {**prompt_record, "variant_id": prompt_variant_id},
        "prompt_hash_or_version": prompt_hash or "not_applicable",
        "prompt_variant_id": prompt_variant_id,
        "generation": generation_record,
        "actual_provider": generation_record.get("actual_provider"),
        "actual_model": generation_record.get("actual_model"),
        "model_version_if_available": generation_record.get("actual_model_version", "unavailable"),
        "generation_params_hash": generation_record["params_sha256"],
        "actual_fallback_used": generation_record.get("actual_fallback_used"),
        "evaluator_bundle": {"id": evaluator_digest, "sha256": evaluator_digest, "files": evaluators},
        "evaluator_bundle_id": evaluator_digest,
        "outputs": {
            "files": outputs,
            "sha256": output_digest,
            "native_render": (
                {"status": "available", "files": native_records}
                if native_records
                else {"status": "not_present", "files": []}
            ),
        },
        "output_artifact_hashes": [record["sha256"] for record in outputs if record.get("sha256")],
        "native_render_hash_if_present": native_render_hash,
    }
