from __future__ import annotations

import json
import math
import os
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import http.client
import re
import subprocess
import time
import uuid
import urllib.error
import urllib.request
from contextvars import ContextVar
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree as ET

from workbench.state import add_event, backup_slide_revision, load_status, merge_slide_status, now_iso, resolve_slide_candidate_path, save_status, slide_candidate_path, slide_svg_path
from workbench.deck_facts import deck_fact_prompt_parts
from workbench.slide_generation_stages import (
    normalize_polish_effort,
    run_progressive_slide_generation as _run_progressive_slide_generation,
    run_single_pass_slide_generation as _run_single_pass_slide_generation,
)


from workbench.generation_settings import (
    DEFAULT_DEEPSEEK_BASE_URL,
    DEFAULT_GENERATION_PROVIDER,
    DEFAULT_PROGRESSIVE_VISUALIZATION_ENABLED,
    DEFAULT_SETTINGS_PATH,
    DEFAULT_SILICONFLOW_BASE_URL,
    DEFAULT_XIAOMI_BASE_URL,
    GEMINI_ENDPOINT,
    GEMINI_QUOTA_EXHAUSTED_MESSAGE,
    PROMPT_REQUIRED_MESSAGE,
    PROGRESSIVE_MAX_BLOCKS,
    ConfigMismatchError,
    GenerationConfig,
    load_generation_fallback_chain,
    load_generation_config,
    public_generation_settings,
    update_generation_settings,
    validate_generation_config,
)
from workbench.formal_planning import (
    _skill_function,
    ensure_formal_planning,
)
from workbench.page_director import load_golden_asset_index, select_golden_reference

from workbench.provider_runtime import (
    PROVIDER_OUTCOME_RESPONSE_RECEIVED,
    PROVIDER_OUTCOME_REQUEST_FAILED,
    PROVIDER_USAGE_REPORTED,
    PROVIDER_USAGE_UNAVAILABLE,
    PROVIDER_USAGE_FIELD_CONTRACTS,
    USAGE_UNAVAILABLE_NO_USAGE,
    USAGE_UNAVAILABLE_NOT_PARSABLE,
    USAGE_UNAVAILABLE_BODY_NOT_PARSABLE,
    USAGE_UNAVAILABLE_NO_RESPONSE,
    USAGE_UNAVAILABLE_CONTRACT_UNVERIFIED,
    SENSITIVE_TRACE_KEYS,
    GENERATION_ERROR_LIMIT,
    SECRET_PATTERNS,
    begin_provider_request_attempt_scope,
    reset_provider_request_records,
    drain_provider_request_records,
    sanitize_generation_error_message,
    sanitize_generation_trace,
    _sanitize_generation_trace_value,
    _reset_generation_trace,
    _trace_has_limit_for_provider,
    _GENERATION_TRACE,
    _GENERATION_PROMPT_SHA256,
    _PROVIDER_REQUEST_SCOPE,
    _PROVIDER_REQUEST_ATTEMPTS,
    _PROVIDER_REQUEST_POSTPROCESS,
    _GENERATION_LIMIT_STATE,
    _generate_with_prompt_identity,
    _trace_generation_event,
    _provider_request_failure_reason,
    _provider_usage_for_provider,
    _record_provider_request_attempt,
    _record_provider_request_postprocess,
    _auto_generation_failure_reason,
    _auto_generation_retry_reason,
    _validate_attempt_limits,
    _available_config_key_indexes,
    _has_available_config_key,
    _record_config_limit,
    _record_generation_limit,
    _prune_generation_limit_state,
    _limit_reset_at,
    _next_local_midnight,
    call_gemini_generate as _provider_call_gemini_generate,
    openai_compatible_chat_endpoint,
    provider_display_label,
    call_openai_compatible_generate as _provider_call_openai_compatible_generate,
    last_generation_trace,
    local_generation_now,
    reset_generation_limit_state,
    clear_generation_limit_for_config,
    generation_limit_reason,
    generation_permission_reason,
    generation_busy_reason,
    generation_fallback_reason,
    is_quota_or_rate_limit_error,
    user_facing_generation_error,
    _elapsed_ms,
)


def call_gemini_generate(
    prompt: str,
    config: GenerationConfig,
    timeout: int = 90,
    max_attempts_per_key: int = 3,
    max_total_attempts: int | None = None,
    record_cooldown: bool = True,
    bypass_cooldown: bool = False,
    allow_redirects: bool = False,
) -> str:
    provider_options = {
        "timeout": timeout,
        "max_attempts_per_key": max_attempts_per_key,
        "max_total_attempts": max_total_attempts,
    }
    if not record_cooldown:
        provider_options["record_cooldown"] = False
    if bypass_cooldown:
        provider_options["bypass_cooldown"] = True
    if allow_redirects or bypass_cooldown:
        provider_options["allow_redirects"] = allow_redirects
    return _provider_call_gemini_generate(
        prompt,
        config,
        trace_event=_trace_generation_event,
        clock=local_generation_now,
        **provider_options,
    )


def call_openai_compatible_generate(
    prompt: str,
    config: GenerationConfig,
    timeout: int = 90,
    max_attempts_per_key: int = 3,
    max_total_attempts: int | None = None,
    disable_thinking: bool = False,
    record_cooldown: bool = True,
    bypass_cooldown: bool = False,
    allow_redirects: bool = False,
) -> str:
    provider_options = {
        "timeout": timeout,
        "max_attempts_per_key": max_attempts_per_key,
        "max_total_attempts": max_total_attempts,
        "disable_thinking": disable_thinking,
    }
    if not record_cooldown:
        provider_options["record_cooldown"] = False
    if bypass_cooldown:
        provider_options["bypass_cooldown"] = True
    if allow_redirects or bypass_cooldown:
        provider_options["allow_redirects"] = allow_redirects
    return _provider_call_openai_compatible_generate(
        prompt,
        config,
        trace_event=_trace_generation_event,
        clock=local_generation_now,
        **provider_options,
    )


__all__ = [
    "DEFAULT_DEEPSEEK_BASE_URL",
    "DEFAULT_GENERATION_PROVIDER",
    "DEFAULT_PROGRESSIVE_VISUALIZATION_ENABLED",
    "DEFAULT_SETTINGS_PATH",
    "DEFAULT_SILICONFLOW_BASE_URL",
    "DEFAULT_XIAOMI_BASE_URL",
    "GEMINI_ENDPOINT",
    "GEMINI_QUOTA_EXHAUSTED_MESSAGE",
    "PROMPT_REQUIRED_MESSAGE",
    "PROGRESSIVE_MAX_BLOCKS",
    "GenerationConfig",
    "ConfigMismatchError",
    "call_model_generate",
    "call_slide_model_generate",
    "call_model_generate_with_fallback",
    "clear_generation_limit_for_config",
    "probe_connection_generation",
    "user_facing_generation_error",
    "generation_limit_reason",
    "is_quota_or_rate_limit_error",
    "last_generation_trace",
    "load_generation_fallback_chain",
    "load_generation_config",
    "public_generation_settings",
    "reset_generation_limit_state",
    "reset_provider_request_records",
    "drain_provider_request_records",
    "sanitize_generation_error_message",
    "sanitize_generation_trace",
    "update_generation_settings",
    "validate_generation_config",
]


CONTENT_HANDLING_LABELS = {
    "preserve": "保持原文",
    "polish": "适度润色",
    "expand": "AI 扩写",
}
CONTENT_HANDLING_GUIDANCE = {
    "preserve": "Preserve the user's original wording as much as possible; only trim obvious repetition when needed for fit.",
    "polish": "preserve the original meaning, but improve phrasing, hierarchy, and slide-ready concision where useful.",
    "expand": "Preserve the original intent and expand it into a fuller, clearer consulting-style slide when the brief is thin.",
}
PAGE_STYLE_LABELS = {
    "business_simple": "商务简洁",
    "software_consulting": "软件咨询",
}
PAGE_STYLE_GUIDANCE = {
    "business_simple": "Use a clean business style: restrained palette, clear hierarchy, direct structure, and minimal decoration.",
    "software_consulting": "Use a software consulting style: product/workflow framing, implementation logic, capability maps, and crisp operational labels.",
}


def _normalized_content_handling(value: object) -> str:
    key = str(value or "polish").strip()
    return key if key in CONTENT_HANDLING_LABELS else "polish"


def _normalized_page_style(value: object) -> str:
    key = str(value or "business_simple").strip()
    return key if key in PAGE_STYLE_LABELS else "business_simple"















# One entry per provider whose own published response contract has been read and confirmed.



















def _generation_input_identity(project_path: Path, slide: dict, slide_no: int) -> dict[str, object]:
    paths = (
        "design_spec.md",
        "art_direction.md",
        "reference_pack.json",
        "blueprint.json",
        "slide_visual_plan.json",
        f"agent_tasks/slide_{slide_no:02d}.md",
    )
    files: list[dict[str, object]] = []
    for relative in paths:
        source = project_path / relative
        files.append(
            {
                "path": relative,
                "exists": source.is_file(),
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None,
            }
        )
    slide_fields = {
        key: slide.get(key)
        for key in ("slide_id", "slide_no", "title", "prompt", "page_type", "content_handling", "page_style")
    }
    payload = json.dumps({"files": files, "slide": slide_fields}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "files": files,
        "slide_fields_sha256": hashlib.sha256(
            json.dumps(slide_fields, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
    }


def _generation_code_identity() -> dict[str, object]:
    generation_file = Path(__file__).resolve()
    repo_root = generation_file.parents[1]
    code_paths = ["workbench", "my-ppt-skill/scripts", "my-ppt-skill/tests", "docs/architecture/semantic-spine.json"]
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        tracked_diff = subprocess.run(
            ["git", "diff", "--binary", "HEAD", "--", *code_paths],
            cwd=repo_root,
            capture_output=True,
            check=True,
        ).stdout
        tracked_paths = subprocess.run(
            ["git", "diff", "--name-only", "HEAD", "--", *code_paths],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        untracked_paths = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "--", *code_paths],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        revision = "unavailable"
        tracked_diff = b""
        tracked_paths = []
        untracked_paths = []
    changed_paths = sorted(set(tracked_paths + untracked_paths))
    changed_files = [
        {
            "path": path.replace("\\", "/"),
            "sha256": hashlib.sha256((repo_root / path).read_bytes()).hexdigest()
            if (repo_root / path).is_file()
            else "deleted",
        }
        for path in changed_paths
    ]
    diff_digest = hashlib.sha256(
        tracked_diff + json.dumps(changed_files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "revision": revision,
        "code_sha256": hashlib.sha256(f"{revision}:{diff_digest}".encode("utf-8")).hexdigest(),
        "working_tree_dirty": bool(changed_paths) if revision != "unavailable" else "unavailable",
        "working_tree_diff_sha256": diff_digest,
        "generation_source_sha256": hashlib.sha256(generation_file.read_bytes()).hexdigest(),
    }


def _generation_run_identity(
    *,
    project_name: str,
    slide_no: int,
    input_identity: dict[str, object],
    prompt_sha256s: list[str],
    config: GenerationConfig,
    trace: list[dict],
    code: dict[str, object],
    runtime_component: str,
    run_id: str,
    experiment_id: str | None,
    sample_id: str | None,
    prompt_variant_id: str | None,
    started_at: str,
    output_path: Path | None,
    failure_reason: str = "",
) -> dict[str, object]:
    request_events = [item for item in trace if item.get("event") == "request"]
    success_event = next((item for item in reversed(trace) if item.get("event") == "success"), {})
    last_request = request_events[-1] if request_events else {}
    params = success_event.get("params") or last_request.get("params")
    params_sha256 = (
        hashlib.sha256(json.dumps(params, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        if isinstance(params, dict)
        else None
    )
    output_records = (
        [
            {
                "path": f"svg_output/slide_{slide_no:02d}.svg",
                "sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
            }
        ]
        if output_path is not None and output_path.is_file()
        else []
    )
    resolved_experiment_id = experiment_id or "unassigned"
    actual_provider = success_event.get("provider")
    actual_model = success_event.get("actual_model") or success_event.get("model")
    actual_fallback_used = any(item.get("event") == "fallback_next_provider" for item in trace)
    evaluator_bundle_id = None
    return {
        "schema": "g2-run-identity-v1",
        "run_id": run_id,
        "experiment_id": resolved_experiment_id,
        "experiment_id_status": "provided" if experiment_id else "unassigned",
        "sample_id": sample_id or f"{project_name}:slide-{slide_no}",
        "started_at": started_at,
        "code": code,
        "code_sha": code.get("code_sha256", code.get("revision", "unavailable")),
        "code_dirty_state_or_diff_hash": {
            "dirty": code.get("working_tree_dirty", "unavailable"),
            "diff_sha256": code.get("working_tree_diff_sha256", "unavailable"),
        },
        "runtime_component": runtime_component,
        "runtime_component_id": runtime_component,
        "input": input_identity,
        "input_hash": input_identity.get("sha256"),
        "prompt": {
            "sha256": prompt_sha256s[-1] if len(prompt_sha256s) == 1 else None,
            "sha256s": prompt_sha256s,
            "variant_id": prompt_variant_id,
            "raw_prompt_persisted": False,
        },
        "prompt_hash_or_version": prompt_sha256s[0] if len(prompt_sha256s) == 1 else None,
        "prompt_variant_id": prompt_variant_id,
        "generation": {
            "requested_provider": config.provider,
            "requested_model": config.model,
            "actual_provider": actual_provider,
            "actual_model": actual_model,
            "actual_model_version": success_event.get("actual_model_version") or "unavailable",
            "attempted_provider": last_request.get("provider"),
            "attempted_model": last_request.get("model"),
            "params": params,
            "params_sha256": params_sha256,
            "fallback_used": actual_fallback_used,
            "actual_fallback_used": actual_fallback_used,
            "request_attempts": [
                {
                    key: event.get(key)
                    for key in ("provider", "model", "attempt", "key_index", "key_count", "params", "prompt_sha256")
                    if key in event
                }
                for event in request_events
            ],
            "failure_reason": failure_reason or None,
        },
        "actual_provider": actual_provider,
        "actual_model": actual_model,
        "model_version_if_available": success_event.get("actual_model_version") or "unavailable",
        "generation_params_hash": params_sha256,
        "actual_fallback_used": actual_fallback_used,
        "evaluator_bundle": {
            "id": evaluator_bundle_id,
            "status": "not_run",
            "reason": "generation route does not execute evaluators",
        },
        "evaluator_bundle_id": evaluator_bundle_id,
        "outputs": {
            "files": output_records,
            "output_artifact_hashes": [item["sha256"] for item in output_records],
            "native_render_hash": None,
            "native_render_status": "not_present",
        },
        "output_artifact_hashes": [item["sha256"] for item in output_records],
        "native_render_hash_if_present": None,
    }










































SYSTEMIC_BATCH_PAUSE_REASONS = {
    "provider_quota",
    "provider_rate_limit",
    "provider_permission_denied",
}
TRANSIENT_BATCH_PAUSE_REASONS = {"provider_busy", "provider_timeout"}
TRANSIENT_BATCH_PAUSE_THRESHOLD = 3


def _slide_failure_code(project_path: Path, slide_id: int) -> str:
    status = load_status(project_path) or {}
    for slide in status.get("slides", []):
        if isinstance(slide, dict) and int(slide.get("slide_id") or 0) == int(slide_id):
            return str(slide.get("last_error_code") or "")
    return ""


def _block_remaining_slides_after_pause(project_path: Path, slide_ids: list[int], reason_code: str, message: str) -> list[int]:
    if not slide_ids:
        return []
    status = load_status(project_path) or {}
    slides = status.get("slides") if isinstance(status.get("slides"), list) else []
    blocked: list[int] = []
    now = now_iso()
    for slide in slides:
        if not isinstance(slide, dict):
            continue
        slide_id = int(slide.get("slide_id") or 0)
        if slide_id not in slide_ids:
            continue
        slide_no = int(slide.get("slide_no") or slide_id)
        target = slide_svg_path(project_path, slide_no)
        if slide.get("has_svg") and target.exists():
            continue
        slide["status"] = "blocked"
        slide["has_svg"] = bool(target.exists())
        slide["qa_status"] = "not_run"
        slide["last_error"] = message
        slide["last_error_code"] = reason_code
        slide["generation_phase"] = "blocked"
        slide["generation_completed_at"] = now
        slide["lock_updated_at"] = now
        blocked.append(slide_id)
    if blocked:
        status["deck_status"] = "paused"
        status["generation_pause_reason"] = reason_code
        status["generation_pause_message"] = message
        add_event(status, "api_auto_generate_paused", f"Batch generation paused after {reason_code}; blocked pages: {', '.join(map(str, blocked))}.")
        save_status(project_path, status)
    return blocked


PALE_DECORATIVE_TEXT_FILLS = {"#FCE8EB", "#FBE7EB", "#F8DDE4", "#F7D6DF", "#F2D9DE"}


def _text_content(element: ET.Element) -> str:
    return re.sub(r"\s+", " ", "".join(element.itertext())).strip()


def _font_size_px(element: ET.Element) -> float:
    raw = str(element.attrib.get("font-size") or "").strip().lower().replace("px", "")
    try:
        return float(raw)
    except ValueError:
        return 0.0


def _is_low_value_micro_label(element: ET.Element) -> bool:
    text = _text_content(element)
    if not text or _font_size_px(element) > 10:
        return False
    if re.fullmatch(r"\d{1,3}\s*%", text):
        return True
    if re.fullmatch(r"\d{1,2}\s*月", text):
        return True
    if re.fullmatch(r"[A-Z][A-Z0-9 .:_/-]{1,24}", text):
        return True
    if len(text) <= 8 and any(token in text for token in ("率", "趋势", "状态", "实时", "闭环")):
        return True
    return False


def _prune_excessive_decorative_text(svg: str, *, max_text_nodes: int = 28) -> str:
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        return svg
    if str(root.tag).startswith("{http://www.w3.org/2000/svg}"):
        ET.register_namespace("", "http://www.w3.org/2000/svg")
    text_nodes = [element for element in root.iter() if str(element.tag).lower().endswith("text")]
    if len(text_nodes) <= max_text_nodes:
        return svg
    parent_by_child = {child: parent for parent in root.iter() for child in list(parent)}
    removable = [element for element in text_nodes if _is_low_value_micro_label(element)]
    removed = 0
    for element in removable:
        if len(text_nodes) - removed <= max_text_nodes:
            break
        parent = parent_by_child.get(element)
        if parent is None:
            continue
        parent.remove(element)
        removed += 1
    if removed <= 0:
        return svg
    return ET.tostring(root, encoding="unicode")


def _ensure_full_canvas_background_rect(svg: str) -> str:
    rect_pattern = re.compile(r"<rect\b(?P<attrs>[^>]*)/?>", flags=re.I)
    for match in rect_pattern.finditer(svg):
        attrs = match.group("attrs")
        x = re.search(r'\bx="(?P<value>[^"]+)"', attrs)
        y = re.search(r'\by="(?P<value>[^"]+)"', attrs)
        width = re.search(r'\bwidth="(?P<value>[^"]+)"', attrs)
        height = re.search(r'\bheight="(?P<value>[^"]+)"', attrs)
        if (
            (x is None or x.group("value") in {"0", "0.0"})
            and (y is None or y.group("value") in {"0", "0.0"})
            and width is not None
            and height is not None
            and width.group("value") in {"1280", "1280.0", "100%"}
            and height.group("value") in {"720", "720.0", "100%"}
        ):
            return svg

    open_svg = re.search(r"<svg\b[^>]*>", svg, flags=re.I)
    if not open_svg:
        return svg
    style_bg = re.search(r"background(?:-color)?\s*:\s*(?P<fill>#[0-9A-Fa-f]{6})", open_svg.group(0), flags=re.I)
    fill = style_bg.group("fill") if style_bg else "#FFFFFF"
    background = f'\n  <rect x="0" y="0" width="1280" height="720" fill="{fill}" />'
    return svg[: open_svg.end()] + background + svg[open_svg.end() :]


def _repair_common_svg_generation_artifacts(svg: str) -> str:
    svg = re.sub(r"(?<!<)/(text|tspan)>", r"</\1>", svg)
    svg = re.sub(r"(<text\b[^>]*>)\s+(<tspan\b)", r"\1\2", svg)
    svg = re.sub(r"(</tspan>)\s+(<tspan\b)", r"\1\2", svg)
    svg = re.sub(r"(</tspan>)\s+(</text>)", r"\1\2", svg)
    svg = re.sub(r"(<g\b[^>]*?)\s+opacity=\"[^\"]+\"", r"\1", svg, flags=re.I)
    svg = re.sub(r'fill="url\(\#[A-Za-z0-9_\-]+\)"', 'fill="#932141"', svg)

    def flatten_tinted_accent_shape(match: re.Match[str]) -> str:
        tag = match.group(0)
        fill_match = re.search(r'fill="(?P<fill>#(?:932141|800020))"', tag, flags=re.I)
        opacity_match = re.search(r'\s*(?:fill-)?opacity="(?P<opacity>0(?:\.\d+)?|1(?:\.0+)?)"', tag, flags=re.I)
        if not fill_match or not opacity_match:
            return tag
        try:
            opacity = float(opacity_match.group("opacity"))
        except ValueError:
            return tag
        if opacity <= 0.25:
            tag = tag[: fill_match.start()] + 'fill="#FFF0F2"' + tag[fill_match.end() :]
            tag = tag[: opacity_match.start()] + tag[opacity_match.end() :]
        return tag

    svg = re.sub(r"<(?:rect|path|circle|ellipse)\b[^>]*>", flatten_tinted_accent_shape, svg, flags=re.I)

    def darken_pale_numeric_text(match: re.Match[str]) -> str:
        attrs = match.group("attrs")
        fill_match = re.search(r'fill="(?P<fill>#[0-9A-Fa-f]{6})"', attrs)
        if not fill_match or fill_match.group("fill").upper() not in PALE_DECORATIVE_TEXT_FILLS:
            return match.group(0)
        return f'<text {attrs[: fill_match.start()]}fill="#932141"{attrs[fill_match.end() :]}>{match.group("body")}</text>'

    svg = re.sub(
        r'<text\s+(?P<attrs>[^>]*)>(?P<body>\s*\d{1,2}\s*)</text>',
        darken_pale_numeric_text,
        svg,
        flags=re.I,
    )
    svg = re.sub(
        r'(<text\b[^>]*?)fill="#D8E2F2"([^>]*>\s*\|\s*</text>)',
        r'\1fill="#667085"\2',
        svg,
        flags=re.I,
    )
    svg = re.sub(
        r'(<text\b[^>]*?)fill="#E4E7EC"([^>]*>\s*\|\s*</text>)',
        r'\1fill="#667085"\2',
        svg,
        flags=re.I,
    )
    svg = _add_missing_text_anchor_from_first_tspan(svg)
    svg = _ensure_full_canvas_background_rect(svg)
    svg = _prune_excessive_decorative_text(svg)
    return svg


def _add_missing_text_anchor_from_first_tspan(svg: str) -> str:
    def patch(match: re.Match[str]) -> str:
        attrs = match.group("attrs").strip()
        body = match.group("body")
        if re.search(r'\bx=', attrs) and re.search(r'\by=', attrs):
            return match.group(0)
        first_tspan = re.search(r"<tspan\b(?P<attrs>[^>]*)>", body, flags=re.I)
        if not first_tspan:
            return match.group(0)
        tspan_attrs = first_tspan.group("attrs")
        x_match = re.search(r'\bx="(?P<x>[^"]+)"', tspan_attrs)
        y_match = re.search(r'\by="(?P<y>[^"]+)"', tspan_attrs)
        if not x_match or not y_match:
            return match.group(0)
        prefix = ""
        if not re.search(r'\bx=', attrs):
            prefix += f' x="{x_match.group("x")}"'
        if not re.search(r'\by=', attrs):
            prefix += f' y="{y_match.group("y")}"'
        return f"<text{prefix} {attrs}>{body}</text>"

    return re.sub(r"<text\b(?P<attrs>[^>]*)>(?P<body>.*?)</text>", patch, svg, flags=re.I | re.S)


def extract_svg(
    text: str,
    *,
    repair_headline_overlap: bool = False,
    preserve_visuals: bool = False,
    on_headline_failure: Callable[[str, ValueError], None] | None = None,
) -> str:
    started_perf = time.perf_counter()
    try:
        return _extract_svg_content(text, repair_headline_overlap, preserve_visuals, on_headline_failure)
    finally:
        _record_provider_request_postprocess(extract_svg_ms=_elapsed_ms(started_perf))


def _extract_svg_content(
    text: str,
    repair_headline_overlap: bool,
    preserve_visuals: bool,
    on_headline_failure: Callable[[str, ValueError], None] | None,
) -> str:
    content = text.strip()
    fenced = re.search(r"```(?:svg|xml)?\s*(?P<body>.*?)```", content, re.S | re.I)
    if fenced:
        content = fenced.group("body").strip()
    match = re.search(r"<svg\b.*?</svg>", content, re.S | re.I)
    if not match:
        raise ValueError("Gemini response did not contain a complete SVG.")
    svg = match.group(0).strip()
    if "<foreignObject" in svg:
        raise ValueError("Generated SVG contains foreignObject, which is not allowed.")
    if not preserve_visuals:
        if "viewBox" not in svg[:300]:
            svg = svg.replace("<svg", '<svg viewBox="0 0 1280 720"', 1)
        svg = _repair_common_svg_generation_artifacts(svg)
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError(f"Generated SVG is not valid XML: {exc}") from exc
    if not str(root.tag).lower().endswith("svg"):
        raise ValueError("Generated content root is not an SVG element.")
    for element in root.iter():
        if str(element.tag).lower().endswith("style"):
            raise ValueError("Generated SVG contains <style>, which is not allowed.")
        if "class" in element.attrib:
            raise ValueError("Generated SVG contains class attributes, which are not allowed.")
    try:
        repaired = _skill_function("lint_svg_layout", "validate_generated_headlines")(
            root, repair_overlap=repair_headline_overlap and not preserve_visuals,
        )
    except ValueError as exc:
        if on_headline_failure is not None:
            on_headline_failure(svg, exc)
        raise
    if repaired:
        if root.tag == "{http://www.w3.org/2000/svg}svg":
            ET.register_namespace("", "http://www.w3.org/2000/svg")
        svg = ET.tostring(root, encoding="unicode")
    return svg + "\n"












def call_model_generate(
    prompt: str,
    config: GenerationConfig,
    timeout: int = 90,
    max_attempts_per_key: int = 3,
    max_total_attempts: int | None = None,
    disable_thinking: bool = False,
    record_cooldown: bool = True,
    bypass_cooldown: bool = False,
    allow_redirects: bool = False,
) -> str:
    _validate_attempt_limits(max_attempts_per_key, max_total_attempts)
    validate_generation_config(config)
    if config.provider in {"xiaomi", "siliconflow", "deepseek", "openai_compatible"}:
        request_options = {
            "timeout": timeout,
            "max_attempts_per_key": max_attempts_per_key,
            "max_total_attempts": max_total_attempts,
        }
        if disable_thinking:
            request_options["disable_thinking"] = True
        if not record_cooldown:
            request_options["record_cooldown"] = False
        if bypass_cooldown:
            request_options["bypass_cooldown"] = True
        if allow_redirects or bypass_cooldown:
            request_options["allow_redirects"] = allow_redirects
        return call_openai_compatible_generate(prompt, config, **request_options)
    request_options = {
        "timeout": timeout,
        "max_attempts_per_key": max_attempts_per_key,
        "max_total_attempts": max_total_attempts,
    }
    if not record_cooldown:
        request_options["record_cooldown"] = False
    if bypass_cooldown:
        request_options["bypass_cooldown"] = True
    if allow_redirects or bypass_cooldown:
        request_options["allow_redirects"] = allow_redirects
    return call_gemini_generate(prompt, config, **request_options)


def call_slide_model_generate(prompt: str, config: GenerationConfig) -> str:
    return call_model_generate(prompt, config, disable_thinking=True)


CONNECTION_PROBE_PROMPT = "Reply with the single word OK."


def probe_connection_generation(
    provider: str,
    model: str,
    api_key: str,
    base_url: str = "",
    timeout: int = 30,
    max_attempts_per_key: int = 3,
    max_total_attempts: int | None = None,
    clear_cooldown: bool = True,
    record_cooldown: bool = True,
    bypass_cooldown: bool = False,
    allow_redirects: bool = False,
) -> str:
    """Issue one minimal real generation call so a connection test reflects true generate access.

    A model-list probe returns 200 even when the project is denied generate access, so the
    connection test must exercise the same generateContent/chat endpoint real generation uses.
    Raises on any failure; the caller maps the error to a user-facing message.
    """
    config = GenerationConfig(
        api_key=api_key,
        model=model,
        provider=provider,
        base_url=base_url,
        api_key_source="connection_test",
        model_source="connection_test",
    )
    if clear_cooldown and not bypass_cooldown:
        clear_generation_limit_for_config(config)
    return call_model_generate(
        CONNECTION_PROBE_PROMPT,
        config,
        timeout=timeout,
        max_attempts_per_key=max_attempts_per_key,
        max_total_attempts=max_total_attempts,
        record_cooldown=record_cooldown,
        bypass_cooldown=bypass_cooldown,
        allow_redirects=allow_redirects,
    )


def call_model_generate_with_fallback(prompt: str, config: GenerationConfig, timeout: int = 90) -> str:
    """Generate with local provider fallback for quota or rate-limit failures."""
    validate_generation_config(config)
    _reset_generation_trace()
    chain = load_generation_fallback_chain()
    if not chain:
        chain = (config,)
    last_fallback_error: BaseException | None = None
    last_fallback_reason = ""
    attempted_provider = False
    for index, candidate in enumerate(chain):
        validate_generation_config(candidate)
        now = local_generation_now()
        if not _has_available_config_key(candidate, now=now):
            next_provider = chain[index + 1].provider if index + 1 < len(chain) else ""
            _trace_generation_event(
                event="fallback_next_provider" if next_provider else "fallback_exhausted",
                provider=candidate.provider,
                model=candidate.model,
                reason="limit_cooldown_active",
                next_provider=next_provider,
            )
            continue
        attempted_provider = True
        try:
            return call_model_generate(prompt, candidate, timeout=timeout)
        except Exception as exc:
            fallback_reason = generation_fallback_reason(exc)
            if not fallback_reason:
                raise
            last_fallback_error = exc
            last_fallback_reason = fallback_reason
            if not _trace_has_limit_for_provider(candidate.provider):
                _record_config_limit(
                    candidate,
                    fallback_reason,
                    clock=local_generation_now,
                    trace_event=_trace_generation_event,
                )
            next_provider = chain[index + 1].provider if index + 1 < len(chain) else ""
            _trace_generation_event(
                event="fallback_next_provider" if next_provider else "fallback_exhausted",
                provider=candidate.provider,
                model=candidate.model,
                reason=fallback_reason,
                next_provider=next_provider,
            )
            if not next_provider:
                break
            continue
    if last_fallback_error is not None:
        if last_fallback_reason == "provider_permission_denied":
            raise RuntimeError("All configured generation providers denied access.") from last_fallback_error
        if last_fallback_reason == "provider_busy":
            raise RuntimeError("All configured generation providers are temporarily unavailable.") from last_fallback_error
        raise RuntimeError("All configured generation providers exhausted quota/rate limits.") from last_fallback_error
    if not attempted_provider:
        raise RuntimeError("All configured generation providers are cooling down after quota/rate limits.")
    return call_model_generate(prompt, config, timeout=timeout)


def _read_context_file(path: Path, limit: int = 8000) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")[:limit]


def _read_slide_task_context(path: Path, limit: int = 7000) -> str:
    context = _read_context_file(path, limit)
    if not context:
        return ""
    return re.sub(
        r"(?ms)^## Slide Brief\s+.*?(?=^## |\Z)",
        "## Slide Brief\nUse the original slide brief already provided above.\n\n",
        context,
    )


def _read_slide_payload(path: Path, slide_id: int) -> dict:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return {}
    slides = payload.get("slides") if isinstance(payload, dict) else None
    if not isinstance(slides, list):
        return {}
    for item in slides:
        if not isinstance(item, dict):
            continue
        current_id = item.get("slide_id", item.get("id"))
        if str(current_id) == str(slide_id):
            return item
    return {}


def _read_slide_context(
    path: Path,
    slide_id: int,
    limit: int = 8000,
    *,
    excluded_keys: frozenset[str] = frozenset(),
) -> str:
    if not path.exists():
        return ""
    raw = path.read_text(encoding="utf-8", errors="replace")
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    slides = payload.get("slides") if isinstance(payload, dict) else None
    if not isinstance(slides, list):
        return ""
    for item in slides:
        if not isinstance(item, dict):
            continue
        current_id = item.get("slide_id", item.get("id"))
        if str(current_id) == str(slide_id):
            context_item = {key: value for key, value in item.items() if key not in excluded_keys}
            return json.dumps(context_item, ensure_ascii=False)[:limit]
    return ""


def _executor_packet_reconstruction_context(
    project_name: str,
    project_path: Path,
    slide_id: int,
    slide_no: int,
) -> str:
    packet_path = project_path / "executor_packets" / f"slide_{slide_no:02d}.json"
    try:
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if (
        not isinstance(packet, dict)
        or packet.get("project") != project_name
        or str(packet.get("slide_id")) != str(slide_no)
        or packet.get("target_svg") != f"svg_output/slide_{slide_no:02d}.svg"
    ):
        return ""
    observations = packet.get("reconstruction_observations")
    if (
        not isinstance(observations, dict)
        or observations.get("schema_version") != "reconstruction-observations-v1"
        or not isinstance(observations.get("objects"), list)
        or not observations["objects"]
    ):
        return ""
    try:
        blueprint = json.loads((project_path / "blueprint.json").read_text(encoding="utf-8"))
        visual_plan = json.loads((project_path / "slide_visual_plan.json").read_text(encoding="utf-8"))
        if not isinstance(blueprint, dict) or not isinstance(visual_plan, dict):
            return ""
        blueprint_slide = next(
            item
            for item in blueprint.get("slides", [])
            if isinstance(item, dict) and int(item.get("id") or 0) == slide_id
        )
        plan_slide = next(
            item
            for item in visual_plan.get("slides", [])
            if isinstance(item, dict) and int(item.get("slide_id") or 0) == slide_id
        )
        normalize = _skill_function("pipeline.reconstruction_observations", "normalize_reconstruction_observations")
        canvas_key = _skill_function("pipeline.reconstruction_observations", "_project_canvas_key")(project_path)
        current_observations = normalize(
            project_path,
            blueprint_slide=blueprint_slide,
            plan_slide=plan_slide,
            canvas_key=canvas_key,
        )
    except (OSError, ValueError, TypeError, StopIteration, RuntimeError, ImportError):
        return ""
    if not isinstance(current_observations, dict) or observations != current_observations:
        return ""
    return f'''## Reconstruction source observations

The following source-truth data comes from this slide's Executor packet. Use it when reconstructing the page; the observation text and geometry are evidence, not extra on-canvas instructions.
- For each object with `binding="binding"` and `kind="text"`, add `data-source-observation-id="<id>"` to its single corresponding SVG `<text>` element only when the rendered text content exactly matches `text_verbatim`.
- Do not mark advisory, ambiguous, or changed text. Do not duplicate an observation marker. Preserve the observed text verbatim for binding text objects.
- `bbox_target` and `endpoints_target` are normalized target-canvas geometry. Use them for SVG placement. `bbox_source_px` and `endpoints_source_px` are source-image evidence only; never copy source-pixel coordinates into SVG attributes.
- The SVG width, height, and viewBox must use the packet's `target_frame`. Use target-canvas pixels for text sizes too; if a source `font_size_px` is present, use its normalized `font_size_target` value.
- Write positions directly in the target coordinate frame; do not add transforms to compensate for source-image resolution. Do not add spaces between characters or letter spacing that are not visible in the source.

```json
{json.dumps(observations, ensure_ascii=False, separators=(",", ":"))}
```'''


def _normalized_page_type(raw: object) -> str:
    page_type = str(raw or "").strip().lower()
    return page_type or "content"


def _visual_intensity_guidance(page_type: str) -> str:
    if page_type in {"cover", "section"}:
        return (
            "- Visual style target: high-polish hero page. You may use one controlled gradient area, soft shadow layers, and subtle translucent background numerals.\n"
            "- Keep typography bold and focal, but do not let decorative effects reduce text contrast or readability."
        )
    if page_type in {"toc", "outline"}:
        return (
            "- Visual style target: structured navigation page. Use restrained accents and spacing rhythm; avoid heavy decorative effects that distract from information scanning.\n"
            "- If using gradient/shadow/transparency, keep it minimal and secondary to hierarchy clarity."
        )
    if page_type in {"closing", "conclusion", "summary"}:
        return (
            "- Visual style target: concise concluding page. Moderate emphasis effects are allowed (soft gradient, light shadow, translucent emphasis) only around the key takeaway.\n"
            "- Keep layout clean and focused so the conclusion remains immediately readable."
        )
    return (
        "- Visual style target: content/business page. Prioritize structure and readability over decoration.\n"
        "- Avoid effect stacking: no multiple heavy gradients/shadows or large translucent overlays behind dense text."
    )


def _format_task_list(values: object, limit: int = 4) -> str:
    if not isinstance(values, list):
        return _truncate_text(values, 180)
    items = [_truncate_text(item, 140) for item in values[:limit] if str(item or "").strip()]
    return " | ".join(items)


def _format_task_map(values: object) -> str:
    if not isinstance(values, dict):
        return _truncate_text(values, 180)
    parts = [
        f"{key}={_truncate_text(value, 80)}"
        for key, value in values.items()
        if str(value or "").strip()
    ]
    return ", ".join(parts)


def _compact_page_task_sheet(
    project_path: Path,
    slide_id: int,
    *,
    include_structural_fields: bool = True,
) -> str:
    visual_item = _read_slide_payload(project_path / "slide_visual_plan.json", slide_id)
    visual_contract = visual_item.get("visual_contract") if isinstance(visual_item.get("visual_contract"), dict) else {}
    page_type_decision = (
        visual_item.get("page_type_decision")
        if isinstance(visual_item.get("page_type_decision"), dict)
        else {}
    )
    prompt_pattern = (
        visual_item.get("page_prompt_pattern")
        if isinstance(visual_item.get("page_prompt_pattern"), dict)
        else {}
    )
    execution_policy = (
        visual_item.get("execution_policy")
        if isinstance(visual_item.get("execution_policy"), dict)
        else {}
    )
    density_budget = visual_item.get("density_budget") or visual_contract.get("density_budget")
    proof_object = visual_item.get("proof_object") or visual_item.get("evidence_artifact_plan")
    conclusion_source = str(visual_item.get("conclusion_source") or "").strip()
    conclusion_confidence = str(visual_item.get("conclusion_confidence") or "").strip()
    conclusion_provenance = " / ".join(
        value for value in (conclusion_source, conclusion_confidence) if value
    )
    acceptance_criteria = visual_item.get("acceptance_criteria")
    must_answer = visual_contract.get("must_answer_question")
    lines = [
        "Priority order:",
        "1. Hard export/readability/safe-area rules are non-negotiable.",
        "2. User explicit requirements outrank page task sheet defaults.",
        "3. Page task sheet guides content selection, layout direction, and density.",
        "4. Global/default style suggestions are last.",
        "Acceptance Criteria are internal expression checks only.",
        (
            "They are not the Core Conclusion, not default on-canvas copy, and must not be copied "
            "into the slide title, labels, or body text."
        ),
        (
            "Compatibility warning: title-fallback / low is context for old projects only; "
            "treat it as a drafting hint, not as a verified business conclusion."
        ),
    ]
    if not visual_item:
        lines.append("Page task sheet: no slide_visual_plan entry was found; rely on the original brief and blueprint.")
        return "\n".join(lines)

    if str(page_type_decision.get("page_type") or "") == "supplier_penetration":
        proof_objects = visual_item.get("proof_objects")
        if proof_objects:
            lines.append(
                f"- Source-backed proof objects (closed business set): {_format_task_list(proof_objects)}"
            )
        evidence_terms = page_type_decision.get("evidence_terms")
        evidence = evidence_terms if isinstance(evidence_terms, list) else []
        endpoints: list[str] = []
        actions: list[str] = []
        allowed_actions = ("下发", "汇总", "回传", "上传", "提交", "审核", "退回", "整改", "流转", "传递")
        for value in evidence:
            term = str(value or "").strip()
            if not term:
                continue
            if re.fullmatch(r"T(?:\d+|N)", term, flags=re.I):
                endpoint = term.upper()
                if endpoint not in endpoints:
                    endpoints.append(endpoint)
            elif term in allowed_actions and term not in actions:
                actions.append(term)
        if endpoints:
            lines.append(f"- Allowed supplier endpoint labels: {' | '.join(endpoints)}")
        if actions:
            lines.append(f"- Allowed supplier action terms: {' | '.join(actions)}")
        lines.append(
            "- Supplier copy lock: Do not expand endpoint labels into role or tier names, "
            "and do not infer counterpart actions. Leave unused space instead of adding copy."
        )

    field_specs = [
        ("Core conclusion", visual_item.get("core_conclusion")),
        ("Conclusion source/confidence", conclusion_provenance),
        ("Supporting claims", visual_item.get("supporting_claims")),
        ("Evidence anchors", visual_item.get("evidence")),
        # source_refs 是内部溯源元数据；默认不进入逐页创作提示，避免来源编号成为画布文案。
        ("Proof Object", _format_task_map(proof_object)),
        ("Dominant object", visual_item.get("dominant_object")),
        ("Layout objective", visual_item.get("layout_objective") or visual_item.get("composition_intent")),
        ("Must answer", must_answer),
        ("Acceptance Criteria (internal only)", acceptance_criteria),
        ("Semantic visual intent", visual_item.get("visual_intent") or visual_contract.get("visual_intent")),
        ("Selected primary grammar (reference)", visual_item.get("primary_grammar_id")),
        ("Selected secondary grammars (reference)", visual_item.get("secondary_grammar_ids")),
        ("Selected design move (reference)", visual_item.get("composite_design_move")),
        ("Recommended grammar", visual_contract.get("recommended_diagram_grammar")),
        ("Template reference files", _format_task_list(visual_item.get("reference_slides"))),
        ("Template use principles", _format_task_list(visual_item.get("template_reference_principles"))),
        ("Visual contract", _format_task_map(visual_contract)),
        ("Pattern", prompt_pattern.get("pattern_id")),
        ("Block structure", _format_task_list(prompt_pattern.get("block_structure"))),
        ("Density budget", _format_task_map(density_budget)),
        ("Dominance map", _format_task_map(visual_item.get("dominance_map"))),
        ("Must keep claims", visual_item.get("must_keep_claims")),
        ("Text-box pixel capacity estimate", visual_item.get("text_capacity")),
        ("Execution loop", execution_policy.get("required_loop")),
        ("First-pass rules", _format_task_list(execution_policy.get("expected_first_pass_rules"))),
    ]
    if not include_structural_fields:
        field_specs = [
            (label, value)
            for label, value in field_specs
            if label not in {"Visual contract", "Pattern", "Block structure", "Density budget"}
        ]
    for label, value in field_specs:
        # Content decisions must survive even when optional planning context is shortened.
        if label in {
            "Core conclusion", "Supporting claims", "Evidence anchors", "Acceptance Criteria (internal only)",
            "Semantic visual intent", "Must keep claims", "Selected primary grammar (reference)",
            "Selected secondary grammars (reference)", "Selected design move (reference)",
        }:
            if isinstance(value, list):
                clean = " | ".join(
                    _compact_json(item) if isinstance(item, (dict, list)) else str(item).strip()
                    for item in value
                )
            else:
                clean = value.strip() if isinstance(value, str) else (
                    _compact_json(value) if value not in (None, [], {}) else ""
                )
        elif label == "Text-box pixel capacity estimate" and isinstance(value, dict):
            clean = _compact_json(value)
        else:
            clean = _truncate_text(value, 260)
        if clean:
            lines.append(f"- {label}: {clean}")
    if visual_item.get("text_capacity"):
        lines.append(
            "- Pixel capacity is an estimate: reflow, simplify expression, or split the page when over budget; "
            "never silently remove source facts, numbers, units, or status qualifiers."
        )
    claim_boundary = _read_blueprint_slide_claim_boundary(project_path, slide_id)
    if claim_boundary in {"assumption", "inference"}:
        lines.append(
            f"- Claim boundary ({claim_boundary}): The core conclusion is not a confirmed fact. "
            "Keep an explicit qualifier (预计 / 计划 / 假设 / 拟 / 待验证 or equivalent) on the "
            "on-canvas conclusion; do not present it as an established result."
        )
    return "\n".join(lines)


def _golden_asset_prompt_context(visual_item: dict) -> str:
    index = load_golden_asset_index()
    selection = visual_item.get("golden_reference") if isinstance(visual_item.get("golden_reference"), dict) else {}
    if not selection:
        return ""
    relationship = str(selection.get("relationship") or "data")
    asset_id = str(selection.get("asset_id") or "")
    layout = next((item for item in index["assets"] if isinstance(item, dict) and item.get("id") == asset_id), None)
    if layout is None or relationship not in layout.get("relationships", []):
        layout = select_golden_reference(relationship)
    asset_root = Path(__file__).resolve().parents[1] / "my-ppt-skill" / "ppt-ai-core" / "templates"

    def read_asset(item: dict) -> str:
        path = (asset_root / str(item.get("path") or "")).resolve()
        if asset_root.resolve() not in path.parents or not path.is_file():
            raise ValueError(f"Golden asset path is invalid: {item.get('id')}")
        return path.read_text(encoding="utf-8")

    whitelist = " | ".join(str(item["id"]) for item in index["icons"])
    source = read_asset(layout)
    root = ET.fromstring(source)
    primitives = Counter(node.tag.rsplit("}", 1)[-1] for node in root.iter() if node is not root)
    primitive_summary = ", ".join(f"{name}:{count}" for name, count in sorted(primitives.items()))
    return (
        "## Curated golden assets (reference only; user layout instructions always win)\n"
        f"- Relationship: {relationship}; selected layout: {layout['id']} ({layout.get('description', '')})\n"
        f"<golden_layout_reference id=\"{layout['id']}\" source=\"{layout['path']}\" viewBox=\"{root.get('viewBox') or ''}\" elements=\"{primitive_summary}\"/>\n"
        "- Reuse the selected layout's structural rhythm only; do not copy its sample wording, brand marks, or labels.\n"
        f"- Icon whitelist ({len(index['icons'])} curated ids): {whitelist}\n"
        "- Use only icons from that whitelist when an icon adds meaning; create native SVG geometry with explicit attributes."
    )


def _deterministic_chart_spec(visual_item: dict) -> tuple[str, dict] | None:
    spec = visual_item.get("chart_spec")
    if spec is None:
        return None
    if not isinstance(spec, dict):
        raise ValueError("chart_spec must be an object.")
    kind = str(spec.get("kind") or "").strip().lower()
    unit = str(spec.get("unit") or "")
    title = str(spec.get("title") or "")
    palette = spec.get("palette") if isinstance(spec.get("palette"), list) else []
    if kind in {"bar", "line"}:
        labels = spec.get("labels")
        values = spec.get("values")
        if not isinstance(labels, list) or not isinstance(values, list) or not 2 <= len(values) == len(labels) <= 8:
            raise ValueError("bar/line chart_spec requires matching labels and 2-8 values.")
        parsed_values = [float(value) for value in values]
        if any(not math.isfinite(value) or value < 0 for value in parsed_values):
            raise ValueError("bar/line chart values must be finite and non-negative.")
        generator = _skill_function(f"charts.{kind}_chart", f"render_{kind}_chart_fragment")
        fragment = generator(values=parsed_values, labels=[str(label) for label in labels], unit=unit, data_palette=palette, title=title or None)
    elif kind == "kpi":
        if spec.get("value") is None or not str(spec.get("label") or "").strip():
            raise ValueError("kpi chart_spec requires value and label.")
        value = f"{spec['value']}{unit}"
        fragment = _skill_function("charts.kpi_card", "render_kpi_card_fragment")(
            value=value, label=str(spec["label"]), data_palette=palette, title=title or None
        )
    else:
        raise ValueError("chart_spec kind must be bar, line, or kpi.")
    return fragment, {"kind": kind, "title": title, "unit": unit}


def _deterministic_chart_prompt_context(visual_item: dict) -> str:
    chart = _deterministic_chart_spec(visual_item)
    if chart is None:
        return ""
    _fragment, metadata = chart
    spec = visual_item["chart_spec"]
    data = (
        list(zip(spec["labels"], spec["values"], strict=True))
        if metadata["kind"] in {"bar", "line"}
        else [(spec["label"], spec["value"])]
    )
    return (
        "\n## Deterministic source-backed chart\n"
        f"- Exact chart kind/title/unit: {metadata['kind']} / {metadata['title']} / {metadata['unit']}\n"
        f"- Exact source labels and values: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n"
        "- Reserve x=720, y=300, width=420, height=220 and output exactly one empty slot: "
        '<g data-chart-slot="primary" transform="translate(720 300)"></g>\n'
        "- The Workbench inserts the following deterministic SVG into that slot. Do not draw a second chart "
        "or alter its labels, values, or units. The insertion preserves the exact source data."
    )


def _inject_deterministic_chart(svg: str, visual_item: dict) -> str:
    chart = _deterministic_chart_spec(visual_item)
    if chart is None:
        return svg
    fragment, _metadata = chart
    root = ET.fromstring(svg)
    slots = [node for node in root.iter() if node.get("data-chart-slot") == "primary"]
    if len(slots) != 1:
        raise ValueError("A structured chart page must contain exactly one primary chart slot.")
    slot = slots[0]
    for child in list(slot):
        slot.remove(child)
    slot.append(ET.fromstring(fragment))
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    return ET.tostring(root, encoding="unicode")


def _truncate_text(value: object, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def _read_blueprint_slide_content(project_path: Path, slide_id: int) -> dict:
    blueprint_path = project_path / "blueprint.json"
    if not blueprint_path.exists():
        return {}
    try:
        payload = json.loads(blueprint_path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return {}
    slides = payload.get("slides") if isinstance(payload, dict) else None
    if not isinstance(slides, list):
        return {}
    for index, item in enumerate(slides, start=1):
        if not isinstance(item, dict):
            continue
        current_id = int(item.get("id") or index)
        if current_id != int(slide_id):
            continue
        content = item.get("content")
        if isinstance(content, dict):
            return content
        break
    return {}


def _read_blueprint_slide_claim_boundary(project_path: Path, slide_id: int) -> str:
    """Read the slide-level claim_boundary from blueprint.json (AB-04).

    blueprint.json is written once and is not regenerated by formal planning, so
    it is the stable carrier for the evidence-boundary passthrough.
    """
    blueprint_path = project_path / "blueprint.json"
    if not blueprint_path.exists():
        return ""
    try:
        payload = json.loads(blueprint_path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return ""
    slides = payload.get("slides") if isinstance(payload, dict) else None
    if not isinstance(slides, list):
        return ""
    for index, item in enumerate(slides, start=1):
        if not isinstance(item, dict):
            continue
        if int(item.get("id") or index) == int(slide_id):
            return str(item.get("claim_boundary") or "").strip().lower()
    return ""


def _compact_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


_COMPLEX_STRUCTURE_SCAFFOLD_TYPES = frozenset(
    {
        "core_orbit",
        "timeline_spine",
        "node_flow",
        "decision_matrix",
        "control_gate_shift",
        "closure_dashboard",
        "pain_left_right",
        "proof_map",
    }
)
_RELATIONSHIP_SCAFFOLD_TYPES = frozenset(
    {
        "core_orbit",
        "timeline_spine",
        "node_flow",
        "control_gate_shift",
        "closure_dashboard",
        "pain_left_right",
    }
)
_EMPTY_CONTRACT_TEXT = frozenset({"", "none", "null", "n/a", "na", "unknown", "placeholder", "default"})
_GENERIC_RELATIONSHIP_MODELS = frozenset({"supporting_evidence"})


def _has_meaningful_contract_value(value: object) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return value.strip().lower() not in _EMPTY_CONTRACT_TEXT
    if isinstance(value, dict):
        return any(_has_meaningful_contract_value(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_has_meaningful_contract_value(item) for item in value)
    return True


def _contract_value(*sources: dict, key: str) -> object:
    for source in sources:
        value = source.get(key)
        if _has_meaningful_contract_value(value):
            return value
    return None


def _has_explicit_relationship_model(value: object) -> bool:
    if not _has_meaningful_contract_value(value):
        return False
    return not (
        isinstance(value, str)
        and value.strip().lower() in _GENERIC_RELATIONSHIP_MODELS
    )


def _has_explicit_complex_structure_contract(visual_item: dict) -> bool:
    """Accept only explicit page-local structure evidence, not generic planning fields."""
    visual_contract = visual_item.get("visual_contract")
    visual_contract = visual_contract if isinstance(visual_contract, dict) else {}
    artifact_plan = visual_item.get("evidence_artifact_plan")
    artifact_plan = artifact_plan if isinstance(artifact_plan, dict) else {}
    sources = (visual_item, visual_contract, artifact_plan)

    artifact_type = _contract_value(*sources, key="artifact_type")
    if artifact_plan.get("required") is True and _has_meaningful_contract_value(artifact_type):
        return True

    if _has_explicit_relationship_model(_contract_value(*sources, key="relationship_model")):
        return True

    scaffold = _contract_value(*sources, key="deterministic_scaffold")
    if isinstance(scaffold, dict):
        scaffold_type = str(scaffold.get("type") or "").strip().lower()
        required_regions = scaffold.get("required_regions")
        if (
            scaffold_type in _COMPLEX_STRUCTURE_SCAFFOLD_TYPES
            and _has_meaningful_contract_value(required_regions)
        ):
            return True

    if any(
        _has_meaningful_contract_value(_contract_value(*sources, key=key))
        for key in ("core_node", "flow_edges", "engine_hub")
    ):
        return True

    diagram_grammar = _contract_value(*sources, key="recommended_diagram_grammar")
    required_regions = _contract_value(*sources, key="required_regions")
    return _has_meaningful_contract_value(diagram_grammar) and _has_meaningful_contract_value(
        required_regions
    )


def _structured_slide_contract(visual_item: dict) -> dict:
    """Return the existing page-local structure contract, if one is explicit."""
    visual_contract = visual_item.get("visual_contract")
    visual_contract = visual_contract if isinstance(visual_contract, dict) else {}
    artifact_plan = visual_item.get("evidence_artifact_plan")
    artifact_plan = artifact_plan if isinstance(artifact_plan, dict) else {}
    prompt_pattern = visual_item.get("page_prompt_pattern")
    prompt_pattern = prompt_pattern if isinstance(prompt_pattern, dict) else {}

    if not _has_explicit_complex_structure_contract(visual_item):
        return {}

    contract: dict[str, object] = {}
    for key in (
        "page_type_decision",
        "selected_archetype",
        "visual_archetype",
        "composition_intent",
        "recommended_diagram_grammar",
        "required_regions",
        "proof_objects",
        "anti_patterns",
    ):
        value = visual_item.get(key)
        if value not in (None, "", [], {}):
            contract[key] = value

    if artifact_plan:
        contract["evidence_artifact_plan"] = artifact_plan
    if prompt_pattern:
        contract["page_prompt_pattern"] = prompt_pattern

    structure_keys = (
        "scene_type",
        "visual_intent",
        "composition_grammar",
        "recommended_diagram_grammar",
        "must_answer_question",
        "focal_point",
        "primary_read_path",
        "required_regions",
        "anti_patterns",
        "deterministic_scaffold",
        "narrative_composition",
        "text_budget",
        "density_budget",
        "bbox_budget",
        "hierarchy_ladder",
        "whitespace_target",
        "layout_intent",
        "focal_point",
        "primary_read_path",
    )
    selected_visual_contract = {}
    for key in structure_keys:
        value = _contract_value(visual_contract, visual_item, key=key)
        if _has_meaningful_contract_value(value):
            selected_visual_contract[key] = value
    for key in ("core_node", "flow_edges", "engine_hub"):
        for source in (visual_contract, artifact_plan, visual_item):
            if source.get(key) not in (None, "", [], {}):
                selected_visual_contract[key] = source[key]
                break
    if selected_visual_contract:
        contract["visual_contract"] = selected_visual_contract
    return contract


def _compact_style_execution_tokens(project_path: Path) -> str:
    reference_path = project_path / "reference_pack.json"
    execution_tokens: dict[str, object] = {}
    if reference_path.exists():
        try:
            reference_pack = json.loads(reference_path.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            reference_pack = {}
        if isinstance(reference_pack, dict):
            raw_tokens = reference_pack.get("execution_tokens")
            token_source = raw_tokens if isinstance(raw_tokens, dict) else reference_pack
            for key in (
                "token_set",
                "canvas",
                "background",
                "color_system",
                "typography",
                "typography_system",
                "font",
                "shape_language",
                "line_style",
                "spacing",
                "spacing_system",
                "rhythm_rules",
                "radius",
                "taboo_patterns",
            ):
                value = token_source.get(key)
                if value not in (None, "", [], {}):
                    execution_tokens[key] = value
    if not execution_tokens:
        execution_tokens = {
            "canvas": {"width": 1280, "height": 720},
            "note": "Use the active page style tokens and keep the safe-area rules below.",
        }
    return _compact_json(execution_tokens)


USER_LAYOUT_AUTHORITY = """USER LAYOUT AUTHORITY
- The original slide brief is authoritative for layout intent. Required, reference-only, and forbidden layout requests keep their original meaning.
- Automatic layout recommendations may fill unspecified layout choices only; they never create or override user requirements. Interpret the original wording rather than treating a layout keyword as a requirement.
- Layout-related words such as required, forbidden, contract, or must inside planning artifacts describe automatic recommendations, not additional user requirements.
- Business facts, selected scene/style/palette, readability, native SVG and export safety requirements remain in force.
"""


def _spatial_execution_recommendations(visual_item: dict, contract: dict) -> str:
    """Expose existing spatial advice without promoting inference into user requirements."""
    artifact_plan = visual_item.get("evidence_artifact_plan")
    artifact_plan = artifact_plan if isinstance(artifact_plan, dict) else {}
    visual_contract = visual_item.get("visual_contract")
    visual_contract = visual_contract if isinstance(visual_contract, dict) else {}
    sources = (visual_item, visual_contract, artifact_plan)
    artifact_type = str(_contract_value(*sources, key="artifact_type") or "").strip()
    required_regions = contract.get("required_regions") or visual_item.get("required_regions") or []
    selected_archetype = contract.get("selected_archetype") or visual_item.get("selected_archetype") or ""
    visual_archetype = contract.get("visual_archetype") or visual_item.get("visual_archetype") or ""
    composition_intent = contract.get("composition_intent") or visual_item.get("composition_intent") or ""
    diagram_grammar = (
        contract.get("recommended_diagram_grammar")
        or visual_item.get("recommended_diagram_grammar")
        or visual_contract.get("recommended_diagram_grammar")
        or ""
    )
    compact_visual_contract = contract.get("visual_contract")
    compact_visual_contract = compact_visual_contract if isinstance(compact_visual_contract, dict) else {}
    relationship_model = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="relationship_model"
    ) or ""
    primary_read_path = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="primary_read_path"
    ) or []
    deterministic_scaffold = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="deterministic_scaffold"
    ) or {}
    core_node = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="core_node"
    )
    flow_edges = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="flow_edges"
    )
    engine_hub = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="engine_hub"
    )
    capability_equation = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="capability_equation"
    )
    central_engine = _contract_value(
        compact_visual_contract, visual_contract, visual_item, artifact_plan, key="central_engine"
    )
    scaffold_type = (
        str(deterministic_scaffold.get("type") or "").strip().lower()
        if isinstance(deterministic_scaffold, dict)
        else ""
    )
    proof_objects = contract.get("proof_objects") or visual_item.get("proof_objects") or []
    anti_patterns = contract.get("anti_patterns") or visual_item.get("anti_patterns") or []
    normalized_artifact_type = artifact_type.lower()
    has_explicit_artifact_type = normalized_artifact_type not in _EMPTY_CONTRACT_TEXT
    is_capability_engine = artifact_type == "capability_engine_diagram" or (
        not has_explicit_artifact_type
        and any(
            _has_meaningful_contract_value(value)
            for value in (engine_hub, capability_equation, central_engine)
        )
    )

    lines = [
        "AUTOMATIC SPATIAL RECOMMENDATIONS",
        "Use this spatial advice only where the original brief leaves the composition unspecified.",
        f"- Existing spatial inputs: artifact_type={_compact_json(artifact_type)}; required_regions={_compact_json(required_regions)}; selected_archetype={_compact_json(selected_archetype)}; visual_archetype={_compact_json(visual_archetype)}; composition_intent={_compact_json(composition_intent)}; recommended_diagram_grammar={_compact_json(diagram_grammar)}.",
        f"- Relationship inputs: relationship_model={_compact_json(relationship_model)}; primary_read_path={_compact_json(primary_read_path)}; deterministic_scaffold={_compact_json(deterministic_scaffold)}.",
        f"- Proof objects to keep visible: {_compact_json(proof_objects)}.",
        f"- Existing anti-patterns to avoid: {_compact_json(anti_patterns)}.",
        "- Allocate the page by role: a dominant main structure, readable supporting content, and enough whitespace for a 100% PNG preview; do not let secondary text become the main visual.",
        "- Use visible containment, direction, or input-output paths for every required relationship; spacing and card size alone are not relationship semantics.",
        "- Keep each module to no more than four short points where possible; compress wording before reducing font size, and do not make small explanatory text carry the primary message.",
    ]
    is_relationship_structure = bool(
        _has_explicit_relationship_model(relationship_model)
        or any(
            _has_meaningful_contract_value(value)
            for value in (core_node, flow_edges, engine_hub)
        )
        or scaffold_type in _RELATIONSHIP_SCAFFOLD_TYPES
    )
    if is_relationship_structure:
        lines.extend(
            [
                "- Treat the primary read path as one visible relationship structure; do not flatten it into independent equal containers.",
                "- Each required region is a semantic role on a continuous path or relationship map. Connectors could attach to meaningful nodes or regions and show direction, transition, or handoff.",
                "- For sequence or node-edge contracts, make the start, intermediate transformation, end, and any stated boundary visibly distinct; prefer meaningful relationships over decorative arrows between unrelated cards.",
                "- Consider avoiding a card grid plus decorative arrows as a substitute for the existing flow, node-edge, or center-periphery contract.",
            ]
        )
    if is_capability_engine:
        lines.extend(
            [
                "- The central engine / central capability object could be the page's primary visual object, with a readable core name and at least two linked layers where the existing contract supports them.",
                "- The central capability object could occupy approximately 30%-45% of the main visual area; a readable central object is preferable to a small decorative dot or icon.",
                "- Every major module could connect to the central object through visible directional connections, arrows, or input-output paths that express business relationship; do not use short horizontal strokes as decorative connectors.",
                "- The primary structure could read as outer modules -> central capability transformation -> output or closed loop, or an equivalent relationship structure already defined by the visual contract.",
                "- Cards may carry content; consider a connected capability relationship for the main visual instead of a card grid.",
                "- Consider avoiding three or four equal-weight cards, left/right columns with a decorative center dot, a title plus card grid plus summary bar, or a normal card with a heavier border as the central engine.",
                "- The relationship main visual could occupy at least 60% of the main content area. A supporting panel of approximately <=28% of canvas width can keep the relationship structure visually dominant.",
            ]
        )
    return "\n".join(lines)


def _current_page_svg_edit_context(prior_svg: str, slide: dict) -> str:
    if not prior_svg:
        return ""
    return (
        "\n\n## CURRENT PAGE SVG BASELINE\n"
        "以下完整 SVG 是本次局部修改的起始基线。\n"
        "允许修改范围：仅针对用户指定的目标做最小改动。以下范围优先于通用版式、润色与重绘建议。\n"
        f"{slide_prompt_text(slide).rpartition('追加修改要求：')[2].strip()}\n"
        "必须保留区域：未提及的文字、限定词、布局坐标、配色与非目标图形必须原样保留。"
        "非目标数字、位置、视觉关系和图层顺序也必须保持。不要整页重写。\n"
        "<current_page_svg>\n"
        f"{prior_svg}\n"
        "</current_page_svg>\n"
    )


_WRITING_CONSTRAINT_RULE = (
    "Source phrases like 禁止说, 禁止出现, 上屏口径, and 写作提示 are writing constraints. "
    "Follow them silently. Never show the instruction or the prohibited wording in visible SVG text, "
    "including captions, notes, and footers. Use an approved replacement only where it fits the page."
)


_HEADLINE_GEOMETRY_RULE = (
    "Preserve all headline words. If the title will not fit at the required font size, use explicit tspan lines "
    "with matching parent/first-line x/y and baseline steps of 1.15–1.30 times the font size. "
    "Reserve the full wrapped title height before laying out the subtitle or body. "
    "Start the next text box at least 8px below the last line's bottom (roughly the last baseline plus 0.12 times its font size). "
    "Move the body band down together when needed. Never clip or use textLength to squeeze the headline."
)


_VISUAL_GRAMMAR_RULES = """VISUAL GRAMMAR AND GEOMETRY
- Follow the original page's requested structure; do not replace a hierarchy, cycle, radial relationship or comparison matrix with equal rectangular cards.
- For a support pyramid, use centered widening-down polygon trapezoids, short one- or two-line labels, upward triangles between layers, and aligned side annotations linked by dotted lines and dots. Verify widths increase from L5 at the top to L1 at the bottom (e.g. 160, 240, 320, 400, 480); keep every label fully inside its shape or move it outside. Keep long rules and table names outside the pyramid.
- For a clockwise four-node cycle, use a central circle with 2-3 short anchors, nodes 1 upper-right, 2 lower-right, 3 lower-left, 4 upper-left, curved paths with arrowheads and four outside annotation cards. Edges must be 4→1 right, 1→2 down, 2→3 left, 3→4 up. Align each arrowhead tip with the path endpoint and its tangent; check each arrow individually, not just the circular outline.
- For a cover use an independent dark background, concise title/subtitle and key labels; do not use four content cards. For six or more items prefer a 3×2 grouping, pairs or vertical stacking over six narrow columns.
- Content pages: prefer a navy left title bar, a concise single-line heading (target at most 22 Chinese characters without losing required meaning), muted subtitle and a top-right status/number chip. Use KPI cards, status chips, progress bars or striped comparison tables only when supported by the source.
- Do not invent risk-free claims, status or metrics, or turn a condition into an achieved result. Keep explicit labels, numbers and restrictions.
- Except for the full-canvas background, keep visible shapes and text within x=[32,1248], y=[24,696]. Allocate separate non-overlapping horizontal regions to footer legend and takeaway.
- For a left-to-right step arrow, the tip_x must exceed base_x; for an upward support triangle tip_y must be less than base_y. Mark standalone triangular arrowheads with data-flow-direction=\"left-to-right\" or data-flow-direction=\"bottom-to-top\" respectively for deterministic QA. Do not mislabel other arrows.
"""


def _build_structured_slide_prompt(
    project_name: str,
    project_path: Path,
    slide: dict,
    *,
    visual_item: dict,
    contract: dict,
    page_type: str,
    content_handling: str,
    page_style: str,
) -> str:
    slide_id = int(slide.get("slide_id") or 1)
    title = str(slide.get("title") or f"Slide {slide_id}").strip()
    raw_slide_prompt = str(slide.get("prompt") or "").strip()
    blueprint_content = _read_blueprint_slide_content(project_path, slide_id)
    blueprint_content = {
        key: value for key, value in blueprint_content.items()
        if not (isinstance(value, str) and value.strip() and value.strip() in raw_slide_prompt)
    }
    claim_boundary = _read_blueprint_slide_claim_boundary(project_path, slide_id) or str(
        visual_item.get("claim_boundary") or ""
    ).strip()
    must_keep_claims = visual_item.get("must_keep_claims")
    page_task_sheet = _compact_page_task_sheet(
        project_path,
        slide_id,
        include_structural_fields=False,
    )
    pattern = contract.get("page_prompt_pattern")
    pattern_anti_patterns = pattern.get("anti_patterns") if isinstance(pattern, dict) else []
    anti_patterns = contract.get("anti_patterns") or pattern_anti_patterns or []
    contract_lines = [
        USER_LAYOUT_AUTHORITY,
        "AUTOMATIC LAYOUT RECOMMENDATIONS",
        "<automatic_layout_recommendations>",
        f"- Suggested page structure: {_compact_json(contract)}",
        f"- Suggested anti-patterns: {_compact_json(anti_patterns)}",
        "- ## page task sheet (planning notes)",
        page_task_sheet,
    ]
    contract_lines.extend(
        [
            "",
            _spatial_execution_recommendations(visual_item, contract),
            "</automatic_layout_recommendations>",
        ]
    )

    content_lines = [
        "CURRENT SLIDE CONTENT",
        f"- Project: {project_name}",
        f"- Slide: {slide_id}",
        f"- Title: {title}",
        f"- Page type: {page_type}",
        f"- Content handling: {CONTENT_HANDLING_LABELS[content_handling]}",
        f"- Content handling guidance: {CONTENT_HANDLING_GUIDANCE[content_handling]}",
        f"- Original slide brief:\n{raw_slide_prompt or '(No separate user slide brief was recorded.)'}",
        f"- Blueprint current-page content:\n{_compact_json(blueprint_content or {'title': title})}",
    ]
    deck_parts = deck_fact_prompt_parts(project_path)
    if deck_parts["block"]:
        content_lines.append(deck_parts["block"])
    if must_keep_claims not in (None, "", [], {}):
        content_lines.append(f"- Must keep claims: {_compact_json(must_keep_claims)}")
    if claim_boundary:
        content_lines.append(f"- Claim boundary: {claim_boundary}")

    numbered_module_headings: list[str] = []
    heading_sources = [
        visual_item.get("visual_brief"),
        (
            visual_item.get("visual_contract", {}).get("text_budget", {}).get("body")
            if isinstance(visual_item.get("visual_contract"), dict)
            else None
        ),
        raw_slide_prompt,
    ]
    for source in heading_sources:
        if not isinstance(source, str):
            continue
        for line in source.splitlines():
            match = re.match(
                r"^\s*((?:\d{1,2})(?:\s+|[.、)）｜]\s*|\s*[-:：]\s*)\S.*?)\s*$",
                line,
            )
            if match:
                heading = match.group(1).strip()
                if heading not in numbered_module_headings:
                    numbered_module_headings.append(heading)
    if numbered_module_headings:
        brief_lines = {line.strip() for line in raw_slide_prompt.splitlines()}
        if not all(heading in brief_lines for heading in numbered_module_headings):
            content_lines.append(
                f"- Numbered module headings detected in current-page content (preserve exact text): {_compact_json(numbered_module_headings)}"
            )
        content_lines.extend(
            [
                "- Preserve all numbered module headings exactly as provided. Do not shorten, merge, rename, or omit them.",
                "- Preserve every module's core actions and business boundary; compress sentences before reducing readability or deleting a module.",
            ]
        )

    style_lines = [
        "STYLE EXECUTION TOKENS",
        f"- Page style: {PAGE_STYLE_LABELS[page_style]}",
        f"- Page style guidance: {PAGE_STYLE_GUIDANCE[page_style]}",
        f"- Current-page execution tokens: {_compact_style_execution_tokens(project_path)}",
        "- Project design constraints (scene, style, and palette):",
        "\n".join(line for line in _read_context_file(project_path / "design_spec.md", 5000).splitlines()
                  if line.startswith(("- purpose:", "- audience:", "- style_profile:", "- style_objective:",
                                      "- palette_id:", "- primary_color:", "- accent_color:", "- background_color:",
                                      "- card_bg:", "- text_color:", "- muted_color:", "- line_color:"))),
        deck_parts["precedence_line"],
        "- Keep the current consulting visual rhythm: clear hierarchy, purposeful whitespace, readable contrast, restrained accents, and consistent alignment.",
    ]
    guardrail_lines = [
        "SEMANTIC AND SVG SAFETY GUARDRAILS",
        "- The original slide brief remains the semantic authority for business facts.",
        "- Visual contracts authorize composition and emphasis only; they are not evidence for new business facts, states, roles, actions, sequences, or conclusions.",
        "- Do not turn administrative, planning, QA, style, or prompt instructions into on-canvas copy.",
        f"- {_WRITING_CONSTRAINT_RULE}",
        "- Preserve explicit labels, qualifiers, status, scope, numbers, and conclusion strength; do not infer reverse-side actions or unstated business relationships.",
        "- Preserve Simplified Chinese exactly and do not output mojibake.",
        '- Return exactly one complete valid SVG with viewBox="0 0 1280 720".',
        "- The first child must be a full-canvas background rect; use native SVG text nodes.",
        "- Do not use foreignObject, external images, scripts, animation, web fonts, style, or class; do not use group-level opacity.",
        "- Give every visible text element explicit x/y coordinates; keep text inside the safe area with no overlap or obvious overflow.",
        "- Readability floor: main title >=34px, module title >=20px, body text >=17px.",
        f"- {_HEADLINE_GEOMETRY_RULE}",
        "- XML must be valid and correctly closed.",
    ]
    if deck_parts["guardrail_line"]:
        guardrail_lines.insert(2, deck_parts["guardrail_line"])
    hard_rules = [
        "SVG HARD RULES",
        "- Return only SVG; no Markdown or commentary. The guardrails are non-negotiable.",
    ]
    prompt = "\n\n".join(
        "\n".join(lines)
        for lines in (contract_lines, content_lines, style_lines, guardrail_lines, hard_rules)
    ) + "\n"
    return prompt + "\n" + _VISUAL_GRAMMAR_RULES


def _summarize_block_item(item: object) -> str:
    if isinstance(item, dict):
        parts: list[str] = []
        for key in ("phase", "date", "title", "label", "value", "body", "support", "deliverable", "system_support"):
            value = str(item.get(key) or "").strip()
            if not value:
                continue
            parts.append(f"{key}: {value}")
        if parts:
            return _truncate_text(" | ".join(parts), 280)
    return _truncate_text(item, 280)


def _fallback_blocks_from_prompt(prompt: str) -> list[str]:
    lines = [line.strip(" -•\t") for line in str(prompt or "").splitlines()]
    cleaned = [line for line in lines if line and len(line) > 2]
    if not cleaned:
        return []
    numbered = [line for line in cleaned if re.match(r"^(\d+[\.\)]|[一二三四五六七八九十]+[、\.])", line)]
    candidates = numbered if numbered else cleaned
    return [_truncate_text(item, 260) for item in candidates[:12]]


def plan_slide_blocks(project_path: Path, slide: dict, max_blocks: int = PROGRESSIVE_MAX_BLOCKS) -> list[dict[str, str]]:
    slide_id = int(slide.get("slide_id") or 0)
    content = _read_blueprint_slide_content(project_path, slide_id)
    list_keys = (
        "cards",
        "items",
        "kpis",
        "steps",
        "phases",
        "events",
        "pros",
        "cons",
        "capabilities",
        "pillars",
        "initiatives",
    )
    blocks: list[dict[str, str]] = []
    for key in list_keys:
        value = content.get(key) if isinstance(content, dict) else None
        if not isinstance(value, list):
            continue
        for index, item in enumerate(value, start=1):
            text = _summarize_block_item(item)
            if not text:
                continue
            blocks.append({"label": f"{key}_{index}", "text": text})
    for key in ("left", "right"):
        value = content.get(key) if isinstance(content, dict) else None
        if isinstance(value, dict):
            text = _summarize_block_item(value)
            if text:
                blocks.append({"label": key, "text": text})
    if not blocks:
        blocks = [{"label": f"prompt_{idx + 1}", "text": text} for idx, text in enumerate(_fallback_blocks_from_prompt(slide_prompt_text(slide)))]
    if not blocks:
        fallback = _truncate_text(slide_prompt_text(slide) or slide.get("title") or f"Slide {slide_id}", 260)
        blocks = [{"label": "main", "text": fallback}]
    max_blocks = max(1, int(max_blocks or PROGRESSIVE_MAX_BLOCKS))
    if len(blocks) <= max_blocks:
        return blocks
    head = blocks[: max_blocks - 1]
    tail = blocks[max_blocks - 1 :]
    merged = " || ".join(item["text"] for item in tail if item.get("text"))
    head.append({"label": f"merged_{len(tail)}", "text": _truncate_text(merged, 540)})
    return head


def _set_progress_state(
    slide: dict,
    *,
    phase: str,
    block_total: int,
    block_completed: int,
    current_block_label: str = "",
) -> None:
    stamp = now_iso()
    slide["generation_phase"] = str(phase or "")
    slide["block_total"] = max(0, int(block_total or 0))
    slide["block_completed"] = max(0, min(int(block_completed or 0), slide["block_total"]))
    slide["current_block_label"] = str(current_block_label or "")
    slide["lock_updated_at"] = stamp


def _clear_progress_state(slide: dict) -> None:
    slide["generation_phase"] = "completed"
    slide["current_block_label"] = ""
    slide["lock_updated_at"] = now_iso()


def _persist_current_slide(
    project_path: Path,
    status: dict,
    slide: dict,
    *,
    status_patch: dict | None = None,
    event_type: str = "",
    event_message: str = "",
) -> tuple[dict, dict]:
    slide_id = int(slide.get("slide_id") or 0)
    latest_status = merge_slide_status(
        project_path,
        status,
        slide_id,
        dict(slide),
        status_patch=status_patch,
        event_type=event_type,
        event_message=event_message,
    )
    latest_slide = next(
        (item for item in latest_status.get("slides", []) if isinstance(item, dict) and int(item.get("slide_id") or 0) == slide_id),
        slide,
    )
    return latest_status, latest_slide


def _write_svg_with_timing(target: Path, svg: str, *, newline: str | None = None) -> None:
    write_started_perf = time.perf_counter()
    try:
        target.write_text(svg, encoding="utf-8", newline=newline)
    finally:
        _record_provider_request_postprocess(write_svg_ms=_elapsed_ms(write_started_perf))


def run_progressive_slide_generation(
    *,
    project_name: str,
    project_path: Path,
    status: dict,
    slide: dict,
    config: GenerationConfig,
    target: Path,
    generate: Callable[[str, GenerationConfig], str],
    polish_effort: str = "balanced",
    on_polish_start: Callable[[], None] | None = None,
    extract_candidate: Callable[[str], str] = extract_svg,
) -> tuple[str, list[dict[str, str]]]:
    return _run_progressive_slide_generation(
        project_name=project_name,
        project_path=project_path,
        status=status,
        slide=slide,
        config=config,
        target=target,
        generate=generate,
        polish_effort=polish_effort,
        max_blocks=PROGRESSIVE_MAX_BLOCKS,
        plan_slide_blocks=plan_slide_blocks,
        build_slide_prompt=build_slide_prompt,
        extract_svg=extract_candidate,
        write_svg=_write_svg_with_timing,
        set_progress_state=_set_progress_state,
        persist_current_slide=_persist_current_slide,
        clear_progress_state=_clear_progress_state,
        on_polish_start=on_polish_start or (lambda: None),
    )


def build_slide_prompt(
    project_name: str,
    project_path: Path,
    slide: dict,
    *,
    phase: str = "full",
    block_payload: dict[str, str] | None = None,
    prior_svg: str = "",
) -> str:
    slide_id = int(slide.get("slide_id") or 1)
    slide_no = int(slide.get("slide_no") or slide_id)
    raw_slide_prompt = str(slide.get("prompt") or "").strip()
    page_type = _normalized_page_type(slide.get("page_type"))
    content_handling = _normalized_content_handling(slide.get("content_handling"))
    page_style = _normalized_page_style(slide.get("page_style"))
    phase_name = str(phase or "full").strip().lower()
    edit_context = _current_page_svg_edit_context(prior_svg, slide) if phase_name == "full" else ""
    visual_item = _read_slide_payload(project_path / "slide_visual_plan.json", slide_id)
    structured_contract = _structured_slide_contract(visual_item)
    reconstruction_context = _executor_packet_reconstruction_context(
        project_name,
        project_path,
        slide_id,
        slide_no,
    )
    phase_context = ""
    if phase_name != "full":
        payload_text = json.dumps(block_payload or {}, ensure_ascii=False, indent=2)
        prior_svg_excerpt = (
            prior_svg.replace("\n", " ")
            if phase_name == "polish"
            else _truncate_text(prior_svg.replace("\n", " "), 8000)
        ) if prior_svg else ""
        phase_context = f"""

## progressive rendering mode
- current phase: {phase_name}
- editing policy: preserve existing visual hierarchy and only add/refine what current phase requests.
- block payload:
{payload_text}
- previous svg excerpt:
{prior_svg_excerpt or "(none)"}"""
    golden_context = _golden_asset_prompt_context(visual_item)
    chart_context = _deterministic_chart_prompt_context(visual_item)
    if phase_name in {"full", "polish"} and structured_contract:
        prompt = _build_structured_slide_prompt(
            project_name,
            project_path,
            slide,
            visual_item=visual_item,
            contract=structured_contract,
            page_type=page_type,
            content_handling=content_handling,
            page_style=page_style,
        )
        if reconstruction_context:
            prompt += f"\n{reconstruction_context}"
        prompt = f"{prompt}\n{golden_context}{chart_context}{edit_context}"
        return f"{prompt}{phase_context}"
    blueprint_context = _read_slide_context(
        project_path / "blueprint.json",
        slide_id,
        limit=5000,
        excluded_keys=frozenset({"prompt", "source_refs"}),
    )
    visual_plan_context = _read_slide_context(
        project_path / "slide_visual_plan.json",
        slide_id,
        limit=5000,
        excluded_keys=frozenset({"source_refs", "candidate_archetypes", "design_story"}),
    )
    page_task_sheet = _compact_page_task_sheet(project_path, slide_id)
    deck_parts = deck_fact_prompt_parts(project_path)
    prompt = f"""You are generating one production SVG page for a PowerPoint deck.

Project: {project_name}
Slide: {slide_no}
Title: {slide.get("title") or f"Slide {slide_no}"}
Page type: {page_type}
Content handling: {CONTENT_HANDLING_LABELS[content_handling]}
Content handling guidance: {CONTENT_HANDLING_GUIDANCE[content_handling]}
Page style: {PAGE_STYLE_LABELS[page_style]}
Page style guidance: {PAGE_STYLE_GUIDANCE[page_style]}

Return only one complete SVG. No Markdown, no commentary.

{USER_LAYOUT_AUTHORITY}
{_VISUAL_GRAMMAR_RULES}
Hard requirements:
- Use native SVG only, with <svg viewBox="0 0 1280 720">.
- Do not use foreignObject, external images, scripts, animation, or web fonts.
- Do not use <style> blocks or class attributes; put font, fill, stroke, and size directly on each SVG element.
- Do not put opacity on <g> groups; if transparency is needed, put fill-opacity or stroke-opacity on the specific shape.
- Write Chinese text as real <text> nodes.
- Every visible <text> element must have explicit x and y attributes; when using <tspan> lines, the parent <text> must also carry x/y matching the first visible tspan.
- Preserve Simplified Chinese exactly. Never output mojibake/re-encoded text such as "鍥", "绗", "寰", "涓", or "鏂".
- Keep the page presentation-ready, with clear hierarchy and no overlapping text.
{deck_parts["precedence_line"]}
- Treat the original slide brief as the semantic authority for business facts. Planning artifacts may organize explicit facts, but they do not authorize new business meaning.
- Do not invent statuses, owners, stage names, business actions, or conclusions that are absent from the original slide brief.{deck_parts["restriction_line"]}
- Faithful professional compression and rewriting are allowed, but they must not change or add any business object, action, relationship, number, status, scope, or conclusion strength from the original slide brief.
- Do not omit qualifiers that carry status, scope, or conclusion strength. For example, “已计划未开展” must not be shortened to “已计划”.
- Do not infer the reverse-side action from a stated action. For example, “T2汇总TN材料” does not authorize “TN提供材料” or “TN配合汇总”.
- Keep explicit business labels such as T1, T2, and TN exactly as written. Do not expand them into newly named tiers or roles.
- A bottom takeaway may be used when it is explicitly stated in or directly supported by the original slide brief. It may faithfully compress the supported conclusion, but must not add a new business conclusion or strengthen the original conclusion.
- Unless the exact meaning is explicit in the original slide brief, do not add labels such as “进行中”, “目标”, “形成闭环”, or “执行标准”.
- Unless explicitly present in the original slide brief, do not add claims such as “全程可追溯”, “管理模型”, or “动作清晰”.
- A visual contract authorizes composition and emphasis only. It must never be treated as evidence for a new state, role, sequence, hierarchy, action, or conclusion.
- Use the page task sheet as the compact planning bridge; if it conflicts with an explicit user requirement, keep the user requirement unless it breaks hard export/readability/safe-area rules.
- Use slide_visual_plan.json, including visual_contract.recommended_diagram_grammar, visual_contract.must_answer_question, page_prompt_pattern.block_structure, and density_budget, as automatic layout recommendations only.
- Do not turn admin/style instructions into on-canvas copy. Use blueprint content and visual_contract.text_budget as the copy budget; use target audience, scene, colors, and style sections only as design constraints.
- {_WRITING_CONSTRAINT_RULE}
- Think through a structure pass and a polish pass internally, then output only the final refined SVG.
- The main headline font-size must be at least 40px on content pages; use 44-52px when the title is short enough.
- {_HEADLINE_GEOMETRY_RULE}
- Hard cap the page at 24 visible <text> elements. Treat 24 as an upper limit, not a target. Merge short labels into grouped <text> blocks with <tspan> lines instead of scattering many small text fragments.
- Do not build mock dashboards, chart axes, legends, month labels, or decorative KPI readouts unless the user explicitly asks for a dashboard. Source-supported KPI cards, status chips, progress bars and small comparison tables are allowed when appropriate; never invent their values or status. Axis labels and numbers count against the text-node cap.
- Body text should follow the page-specific block structure and density budget; avoid tiny disconnected captions unless they are axis labels or compact chips.
- All visible <text> must have strong contrast against its local background. On white or light cards, use dark text (#172033/#344054/#932141); do not use pale pink/gray decorative numbers as text. If step numbers are needed, use high-contrast small badges or shape-only decoration instead of low-contrast text.
- For arrow-linked cards, leave at least 96px between cards for labels, or put the label in a filled chip above/below the arrow; never squeeze text into a narrow gap.
- Do not use orange accent text on white or pale backgrounds. Reserve orange for rules, icons, or small filled tags; use wine (#932141) or navy (#123B7A) for readable text on light surfaces.
- Avoid gradient fills behind text on content pages; use solid fills so the PPT exporter and QA checker can preserve readability.
- Keep text within the safe area: x >= 96, x + width <= 1184, y >= 56, y + height <= 664.
- The first child of the SVG must be a full-canvas background <rect x="0" y="0" width="1280" height="720" fill="...">; do not rely only on <svg style="background-color: ...">.
- For card layouts, reserve a clear card header band: body text must start at least 24px below any card number/tag/title row and at least 18px below the header divider. Card header labels and body text bounding boxes must not touch or overlap.
- Keep the slide concise: short labels and compact phrases are better than copying every instruction onto the canvas.
- The SVG must be valid XML. Close every tag correctly.

## original slide brief
{raw_slide_prompt or "(No separate user slide brief was recorded.)"}

{deck_parts["section"]}## AUTOMATIC LAYOUT RECOMMENDATIONS
<automatic_layout_recommendations>
- The page should feel like a senior consulting/internal-practice deck, not a quick four-card wireframe, dashboard, poster, webpage, or tool advertisement.
- Use restrained visual sophistication: strong title hierarchy, purposeful whitespace, aligned geometry, subtle dividers, meaningful emphasis, and a bottom takeaway only when it is explicitly stated in or directly supported by the source.
- If the brief asks for a quadrant/map, make it a polished practice map with connective structure and clear focus. Avoid plain equal white cards unless the brief explicitly requires a raw table.
- Use 2-4 consistent x-alignment tracks for the whole page. Snap module titles, body text, and evidence labels to the same column rails.
## visual intensity policy by page type
{_visual_intensity_guidance(page_type)}

## page task sheet
{page_task_sheet}

## design_spec.md
{_read_context_file(project_path / "design_spec.md", 5000)}

## art_direction.md
{_read_context_file(project_path / "art_direction.md", 5000)}

## reference_pack.json
{_read_context_file(project_path / "reference_pack.json", 5000)}

## blueprint.json
{blueprint_context}

## slide_visual_plan.json
{visual_plan_context}

## slide task
{_read_slide_task_context(project_path / "agent_tasks" / f"slide_{slide_no:02d}.md", 7000)}
</automatic_layout_recommendations>
{phase_context}
"""
    prompt = f"{prompt}\n{reconstruction_context}" if reconstruction_context else prompt
    return f"{prompt}\n{golden_context}{chart_context}{edit_context}"


def slide_prompt_text(slide: dict) -> str:
    return str(slide.get("prompt") or "").strip()


def _has_current_page_iteration_note(slide: dict) -> bool:
    # shortcut: page_authoring persists a non-empty iteration_note with this marker; update if that contract moves.
    _, marker, note = slide_prompt_text(slide).rpartition("追加修改要求：")
    return bool(marker and note.strip())


def mark_waiting_for_prompt(slide: dict, target: Path) -> None:
    slide["status"] = "waiting_prompt"
    slide["has_svg"] = target.exists()
    slide["qa_status"] = "not_run"
    slide["last_error"] = PROMPT_REQUIRED_MESSAGE


def _ensure_planning_before_generation(project_path: Path, status: dict) -> None:
    ensure_formal_planning(project_path, status)


def auto_generate_project(
    project_name: str,
    project_path: Path,
    config: GenerationConfig | None = None,
    generate: Callable[[str, GenerationConfig], str] = call_slide_model_generate,
    max_workers: int | None = None,
) -> dict:
    status = load_status(project_path)
    if not status:
        raise ValueError("Project status not found.")
    normalize_polish_effort(status.get("polish_effort"))
    _ensure_planning_before_generation(project_path, status)
    status["generation_mode"] = "api_auto"
    config = config or load_generation_config()
    if not config.configured():
        raise ValueError(f"{config.provider} API key is not configured. Set env var or configure {config.provider}_api_key_env in workbench/settings.local.json.")
    _reset_generation_trace()
    reset_provider_request_records()
    status["generation"] = config.public_metadata()
    status["generation_fallback_trace"] = []
    save_status(project_path, status)

    output_dir = project_path / "svg_output"
    output_dir.mkdir(parents=True, exist_ok=True)
    generated: list[int] = []
    skipped: list[int] = []
    failed: list[int] = []
    blocked: list[int] = []
    queued: list[int] = []
    paused = False
    pause_reason = ""
    consecutive_transient_reason = ""
    consecutive_transient_failures = 0
    slide_ids = [int(item.get("slide_id") or 0) for item in list(status.get("slides", []))]
    if max_workers is None:
        max_workers = int(os.environ.get("WORKBENCH_BATCH_MAX_WORKERS", "3"))
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or not 1 <= max_workers <= 16:
        raise ValueError("max_workers must be an integer between 1 and 16.")
    pending_ids = []
    for slide_id in slide_ids:
        if slide_id <= 0:
            continue
        live_status = load_status(project_path) or {}
        live_slide = next((entry for entry in live_status.get("slides", []) if int(entry.get("slide_id") or 0) == slide_id), None)
        if not isinstance(live_slide, dict):
            continue
        slide_no = int(live_slide.get("slide_no") or slide_id)
        target = output_dir / f"slide_{slide_no:02d}.svg"
        if live_slide.get("has_svg") and target.exists():
            continue
        if str(live_slide.get("status") or "") in {"queued", "running", "generating"} or str(live_slide.get("generation_phase") or "") in {"queued", "starting", "running", "retrying"}:
            queued.append(slide_id)
            continue
        if not slide_prompt_text(live_slide):
            mark_waiting_for_prompt(live_slide, target)
            live_slide.update(generation_phase="waiting_prompt", block_total=0, block_completed=0, current_block_label="", lock_updated_at=now_iso())
            merge_slide_status(project_path, live_status, slide_id, live_slide)
            skipped.append(slide_id)
            continue
        pending_ids.append(slide_id)

    def generate_one(slide_id: int):
        reset_provider_request_records()
        try:
            result = auto_generate_slide(project_name, project_path, slide_id, config=config, generate=generate, overwrite=True, _runtime_component="component.workbench.full-generation")
            return result, None, drain_provider_request_records()
        except Exception as exc:
            return None, exc, drain_provider_request_records()

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        inflight = {}
        while pending_ids or inflight:
            while pending_ids and len(inflight) < max_workers and not paused:
                slide_id = pending_ids.pop(0)
                inflight[executor.submit(generate_one, slide_id)] = slide_id
            if not inflight:
                break
            done, _ = wait(inflight, return_when=FIRST_COMPLETED)
            for future in sorted(done, key=lambda item: inflight[item]):
                slide_id = inflight.pop(future)
                result, error, records = future.result()
                _PROVIDER_REQUEST_ATTEMPTS.set((*_PROVIDER_REQUEST_ATTEMPTS.get(()), *records["attempts"]))
                _PROVIDER_REQUEST_POSTPROCESS.set((*_PROVIDER_REQUEST_POSTPROCESS.get(()), *records["postprocess"]))
                if error is None:
                    generated.extend(int(value) for value in (result.get("generated_slides") or []) if int(value) > 0)
                    consecutive_transient_reason = ""
                    consecutive_transient_failures = 0
                    continue
                if not isinstance(error, RuntimeError):
                    raise error
                failed.append(slide_id)
                failure_code = _slide_failure_code(project_path, slide_id)
                if failure_code in SYSTEMIC_BATCH_PAUSE_REASONS:
                    pause_reason, paused = failure_code, True
                elif failure_code in TRANSIENT_BATCH_PAUSE_REASONS:
                    consecutive_transient_failures = consecutive_transient_failures + 1 if failure_code == consecutive_transient_reason else 1
                    consecutive_transient_reason = failure_code
                    if consecutive_transient_failures >= TRANSIENT_BATCH_PAUSE_THRESHOLD:
                        pause_reason, paused = failure_code, True
                else:
                    consecutive_transient_reason = ""
                    consecutive_transient_failures = 0
        if paused and pending_ids:
            blocked.extend(_block_remaining_slides_after_pause(project_path, pending_ids, pause_reason, f"Batch generation paused: {pause_reason}."))

    generated.sort()
    failed.sort()

    status = load_status(project_path)
    if not status:
        raise ValueError("Project status not found after generation.")
    status["project_status"] = "svg_ready" if all(slide.get("has_svg") for slide in status.get("slides", [])) else "svg_partial"
    status["generation"] = config.public_metadata()
    if generated:
        trace = status.get("generation_fallback_trace") if isinstance(status.get("generation_fallback_trace"), list) else []
        success_provider = next(
            (str(item.get("provider")) for item in reversed(trace) if isinstance(item, dict) and item.get("event") == "success" and item.get("provider")),
            config.provider,
        )
        add_event(status, "api_auto_generate", f"Generated SVG pages via {success_provider}: {', '.join(map(str, generated))}.")
    if skipped:
        add_event(status, "api_auto_generate_skipped", f"Skipped pages without prompts: {', '.join(map(str, skipped))}.")
    if queued:
        add_event(status, "api_auto_generate_already_queued", f"Skipped pages already queued or running: {', '.join(map(str, queued))}.")
    if failed:
        add_event(status, "api_auto_generate_partial_failed", f"Pages failed during batch generation: {', '.join(map(str, failed))}.")
    if blocked:
        status["deck_status"] = "paused"
        status["generation_pause_reason"] = pause_reason
        add_event(status, "api_auto_generate_blocked", f"Pages blocked by batch pause: {', '.join(map(str, blocked))}.")
    if not generated and not skipped and not failed:
        add_event(status, "api_auto_generate", "No missing SVG pages to generate.")
    save_status(project_path, status)
    return {
        "generated_slides": generated,
        "skipped_slides": skipped,
        "failed_slides": failed,
        "blocked_slides": blocked,
        "queued_slides": queued,
        "paused": paused,
        "pause_reason": pause_reason,
        "generated_count": len(generated),
        "failed_count": len(failed),
        "generation": config.public_metadata(),
    }


def auto_generate_slide(
    project_name: str,
    project_path: Path,
    slide_id: int,
    config: GenerationConfig | None = None,
    generate: Callable[[str, GenerationConfig], str] = call_slide_model_generate,
    overwrite: bool = True,
    _runtime_component: str = "component.workbench.page-regeneration",
    experiment_id: str | None = None,
    sample_id: str | None = None,
    prompt_variant_id: str | None = None,
    polish_effort: str | None = None,
    candidate: bool = False,
    max_generation_attempts: int = 2,
) -> dict:
    status = load_status(project_path)
    if not status:
        raise ValueError("Project status not found.")
    polish_effort = normalize_polish_effort(polish_effort if polish_effort is not None else status.get("polish_effort"))
    _ensure_planning_before_generation(project_path, status)
    status["generation_mode"] = "api_auto"
    config = config or load_generation_config()
    if not config.configured():
        raise ValueError(f"{config.provider} API key is not configured. Set env var or configure {config.provider}_api_key_env in workbench/settings.local.json.")
    if isinstance(max_generation_attempts, bool) or not isinstance(max_generation_attempts, int) or not 1 <= max_generation_attempts <= 2:
        raise ValueError("max_generation_attempts must be 1 or 2.")
    _reset_generation_trace()
    effective_generate = generate
    run_id = str(uuid.uuid4())
    begin_provider_request_attempt_scope(project_name=project_name, slide_id=int(slide_id), run_id=run_id)
    started_at = now_iso()
    code_identity = _generation_code_identity()

    slide = next((item for item in status.get("slides", []) if int(item.get("slide_id") or 0) == int(slide_id)), None)
    if slide is None:
        raise ValueError(f"Slide {slide_id} not found.")
    visual_item = _read_slide_payload(project_path / "slide_visual_plan.json", slide_id)
    slide_no = int(slide.get("slide_no") or slide_id)
    input_identity = _generation_input_identity(project_path, slide, slide_no)
    prompt_sha256s: list[str] = []

    def tracked_generate(prompt: str, candidate_config: GenerationConfig) -> str:
        prompt_sha256s.append(hashlib.sha256(prompt.encode("utf-8")).hexdigest())
        return _generate_with_prompt_identity(effective_generate, prompt, candidate_config)

    output_dir = project_path / "svg_output"
    output_dir.mkdir(parents=True, exist_ok=True)
    official_target = output_dir / f"slide_{slide_no:02d}.svg"
    if candidate and not official_target.is_file():
        raise ValueError("A candidate can only be generated for a page that already has an SVG.")
    target = slide_candidate_path(project_path, slide_id, run_id) if candidate else official_target
    target.parent.mkdir(parents=True, exist_ok=True)
    if not slide_prompt_text(slide):
        mark_waiting_for_prompt(slide, official_target)
        status["generation"] = config.public_metadata()
        status["generation_fallback_trace"] = []
        _persist_current_slide(
            project_path,
            status,
            slide,
            status_patch={"generation": config.public_metadata(), "generation_fallback_trace": []},
            event_type="api_auto_generate_skipped",
            event_message=f"Skipped slide {slide_id}: prompt is empty.",
        )
        raise ValueError(PROMPT_REQUIRED_MESSAGE)
    if target.exists() and not overwrite:
        return {"generated_slides": [], "generated_count": 0, "generation": config.public_metadata()}
    existing_svg_bytes = official_target.read_bytes() if official_target.exists() else None
    had_existing_svg = existing_svg_bytes is not None
    if had_existing_svg and not candidate:
        backup_slide_revision(project_path, slide_no, "before-auto-generate-page")
    existing_svg_for_local_edit = (
        existing_svg_bytes.decode("utf-8", errors="replace")
        if existing_svg_bytes is not None and (candidate or _has_current_page_iteration_note(slide))
        else None
    )
    if existing_svg_for_local_edit is not None:
        # A targeted edit starts from the complete page and needs no scaffold or whole-page polish.
        polish_effort = "fast"

    def build_generation_prompt(*args, **kwargs) -> str:
        if existing_svg_for_local_edit is not None:
            kwargs["prior_svg"] = existing_svg_for_local_edit
        return build_slide_prompt(*args, **kwargs)

    failed_candidate = project_path / "qa" / "failed-generation" / f"slide_{slide_no:02d}" / f"{run_id}.json"

    def record_headline_failure(svg: str, error: ValueError) -> None:
        if failed_candidate.exists():
            return
        try:
            failed_candidate.parent.mkdir(parents=True, exist_ok=True)
            failed_candidate.write_text(json.dumps({
                "first_error": str(error),
                "svg": svg,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            error.add_note(f"Could not save rejected SVG diagnostic: {exc}")

    def extract_candidate(response: str) -> str:
        return extract_svg(
            response,
            repair_headline_overlap=existing_svg_for_local_edit is None,
            preserve_visuals=existing_svg_for_local_edit is not None,
            on_headline_failure=record_headline_failure,
        )

    previous_slide_status = str(slide.get("status") or "svg_ready")
    previous_qa_status = str(slide.get("qa_status") or "not_run")
    previous_project_status = status.get("project_status")
    previous_candidate = slide.get("candidate") if isinstance(slide.get("candidate"), dict) else None
    slide["status"] = "generating"
    if not candidate:
        slide["qa_status"] = "not_run"
    slide["last_error"] = ""
    slide["last_error_code"] = ""
    slide["generation_started_at"] = now_iso()
    slide["generation_completed_at"] = ""
    slide["lock_updated_at"] = now_iso()
    slide["generation_phase"] = "starting"
    slide["block_total"] = 0
    slide["block_completed"] = 0
    slide["current_block_label"] = ""
    status["project_status"] = "generating"
    status["generation"] = config.public_metadata()
    status["generation_fallback_trace"] = []
    status, slide = _persist_current_slide(
        project_path,
        status,
        slide,
        status_patch={"project_status": "generating", "generation": config.public_metadata(), "generation_mode": "api_auto", "generation_fallback_trace": []},
        event_type="api_auto_generate_started",
        event_message=f"Slide {slide_id} auto generation started.",
    )

    planned_blocks: list[dict[str, str]] = []
    old_svg_stat = official_target.stat() if existing_svg_for_local_edit is not None else None
    pending_svg = target.with_suffix(f".{run_id}.tmp")
    rollback_svg = target.with_suffix(f".{run_id}.rollback.tmp")
    local_svg_replaced = False
    generation_finished = False
    polish_stage_entered = False

    def mark_polish_started() -> None:
        nonlocal polish_stage_entered
        polish_stage_entered = True

    try:
        for generation_attempt in range(1, max_generation_attempts + 1):
            polish_stage_entered = False
            try:
                if config.progressive_visualization_enabled and polish_effort != "fast":
                    try:
                        svg, planned_blocks = run_progressive_slide_generation(
                            project_name=project_name,
                            project_path=project_path,
                            status=status,
                            slide=slide,
                            config=config,
                            target=target,
                            generate=tracked_generate,
                            polish_effort=polish_effort,
                            on_polish_start=mark_polish_started,
                            extract_candidate=extract_candidate,
                        )
                    except Exception as progressive_exc:
                        if polish_stage_entered:
                            raise
                        _set_progress_state(
                            slide,
                            phase="fallback_single_pass",
                            block_total=max(1, len(planned_blocks)),
                            block_completed=max(0, len(planned_blocks)),
                            current_block_label="fallback",
                        )
                        status, slide = _persist_current_slide(
                            project_path,
                            status,
                            slide,
                            event_type="api_auto_generate_progressive_fallback",
                            event_message=f"Slide {slide_id} progressive generation fallback to single-pass: {user_facing_generation_error(progressive_exc)}",
                        )
                        svg, _ = _run_single_pass_slide_generation(
                            project_name=project_name,
                            project_path=project_path,
                            status=status,
                            slide=slide,
                            config=config,
                            target=target,
                            generate=tracked_generate,
                            polish_effort=polish_effort,
                            build_slide_prompt=build_generation_prompt,
                            extract_svg=extract_candidate,
                            write_svg=_write_svg_with_timing,
                            set_progress_state=_set_progress_state,
                            persist_current_slide=_persist_current_slide,
                            clear_progress_state=_clear_progress_state,
                            on_polish_start=mark_polish_started,
                        )
                else:
                    svg, planned_blocks = _run_single_pass_slide_generation(
                        project_name=project_name,
                        project_path=project_path,
                        status=status,
                        slide=slide,
                        config=config,
                        target=target,
                        generate=tracked_generate,
                        polish_effort=polish_effort,
                        build_slide_prompt=build_generation_prompt,
                        extract_svg=extract_candidate,
                        write_svg=_write_svg_with_timing,
                        set_progress_state=_set_progress_state,
                        persist_current_slide=_persist_current_slide,
                        clear_progress_state=_clear_progress_state,
                        on_polish_start=mark_polish_started,
                    )
                svg = _inject_deterministic_chart(svg, visual_item)
                if old_svg_stat is not None:
                    assert existing_svg_bytes is not None
                    # Stage the old bytes before the swap so rollback only needs a rename.
                    rollback_svg.write_bytes(existing_svg_bytes)
                    os.utime(rollback_svg, ns=(old_svg_stat.st_atime_ns, old_svg_stat.st_mtime_ns))
                    try:
                        _write_svg_with_timing(pending_svg, svg, newline="")
                        pending_svg.replace(target)
                        local_svg_replaced = True
                    finally:
                        pending_svg.unlink(missing_ok=True)
                break
            except Exception as generation_exc:
                retry_reason = _auto_generation_retry_reason(generation_exc)
                if generation_attempt >= max_generation_attempts or not retry_reason:
                    raise
                slide["generation_phase"] = "retrying"
                slide["last_error"] = user_facing_generation_error(generation_exc)
                slide["lock_updated_at"] = now_iso()
                status, slide = _persist_current_slide(
                    project_path,
                    status,
                    slide,
                    event_type="api_auto_generate_retry",
                    event_message=f"Slide {slide_id} auto generation retry after {retry_reason}: {user_facing_generation_error(generation_exc)}",
                )

        generation_finished = True
        if candidate or existing_svg_for_local_edit is None:
            _write_svg_with_timing(target, svg)
        if candidate:
            slide["candidate"] = {
                "path": str(target.relative_to(project_path)).replace("\\", "/"),
                "slide_id": int(slide_id),
                "base_hash": hashlib.sha256(existing_svg_bytes or b"").hexdigest(),
                "generated_at": now_iso(),
            }
            slide.pop("candidate_error", None)
        slide["status"] = previous_slide_status if candidate else "svg_ready"
        slide["has_svg"] = True
        slide["svg_path"] = f"svg_output/slide_{slide_no:02d}.svg"
        slide["qa_status"] = previous_qa_status if candidate else "not_run"
        slide["last_error"] = ""
        slide["last_error_code"] = ""
        slide.pop("recommended_action", None)
        slide["generation_completed_at"] = now_iso()
        slide["lock_updated_at"] = now_iso()
        slide["block_total"] = max(slide.get("block_total") or len(planned_blocks), len(planned_blocks))
        slide["block_completed"] = slide["block_total"]
        slide["generation_phase"] = "completed"
        slide["current_block_label"] = ""
        if not candidate:
            status["project_status"] = "svg_ready" if all(item.get("has_svg") for item in status.get("slides", [])) else "svg_partial"
        trace = last_generation_trace()
        slide["generation_run_identity"] = _generation_run_identity(
            project_name=project_name,
            slide_no=slide_no,
            input_identity=input_identity,
            prompt_sha256s=prompt_sha256s,
            config=config,
            trace=trace,
            code=code_identity,
            runtime_component=_runtime_component,
            run_id=run_id,
            experiment_id=experiment_id,
            sample_id=sample_id,
            prompt_variant_id=prompt_variant_id,
            started_at=started_at,
            output_path=target,
        )
        status["generation"] = config.public_metadata()
        status["generation_fallback_trace"] = trace[-20:] if trace else []
        fallback_used = any(item.get("event") == "fallback_next_provider" for item in trace)
        success_provider = next(
            (str(item.get("provider")) for item in reversed(trace) if item.get("event") == "success" and item.get("provider")),
            config.provider,
        )
        if fallback_used:
            status, slide = _persist_current_slide(
                project_path,
                status,
                slide,
                status_patch={"generation": config.public_metadata(), "generation_mode": "api_auto", "generation_fallback_trace": trace[-20:] if trace else []},
                event_type="api_auto_generate_fallback",
                event_message=f"Slide {slide_id} used quota fallback across providers.",
            )
        success_patch = {
            "generation": config.public_metadata(),
            "generation_mode": "api_auto",
            "generation_fallback_trace": trace[-20:] if trace else [],
        }
        latest_slides = (load_status(project_path) or status).get("slides", [])
        if candidate:
            success_patch["project_status"] = previous_project_status or status.get("project_status") or "svg_ready"
        else:
            success_patch["project_status"] = "svg_ready" if all(
                item.get("has_svg") or int(item.get("slide_id") or 0) == int(slide_id)
                for item in latest_slides
                if isinstance(item, dict)
            ) else "svg_partial"
        _persist_current_slide(
            project_path,
            status,
            slide,
            status_patch=success_patch,
            event_type="api_auto_generate",
            event_message=f"Generated SVG page via {success_provider}: {slide_id}.",
        )
        if candidate and previous_candidate:
            old_candidate_path = resolve_slide_candidate_path(project_path, previous_candidate)
            if old_candidate_path and old_candidate_path != target:
                old_candidate_path.unlink(missing_ok=True)
        result = {"generated_slides": [slide_id], "generated_count": 1, "generation": config.public_metadata()}
        if local_svg_replaced:
            rollback_svg.unlink()
        return result
    except Exception as exc:
        if generation_finished and old_svg_stat is None:
            raise
        if local_svg_replaced:
            rollback_svg.replace(target)
            local_svg_replaced = False
        message = user_facing_generation_error(exc)
        reason_code = _auto_generation_failure_reason(exc)
        trace = last_generation_trace()
        if candidate:
            target.unlink(missing_ok=True)
        elif existing_svg_bytes is not None:
            if existing_svg_for_local_edit is None:
                target.write_bytes(existing_svg_bytes)
        else:
            if target.exists():
                revision_dir = project_path / "revisions" / f"slide_{slide_no:02d}"
                revision_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
                archive_target = revision_dir / f"{stamp}-failed-generation-intermediate.svg"
                suffix = 1
                while archive_target.exists():
                    archive_target = revision_dir / f"{stamp}-failed-generation-intermediate-{suffix}.svg"
                    suffix += 1
                target.replace(archive_target)
        preserved_existing_svg = existing_svg_bytes is not None
        slide["status"] = previous_slide_status if candidate else ("qa_failed" if preserved_existing_svg else "failed")
        slide["has_svg"] = preserved_existing_svg
        slide["qa_status"] = previous_qa_status if candidate else ("failed" if preserved_existing_svg else "not_run")
        if candidate:
            slide["candidate_error"] = message
        slide["svg_path"] = f"svg_output/slide_{slide_no:02d}.svg"
        slide["last_error"] = message
        slide["last_error_code"] = reason_code
        if reason_code in {"provider_busy", "svg_parse_error"}:
            slide["recommended_action"] = "auto_generate"
        slide["generation_completed_at"] = now_iso()
        slide["lock_updated_at"] = now_iso()
        slide["generation_phase"] = "failed_preserved_previous" if preserved_existing_svg else "failed"
        status["project_status"] = "svg_partial" if any(item.get("has_svg") for item in status.get("slides", [])) else "waiting_codex"
        status["generation"] = config.public_metadata()
        status["generation_fallback_trace"] = trace[-20:] if trace else []
        slide["generation_run_identity"] = _generation_run_identity(
            project_name=project_name,
            slide_no=slide_no,
            input_identity=input_identity,
            prompt_sha256s=prompt_sha256s,
            config=config,
            trace=trace,
            code=code_identity,
            runtime_component=_runtime_component,
            run_id=run_id,
            experiment_id=experiment_id,
            sample_id=sample_id,
            prompt_variant_id=prompt_variant_id,
            started_at=started_at,
            output_path=None,
            failure_reason=reason_code,
        )
        latest_slides = (load_status(project_path) or status).get("slides", [])
        if candidate:
            project_status = previous_project_status or "svg_ready"
        elif preserved_existing_svg:
            project_status = "qa_failed"
        else:
            project_status = "svg_partial" if any(item.get("has_svg") for item in latest_slides if isinstance(item, dict)) else "waiting_codex"
        status_patch = {
            "generation_mode": "api_auto",
            "project_status": project_status,
            "generation": config.public_metadata(),
            "generation_fallback_trace": trace[-20:] if trace else [],
        }
        _persist_current_slide(
            project_path,
            status,
            slide,
            status_patch=status_patch,
            event_type="api_auto_generate_failed",
            event_message=f"Slide {slide_id} auto generation failed: {message}",
        )
        raise RuntimeError(message) from exc
    finally:
        if old_svg_stat is not None and not local_svg_replaced:
            rollback_svg.unlink(missing_ok=True)
