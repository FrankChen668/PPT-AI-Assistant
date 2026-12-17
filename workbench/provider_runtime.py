from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Callable

from workbench.generation_settings import (
    DEFAULT_DEEPSEEK_BASE_URL,
    DEFAULT_SILICONFLOW_BASE_URL,
    DEFAULT_XIAOMI_BASE_URL,
    GEMINI_ENDPOINT,
    GEMINI_QUOTA_EXHAUSTED_MESSAGE,
    ConfigMismatchError,
    GenerationConfig,
)
from workbench.state import now_iso
from workbench import llm_client
from workbench.http_transport import open_no_redirect

_GENERATION_TRACE: ContextVar[tuple[dict, ...]] = ContextVar("workbench_generation_trace", default=())

_GENERATION_PROMPT_SHA256: ContextVar[str] = ContextVar("workbench_generation_prompt_sha256", default="")

_PROVIDER_REQUEST_SCOPE: ContextVar[dict | None] = ContextVar("workbench_provider_request_scope", default=None)

_PROVIDER_REQUEST_ATTEMPTS: ContextVar[tuple[dict, ...]] = ContextVar("workbench_provider_request_attempts", default=())

_PROVIDER_REQUEST_POSTPROCESS: ContextVar[tuple[dict, ...]] = ContextVar(
    "workbench_provider_request_postprocess", default=()
)

_GENERATION_LIMIT_STATE: dict[tuple[str, int], datetime] = {}

SENSITIVE_TRACE_KEYS = {"api_key", "apikey", "authorization", "token", "secret"}

GENERATION_ERROR_LIMIT = 900

SECRET_PATTERNS = (
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.I),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{8,}\b"),
    re.compile(r"([?&](?:api_key|key|token|access_token)=)[^&\s]+", re.I),
)

def sanitize_generation_error_message(message: object, limit: int = GENERATION_ERROR_LIMIT) -> str:
    text = re.sub(r"\s+", " ", str(message or "")).strip()
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(lambda match: f"{match.group(1)}[redacted]" if match.lastindex else "[redacted]", text)
    if len(text) > limit:
        text = text[: max(1, limit - 3)].rstrip() + "..."
    return text

def _sanitize_generation_trace_value(value: object) -> object:
    if isinstance(value, str):
        return sanitize_generation_error_message(value)
    if isinstance(value, dict):
        return {
            str(key): _sanitize_generation_trace_value(item)
            for key, item in value.items()
            if str(key).strip().lower() not in SENSITIVE_TRACE_KEYS
        }
    if isinstance(value, list):
        return [_sanitize_generation_trace_value(item) for item in value[:20]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return sanitize_generation_error_message(value)

def sanitize_generation_trace(trace: object) -> list[dict]:
    if not isinstance(trace, list):
        return []
    sanitized: list[dict] = []
    for item in trace[-20:]:
        if not isinstance(item, dict):
            continue
        sanitized_item = _sanitize_generation_trace_value(item)
        if isinstance(sanitized_item, dict):
            sanitized.append(sanitized_item)
    return sanitized

def _reset_generation_trace() -> None:
    _GENERATION_TRACE.set(())

def _trace_generation_event(**event: object) -> None:
    prompt_sha256 = _GENERATION_PROMPT_SHA256.get()
    if prompt_sha256:
        event.setdefault("prompt_sha256", prompt_sha256)
    safe_event = sanitize_generation_trace([event])[0] if event else {}
    _GENERATION_TRACE.set((*_GENERATION_TRACE.get(()), safe_event))

def _generate_with_prompt_identity(
    generate: Callable[[str, GenerationConfig], str],
    prompt: str,
    config: GenerationConfig,
) -> str:
    prompt_sha256 = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    token = _GENERATION_PROMPT_SHA256.set(prompt_sha256)
    try:
        return generate(prompt, config)
    finally:
        _GENERATION_PROMPT_SHA256.reset(token)

PROVIDER_OUTCOME_RESPONSE_RECEIVED = "response_received"

PROVIDER_OUTCOME_REQUEST_FAILED = "request_failed"

PROVIDER_USAGE_REPORTED = "reported"

PROVIDER_USAGE_UNAVAILABLE = "unavailable"

USAGE_UNAVAILABLE_NO_USAGE = "provider_response_without_usage"

USAGE_UNAVAILABLE_NOT_PARSABLE = "provider_usage_field_not_parsable"

USAGE_UNAVAILABLE_BODY_NOT_PARSABLE = "provider_response_body_not_parsable"

USAGE_UNAVAILABLE_NO_RESPONSE = "provider_error_no_response"

USAGE_UNAVAILABLE_CONTRACT_UNVERIFIED = "provider_usage_contract_unverified"

# One entry per provider whose published response contract has been confirmed.
PROVIDER_USAGE_FIELD_CONTRACTS: dict[str, tuple[str, str, str, str]] = {
    # usageMetadata of the generateContent response (promptTokenCount / candidatesTokenCount / totalTokenCount).
    "google": ("usageMetadata", "promptTokenCount", "candidatesTokenCount", "totalTokenCount"),
    # usage of the /chat/completions response (prompt_tokens / completion_tokens / total_tokens).
    "siliconflow": ("usage", "prompt_tokens", "completion_tokens", "total_tokens"),
    "deepseek": ("usage", "prompt_tokens", "completion_tokens", "total_tokens"),
}

def _elapsed_ms(started_perf: float) -> int:
    return max(0, round((time.perf_counter() - started_perf) * 1000))

def begin_provider_request_attempt_scope(*, project_name: str, slide_id: int, run_id: str) -> None:
    """Stamp following provider requests with the page generation they belong to."""
    _PROVIDER_REQUEST_SCOPE.set(
        {"project_name": str(project_name or ""), "slide_id": slide_id, "run_id": str(run_id or "")}
    )

def reset_provider_request_records() -> None:
    _PROVIDER_REQUEST_SCOPE.set(None)
    _PROVIDER_REQUEST_ATTEMPTS.set(())
    _PROVIDER_REQUEST_POSTPROCESS.set(())

def drain_provider_request_records() -> dict:
    attempts = list(_PROVIDER_REQUEST_ATTEMPTS.get(()))
    postprocess = list(_PROVIDER_REQUEST_POSTPROCESS.get(()))
    _PROVIDER_REQUEST_ATTEMPTS.set(())
    _PROVIDER_REQUEST_POSTPROCESS.set(())
    return {"attempts": attempts, "postprocess": postprocess}

def _provider_usage_for_provider(provider: str, payload: dict) -> tuple[dict | None, str | None, str | None]:
    contract = PROVIDER_USAGE_FIELD_CONTRACTS.get(provider)
    if contract is None:
        return None, None, USAGE_UNAVAILABLE_CONTRACT_UNVERIFIED
    container_key, input_key, output_key, total_key = contract
    container = payload.get(container_key)
    if not isinstance(container, dict):
        return None, None, USAGE_UNAVAILABLE_NO_USAGE
    usage: dict[str, int | None] = {}
    for target, source in (
        ("input_tokens", input_key),
        ("output_tokens", output_key),
        ("total_tokens", total_key),
    ):
        raw = container.get(source)
        if raw is None:
            usage[target] = None
            continue
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            return None, None, USAGE_UNAVAILABLE_NOT_PARSABLE
        usage[target] = raw
    if all(value is None for value in usage.values()):
        return None, None, USAGE_UNAVAILABLE_NO_USAGE
    return usage, f"{provider}.{container_key}", None

def _record_provider_request_attempt(
    *,
    provider: str,
    requested_model: str,
    actual_model: str | None,
    provider_outcome: str,
    started_perf: float,
    started_at: str,
    usage: dict | None = None,
    usage_contract: str | None = None,
    usage_unavailable_reason: str | None = None,
    failure_reason: str | None = None,
    http_status: int | None = None,
    key_index: int | None = None,
) -> None:
    scope = _PROVIDER_REQUEST_SCOPE.get()
    if scope is None:
        # Not a page generation (for example a connection probe): no page can own this request,
        # and collecting it would let an unrelated later drain attribute it wrongly.
        return
    ended_at = now_iso()
    record = {
        "provider": provider,
        "requested_model": requested_model,
        "actual_model": actual_model,
        "provider_outcome": provider_outcome,
        "request_duration_ms": _elapsed_ms(started_perf),
        "request_started_at": started_at,
        "request_ended_at": ended_at,
        "usage_status": PROVIDER_USAGE_REPORTED if usage is not None else PROVIDER_USAGE_UNAVAILABLE,
        "usage": usage,
        "usage_contract": usage_contract,
        "usage_unavailable_reason": usage_unavailable_reason,
        "failure_reason": failure_reason,
        "http_status": http_status,
        "key_index": key_index,
        "project_name": scope.get("project_name"),
        "slide_id": scope.get("slide_id"),
        "generation_run_id": scope.get("run_id"),
    }
    _PROVIDER_REQUEST_ATTEMPTS.set((*_PROVIDER_REQUEST_ATTEMPTS.get(()), record))

def _record_provider_request_postprocess(**segments: int) -> None:
    scope = _PROVIDER_REQUEST_SCOPE.get()
    if not scope:
        return
    records = list(_PROVIDER_REQUEST_POSTPROCESS.get(()))
    for index, item in enumerate(records):
        if (
            item.get("project_name") == scope.get("project_name")
            and item.get("slide_id") == scope.get("slide_id")
            and item.get("generation_run_id") == scope.get("run_id")
        ):
            merged = dict(item)
            for key, value in segments.items():
                merged[key] = int(merged.get(key, 0) or 0) + int(value)
            merged["duration_ms"] = sum(
                int(value) for key, value in merged.items() if key != "duration_ms" and key.endswith("_ms")
            )
            records[index] = merged
            break
    else:
        entry = {
            "project_name": scope.get("project_name"),
            "slide_id": scope.get("slide_id"),
            "generation_run_id": scope.get("run_id"),
            **segments,
        }
        entry["duration_ms"] = sum(int(value) for value in segments.values())
        records.append(entry)
    _PROVIDER_REQUEST_POSTPROCESS.set(tuple(records))

def _provider_request_failure_reason(exc: BaseException, *, http_status: int | None = None) -> str:
    # The request layer already classifies provider failures by an "HTTP <code>" prefix; str(HTTPError)
    # does not carry the status, so the code is re-attached before mapping to an existing reason code.
    message = f"HTTP {http_status}: {exc}" if http_status is not None else str(exc)
    return (
        _auto_generation_failure_reason(message)
        or generation_busy_reason(message)
        or generation_permission_reason(message)
        or "provider_request_failed"
    )

def last_generation_trace() -> list[dict]:
    return sanitize_generation_trace([dict(item) for item in _GENERATION_TRACE.get(())])

def _trace_has_limit_for_provider(provider: str) -> bool:
    return any(
        isinstance(item, dict)
        and item.get("provider") == provider
        and item.get("event") == "limit_cooldown_recorded"
        for item in _GENERATION_TRACE.get(())
    )

def local_generation_now() -> datetime:
    return datetime.now()

def reset_generation_limit_state() -> None:
    _GENERATION_LIMIT_STATE.clear()

def clear_generation_limit_for_config(config: GenerationConfig) -> None:
    """Drop cooldown entries for this config's keys so a manual connection probe always issues a fresh request."""
    keys = config.effective_api_keys() or ("",)
    for key_index, _key in enumerate(keys, start=1):
        _GENERATION_LIMIT_STATE.pop((config.provider, key_index), None)

def generation_limit_reason(error: BaseException | str) -> str:
    folded = str(error or "").lower()
    if any(token in folded for token in ("resource_exhausted", "quota", "insufficient_quota")):
        return "quota"
    if any(token in folded for token in ("http 429", "rate limit", "rate-limits", "too many requests")):
        return "rate_limit"
    return ""

def generation_permission_reason(error: BaseException | str) -> str:
    folded = str(error or "").lower()
    if "http 403" in folded or "permission_denied" in folded or "denied access" in folded or "forbidden" in folded:
        return "provider_permission_denied"
    return ""

def generation_busy_reason(error: BaseException | str) -> str:
    folded = str(error or "").lower()
    if any(
        token in folded
        for token in (
            "http 500",
            "http 502",
            "http 503",
            "http 504",
            "unavailable",
            "temporarily unavailable",
            "high demand",
            "模型服务临时繁忙",
            "妯″瀷鏈嶅姟涓存椂绻佸繖",
        )
    ):
        return "provider_busy"
    return ""

def generation_fallback_reason(error: BaseException | str) -> str:
    return generation_limit_reason(error)

def is_quota_or_rate_limit_error(error: BaseException | str) -> bool:
    return bool(generation_limit_reason(error))

def _next_local_midnight(now: datetime) -> datetime:
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

def _limit_reset_at(provider: str, reason: str, now: datetime) -> datetime:
    if provider == "google" and reason == "quota":
        return _next_local_midnight(now)
    if reason == "quota":
        return now + timedelta(minutes=15)
    return now + timedelta(minutes=5)

def _prune_generation_limit_state(now: datetime | None = None) -> None:
    current = now or local_generation_now()
    expired = [key for key, reset_at in _GENERATION_LIMIT_STATE.items() if reset_at <= current]
    for key in expired:
        _GENERATION_LIMIT_STATE.pop(key, None)

def _record_generation_limit(
    provider: str,
    key_index: int,
    reason: str,
    *,
    now: datetime | None = None,
    trace_event: Callable[..., None] | None = None,
) -> None:
    if not reason:
        return
    now = now or local_generation_now()
    reset_at = _limit_reset_at(provider, reason, now)
    _GENERATION_LIMIT_STATE[(provider, int(key_index or 1))] = reset_at
    (trace_event or _trace_generation_event)(
        event="limit_cooldown_recorded",
        provider=provider,
        key_index=int(key_index or 1),
        reason=reason,
        reset_at=reset_at.isoformat(timespec="seconds"),
    )

def _record_config_limit(
    config: GenerationConfig,
    reason: str,
    *,
    clock: Callable[[], datetime] | None = None,
    trace_event: Callable[..., None] | None = None,
) -> None:
    clock = clock or local_generation_now
    keys = config.effective_api_keys() or ("",)
    for key_index, _key in enumerate(keys, start=1):
        _record_generation_limit(config.provider, key_index, reason, now=clock(), trace_event=trace_event)

def _available_config_key_indexes(
    config: GenerationConfig, *, now: datetime | None = None, bypass_cooldown: bool = False
) -> list[int]:
    keys = config.effective_api_keys()
    if bypass_cooldown:
        return list(range(1, len(keys) + 1))
    _prune_generation_limit_state(now)
    return [
        key_index
        for key_index, _key in enumerate(keys, start=1)
        if (config.provider, key_index) not in _GENERATION_LIMIT_STATE
    ]

def _has_available_config_key(config: GenerationConfig, *, now: datetime | None = None) -> bool:
    return bool(config.effective_api_keys()) and bool(_available_config_key_indexes(config, now=now))

def user_facing_generation_error(error: BaseException | str) -> str:
    message = str(error or "").strip()
    if isinstance(error, ConfigMismatchError) or "模型配置不一致" in message:
        return sanitize_generation_error_message(message)
    if generation_permission_reason(message):
        return "模型权限不可用。当前模型服务拒绝访问，请检查模型配置后再重试。"
    if is_quota_or_rate_limit_error(message):
        return GEMINI_QUOTA_EXHAUSTED_MESSAGE
    folded = message.lower()
    if "not valid xml" in folded or "did not contain a complete svg" in folded:
        return "本页生成内容格式异常，请重新生成本页。"
    if (
        "urlopen error" in folded
        or "unexpected_eof" in folded
        or "ssl:" in folded
        or "timed out" in folded
        or "connection reset" in folded
        or "connection aborted" in folded
        or "http 500" in folded
        or "http 502" in folded
        or "http 503" in folded
        or "http 504" in folded
        or "unavailable" in folded
        or "high demand" in folded
    ):
        return "模型服务临时繁忙，请稍后重新生成本页。"
    return sanitize_generation_error_message(message) or "自动生成失败，请稍后重试。"

def _auto_generation_retry_reason(error: BaseException | str) -> str:
    folded = str(error or "").lower()
    if generation_busy_reason(error):
        return "provider_busy"
    if "not valid xml" in folded or "did not contain a complete svg" in folded:
        return "svg_parse_error"
    return ""

def _auto_generation_failure_reason(error: BaseException | str) -> str:
    permission_reason = generation_permission_reason(error)
    if permission_reason:
        return permission_reason
    limit_reason = generation_limit_reason(error)
    if limit_reason == "quota":
        return "provider_quota"
    if limit_reason == "rate_limit":
        return "provider_rate_limit"
    return _auto_generation_retry_reason(error) or generation_fallback_reason(error)

def _validate_attempt_limits(
    max_attempts_per_key: int,
    max_total_attempts: int | None,
) -> None:
    if isinstance(max_attempts_per_key, bool) or not isinstance(max_attempts_per_key, int):
        raise ValueError("max_attempts_per_key must be an integer")
    if max_attempts_per_key <= 0:
        raise ValueError("max_attempts_per_key must be at least 1")
    if max_total_attempts is not None:
        if isinstance(max_total_attempts, bool) or not isinstance(max_total_attempts, int):
            raise ValueError("max_total_attempts must be an integer or None")
        if max_total_attempts <= 0:
            raise ValueError("max_total_attempts must be at least 1")


def _litellm_transport_enabled() -> bool:
    # Opt in with 1 after cold-start validation; 0 keeps the legacy urllib rollback path.
    return str(os.environ.get("WORKBENCH_LITELLM_TRANSPORT", "0")).strip().lower() not in {
        "0", "false", "no", "off"
    }


def _safe_provider_detail(value: str) -> str:
    text = re.sub(r"(data:image/[^;,]+;base64,)[A-Za-z0-9+/=]+", r"\1[redacted]", value, flags=re.I)
    return re.sub(r'("data"\s*:\s*")[A-Za-z0-9+/=]{128,}("?)', r"\1[redacted]\2", text, flags=re.I)


def supports_visual_input(config: GenerationConfig) -> bool:
    if config.provider == "google" and str(config.model or "").lower().startswith("gemini-"):
        return True
    return config.provider in {"xiaomi", "siliconflow", "deepseek", "openai_compatible"} and config.supports_vision is True


def call_visual_generate(
    prompt: str,
    config: GenerationConfig,
    image_bytes: bytes,
    mime_type: str,
    *,
    timeout: int = 180,
) -> str:
    if not supports_visual_input(config):
        raise ValueError("当前所选模型连接未声明或验证支持图片解析，请在模型设置中选择视觉模型。")
    if mime_type not in {"image/png", "image/jpeg", "image/webp"} or not image_bytes:
        raise ValueError("视觉请求需要有效的 PNG、JPEG 或 WebP 图片。")
    if len(image_bytes) > 20 * 1024 * 1024:
        raise ValueError("待分析图片超过模型请求上限 20 MiB。")
    image = (mime_type, image_bytes)
    if config.provider == "google":
        return call_gemini_generate(
            prompt, config, timeout=timeout, max_attempts_per_key=1, max_total_attempts=1, image=image,
            response_mime_type="application/json",
        )
    return call_openai_compatible_generate(
        prompt, config, timeout=timeout, max_attempts_per_key=1, max_total_attempts=1, image=image
    )

def call_gemini_generate(
    prompt: str,
    config: GenerationConfig,
    timeout: int = 90,
    max_attempts_per_key: int = 3,
    max_total_attempts: int | None = None,
    *,
    trace_event: Callable[..., None] | None = None,
    clock: Callable[[], datetime] | None = None,
    record_cooldown: bool = True,
    bypass_cooldown: bool = False,
    image: tuple[str, bytes] | None = None,
    allow_redirects: bool = False,
    response_mime_type: str | None = None,
) -> str:
    if allow_redirects:
        raise ValueError("Provider redirects are disabled to prevent credential forwarding.")
    trace_event = trace_event or _trace_generation_event
    clock = clock or local_generation_now
    _validate_attempt_limits(max_attempts_per_key, max_total_attempts)
    if not config.configured():
        raise ValueError("Google API key is not configured. Set GEMINI_API_KEY or configure api_key_env in workbench/settings.local.json.")
    generation_params = {"temperature": 0.45, "maxOutputTokens": 32768}
    if response_mime_type:
        generation_params["responseMimeType"] = response_mime_type
    prompt_sha256 = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    parts: list[dict] = [{"text": prompt}]
    if image is not None:
        mime_type, image_bytes = image
        if mime_type not in {"image/png", "image/jpeg", "image/webp"} or not image_bytes:
            raise ValueError("Visual request requires a supported image and MIME type.")
        parts.append({"inlineData": {"mimeType": mime_type, "data": base64.b64encode(image_bytes).decode("ascii")}})
    request_body = json.dumps(
        {"contents": [{"parts": parts}], "generationConfig": generation_params}
    ).encode("utf-8")
    payload = None
    last_limit_error = ""
    total_attempts = 0
    keys = config.effective_api_keys()
    available_key_indexes = _available_config_key_indexes(config, now=clock(), bypass_cooldown=bypass_cooldown)
    if not available_key_indexes:
        raise RuntimeError("Gemini request skipped because all Google keys are cooling down after quota/rate limits.")
    for key_index in available_key_indexes:
        api_key = keys[key_index - 1]
        for attempt in range(1, max_attempts_per_key + 1):
            if max_total_attempts is not None and total_attempts >= max_total_attempts:
                break
            total_attempts += 1
            trace_event(
                event="request",
                provider="google",
                model=config.model,
                key_index=key_index,
                key_count=len(keys),
                attempt=attempt,
                params=generation_params,
                prompt_sha256=prompt_sha256,
            )
            request_started_perf = time.perf_counter()
            request_started_at = now_iso()
            response_received = False
            attempt_recorded = False
            try:
                if _litellm_transport_enabled():
                    payload = llm_client.gemini_generate_content(
                        config.model,
                        api_key,
                        prompt,
                        timeout=timeout,
                        temperature=0.45,
                        max_output_tokens=32768,
                        image=image,
                            response_mime_type=response_mime_type,
                        allow_redirects=allow_redirects,
                    )
                    response_received = True
                else:
                    request = urllib.request.Request(
                        GEMINI_ENDPOINT.format(model=config.model),
                        data=request_body,
                        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                        method="POST",
                    )
                    with open_no_redirect(request, timeout=timeout) as response:
                        response_bytes = response.read()
                        response_received = True
                        response_body = response_bytes.decode("utf-8")
                    payload = json.loads(response_body)
                trace_event(
                    event="success",
                    provider="google",
                    model=config.model,
                    key_index=key_index,
                    key_count=len(keys),
                    attempt=attempt,
                    params=generation_params,
                    prompt_sha256=prompt_sha256,
                    actual_model=config.model,
                    actual_model_version=str(payload.get("modelVersion") or "unavailable"),
                )
                if isinstance(payload, dict):
                    usage, usage_contract, usage_unavailable_reason = _provider_usage_for_provider("google", payload)
                else:
                    usage, usage_contract, usage_unavailable_reason = (
                        None,
                        None,
                        USAGE_UNAVAILABLE_BODY_NOT_PARSABLE,
                    )
                _record_provider_request_attempt(
                    provider="google",
                    requested_model=config.model,
                    actual_model=str(payload.get("modelVersion") or "") or None if isinstance(payload, dict) else None,
                    provider_outcome=PROVIDER_OUTCOME_RESPONSE_RECEIVED,
                    started_perf=request_started_perf,
                    started_at=request_started_at,
                    usage=usage,
                    usage_contract=usage_contract,
                    usage_unavailable_reason=usage_unavailable_reason,
                    key_index=key_index,
                )
                attempt_recorded = True
                break
            except urllib.error.HTTPError as exc:
                detail = _safe_provider_detail(exc.read().decode("utf-8", errors="replace")[-1200:]) if exc.fp else ""
                _record_provider_request_attempt(
                    provider="google",
                    requested_model=config.model,
                    actual_model=None,
                    provider_outcome=PROVIDER_OUTCOME_REQUEST_FAILED,
                    started_perf=request_started_perf,
                    started_at=request_started_at,
                    usage_unavailable_reason=USAGE_UNAVAILABLE_NO_RESPONSE,
                    failure_reason=_provider_request_failure_reason(exc, http_status=int(exc.code)),
                    http_status=int(exc.code),
                    key_index=key_index,
                )
                attempt_recorded = True
                limit_reason = generation_limit_reason(f"HTTP {exc.code}: {detail}")
                if limit_reason:
                    last_limit_error = f"Gemini request failed with HTTP {exc.code}: {detail}"
                    if record_cooldown and not bypass_cooldown:
                        _record_generation_limit("google", key_index, limit_reason, now=clock(), trace_event=trace_event)
                    trace_event(
                        event="quota_or_rate_limit",
                        provider="google",
                        model=config.model,
                        key_index=key_index,
                        key_count=len(keys),
                        attempt=attempt,
                    )
                    break
                permission_reason = generation_permission_reason(f"HTTP {exc.code}: {detail}")
                if permission_reason:
                    last_limit_error = f"Gemini request failed with HTTP {exc.code}: {detail}"
                    if record_cooldown and not bypass_cooldown:
                        _record_generation_limit("google", key_index, permission_reason, now=clock(), trace_event=trace_event)
                    trace_event(
                        event="provider_permission_denied",
                        provider="google",
                        model=config.model,
                        key_index=key_index,
                        key_count=len(keys),
                        attempt=attempt,
                    )
                    break
                if (
                    exc.code in {500, 502, 503, 504}
                    and attempt < max_attempts_per_key
                    and (max_total_attempts is None or total_attempts < max_total_attempts)
                ):
                    time.sleep(attempt * 2)
                    continue
                raise RuntimeError(f"Gemini request failed with HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, http.client.RemoteDisconnected) as exc:
                _record_provider_request_attempt(
                    provider="google",
                    requested_model=config.model,
                    actual_model=None,
                    provider_outcome=PROVIDER_OUTCOME_REQUEST_FAILED,
                    started_perf=request_started_perf,
                    started_at=request_started_at,
                    usage_unavailable_reason=USAGE_UNAVAILABLE_NO_RESPONSE,
                    failure_reason=_provider_request_failure_reason(exc),
                    key_index=key_index,
                )
                attempt_recorded = True
                if (
                    attempt >= max_attempts_per_key
                    or (max_total_attempts is not None and total_attempts >= max_total_attempts)
                ):
                    raise RuntimeError(f"Gemini request failed after retries: {exc}") from exc
                time.sleep(attempt)
            finally:
                if not attempt_recorded:
                    # A dispatched request always leaves exactly one receipt, even when the response
                    # body could not be parsed or an unexpected error interrupted handling.
                    _record_provider_request_attempt(
                        provider="google",
                        requested_model=config.model,
                        actual_model=None,
                        provider_outcome=(
                            PROVIDER_OUTCOME_RESPONSE_RECEIVED if response_received else PROVIDER_OUTCOME_REQUEST_FAILED
                        ),
                        started_perf=request_started_perf,
                        started_at=request_started_at,
                        usage_unavailable_reason=(
                            USAGE_UNAVAILABLE_BODY_NOT_PARSABLE if response_received else USAGE_UNAVAILABLE_NO_RESPONSE
                        ),
                        failure_reason=None if response_received else "provider_request_failed",
                        key_index=key_index,
                    )
        if max_total_attempts is not None and total_attempts >= max_total_attempts:
            if last_limit_error:
                break
        if payload is not None:
            break
    if payload is None:
        if last_limit_error:
            raise RuntimeError(last_limit_error)
        raise RuntimeError("Gemini request failed without a response payload.")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        feedback = payload.get("promptFeedback") if isinstance(payload, dict) else None
        block_reason = feedback.get("blockReason") if isinstance(feedback, dict) else None
        if block_reason:
            raise RuntimeError(f"Gemini response was blocked: {block_reason}.")
        raise RuntimeError("Gemini response did not include candidate text.")
    candidate = candidates[0]
    parts = candidate.get("content", {}).get("parts", [])
    text = "\n".join(str(part.get("text") or "") for part in parts).strip()
    if not text:
        finish_reason = str(candidate.get("finishReason") or "")
        if finish_reason in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}:
            raise RuntimeError(f"Gemini response was refused: {finish_reason}.")
        raise RuntimeError("Gemini response did not include text content.")
    return text

def openai_compatible_base_url(config: GenerationConfig) -> str:
    if config.provider == "deepseek":
        default_base = DEFAULT_DEEPSEEK_BASE_URL
    elif config.provider == "xiaomi":
        default_base = DEFAULT_XIAOMI_BASE_URL
    else:
        default_base = DEFAULT_SILICONFLOW_BASE_URL
    base_url = (config.base_url or default_base).rstrip("/")
    return base_url


def openai_compatible_chat_endpoint(config: GenerationConfig) -> str:
    return f"{openai_compatible_base_url(config)}/chat/completions"

def provider_display_label(provider: str) -> str:
    if provider == "deepseek":
        return "DeepSeek"
    if provider == "xiaomi":
        return "Xiaomi"
    if provider == "siliconflow":
        return "SiliconFlow"
    if provider == "openai_compatible":
        return "OpenAI compatible"
    return "Google"

def call_openai_compatible_generate(
    prompt: str,
    config: GenerationConfig,
    timeout: int = 90,
    max_attempts_per_key: int = 3,
    max_total_attempts: int | None = None,
    disable_thinking: bool = False,
    *,
    trace_event: Callable[..., None] | None = None,
    clock: Callable[[], datetime] | None = None,
    record_cooldown: bool = True,
    bypass_cooldown: bool = False,
    image: tuple[str, bytes] | None = None,
    allow_redirects: bool = False,
) -> str:
    if allow_redirects:
        raise ValueError("Provider redirects are disabled to prevent credential forwarding.")
    trace_event = trace_event or _trace_generation_event
    clock = clock or local_generation_now
    _validate_attempt_limits(max_attempts_per_key, max_total_attempts)
    provider_label = provider_display_label(config.provider)
    if not config.configured():
        raise ValueError(f"{provider_label} API key is not configured. Set env var or configure {config.provider}_api_key_env in workbench/settings.local.json.")
    available_key_indexes = _available_config_key_indexes(config, now=clock(), bypass_cooldown=bypass_cooldown)
    if not available_key_indexes:
        raise RuntimeError(f"{provider_label} request skipped because the configured key is cooling down after quota/rate limits.")
    message_content: str | list[dict] = prompt
    if image is not None:
        mime_type, image_bytes = image
        if mime_type not in {"image/png", "image/jpeg", "image/webp"} or not image_bytes:
            raise ValueError("Visual request requires a supported image and MIME type.")
        data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
        message_content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]
    request_payload = {
        "model": config.model,
        "messages": [{"role": "user", "content": message_content}],
        "temperature": 0.45,
        "max_tokens": 32768,
        "stream": False,
    }
    if disable_thinking and config.provider == "deepseek":
        request_payload["thinking"] = {"type": "disabled"}
    prompt_sha256 = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    generation_params = {
        key: value for key, value in request_payload.items() if key not in {"model", "messages"}
    }
    request_body = json.dumps(request_payload).encode("utf-8")
    payload = None
    last_limit_error = ""
    total_attempts = 0
    keys = config.effective_api_keys()
    for key_index in available_key_indexes:
        api_key = keys[key_index - 1]
        for attempt in range(1, max_attempts_per_key + 1):
            if max_total_attempts is not None and total_attempts >= max_total_attempts:
                break
            total_attempts += 1
            trace_event(
                event="request",
                provider=config.provider,
                model=config.model,
                key_index=key_index,
                key_count=len(keys),
                attempt=attempt,
                params=generation_params,
                prompt_sha256=prompt_sha256,
            )
            request_started_perf = time.perf_counter()
            request_started_at = now_iso()
            response_received = False
            attempt_recorded = False
            try:
                if _litellm_transport_enabled():
                    extra_body = {"thinking": {"type": "disabled"}} if disable_thinking and config.provider == "deepseek" else None
                    payload = llm_client.chat_completion(
                        provider=config.provider,
                        model=config.model,
                        api_key=api_key,
                        api_base=openai_compatible_base_url(config),
                        prompt=prompt,
                        timeout=timeout,
                        temperature=0.45,
                        max_tokens=32768,
                        image=image,
                        extra_body=extra_body,
                        allow_redirects=allow_redirects,
                    )
                    response_received = True
                else:
                    request = urllib.request.Request(
                        openai_compatible_chat_endpoint(config),
                        data=request_body,
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
                        method="POST",
                    )
                    with open_no_redirect(request, timeout=timeout) as response:
                        response_bytes = response.read()
                        response_received = True
                        response_body = response_bytes.decode("utf-8")
                    payload = json.loads(response_body)
                trace_event(
                    event="success",
                    provider=config.provider,
                    model=config.model,
                    key_index=key_index,
                    key_count=len(keys),
                    attempt=attempt,
                    params=generation_params,
                    actual_model=str(payload.get("model") or config.model) if isinstance(payload, dict) else config.model,
                    actual_model_version=str(payload.get("model") or "unavailable") if isinstance(payload, dict) else "unavailable",
                    prompt_sha256=prompt_sha256,
                )
                if isinstance(payload, dict):
                    usage, usage_contract, usage_unavailable_reason = _provider_usage_for_provider(
                        config.provider, payload
                    )
                else:
                    usage, usage_contract, usage_unavailable_reason = (
                        None,
                        None,
                        USAGE_UNAVAILABLE_BODY_NOT_PARSABLE,
                    )
                _record_provider_request_attempt(
                    provider=config.provider,
                    requested_model=config.model,
                    actual_model=(str(payload.get("model") or "") or None) if isinstance(payload, dict) else None,
                    provider_outcome=PROVIDER_OUTCOME_RESPONSE_RECEIVED,
                    started_perf=request_started_perf,
                    started_at=request_started_at,
                    usage=usage,
                    usage_contract=usage_contract,
                    usage_unavailable_reason=usage_unavailable_reason,
                    key_index=key_index,
                )
                attempt_recorded = True
                break
            except urllib.error.HTTPError as exc:
                detail = _safe_provider_detail(exc.read().decode("utf-8", errors="replace")[-1200:])
                _record_provider_request_attempt(
                    provider=config.provider,
                    requested_model=config.model,
                    actual_model=None,
                    provider_outcome=PROVIDER_OUTCOME_REQUEST_FAILED,
                    started_perf=request_started_perf,
                    started_at=request_started_at,
                    usage_unavailable_reason=USAGE_UNAVAILABLE_NO_RESPONSE,
                    failure_reason=_provider_request_failure_reason(exc, http_status=int(exc.code)),
                    http_status=int(exc.code),
                    key_index=key_index,
                )
                attempt_recorded = True
                limit_reason = generation_limit_reason(f"HTTP {exc.code}: {detail}")
                if limit_reason:
                    last_limit_error = f"{provider_label} request failed with HTTP {exc.code}: {detail}"
                    if record_cooldown and not bypass_cooldown:
                        _record_generation_limit(config.provider, key_index, limit_reason, now=clock(), trace_event=trace_event)
                    trace_event(
                        event="quota_or_rate_limit",
                        provider=config.provider,
                        model=config.model,
                        key_index=key_index,
                        key_count=len(keys),
                        attempt=attempt,
                    )
                    break
                permission_reason = generation_permission_reason(f"HTTP {exc.code}: {detail}")
                if permission_reason:
                    last_limit_error = f"{provider_label} request failed with HTTP {exc.code}: {detail}"
                    if record_cooldown and not bypass_cooldown:
                        _record_generation_limit(config.provider, key_index, permission_reason, now=clock(), trace_event=trace_event)
                    trace_event(
                        event="provider_permission_denied",
                        provider=config.provider,
                        model=config.model,
                        key_index=key_index,
                        key_count=len(keys),
                        attempt=attempt,
                    )
                    break
                if (
                    exc.code in {500, 502, 503, 504}
                    and attempt < max_attempts_per_key
                    and (max_total_attempts is None or total_attempts < max_total_attempts)
                ):
                    time.sleep(attempt * 2)
                    continue
                raise RuntimeError(f"{provider_label} request failed with HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, http.client.RemoteDisconnected) as exc:
                _record_provider_request_attempt(
                    provider=config.provider,
                    requested_model=config.model,
                    actual_model=None,
                    provider_outcome=PROVIDER_OUTCOME_REQUEST_FAILED,
                    started_perf=request_started_perf,
                    started_at=request_started_at,
                    usage_unavailable_reason=USAGE_UNAVAILABLE_NO_RESPONSE,
                    failure_reason=_provider_request_failure_reason(exc),
                    key_index=key_index,
                )
                attempt_recorded = True
                if (
                    attempt >= max_attempts_per_key
                    or (max_total_attempts is not None and total_attempts >= max_total_attempts)
                ):
                    raise RuntimeError(f"{provider_label} request failed after retries: {exc}") from exc
                time.sleep(attempt)
            finally:
                if not attempt_recorded:
                    _record_provider_request_attempt(
                        provider=config.provider,
                        requested_model=config.model,
                        actual_model=None,
                        provider_outcome=(
                            PROVIDER_OUTCOME_RESPONSE_RECEIVED if response_received else PROVIDER_OUTCOME_REQUEST_FAILED
                        ),
                        started_perf=request_started_perf,
                        started_at=request_started_at,
                        usage_unavailable_reason=(
                            USAGE_UNAVAILABLE_BODY_NOT_PARSABLE if response_received else USAGE_UNAVAILABLE_NO_RESPONSE
                        ),
                        failure_reason=None if response_received else "provider_request_failed",
                        key_index=key_index,
                    )
        if max_total_attempts is not None and total_attempts >= max_total_attempts:
            if last_limit_error:
                break
        if payload is not None:
            break
    if payload is None:
        if last_limit_error:
            raise RuntimeError(last_limit_error)
        raise RuntimeError(f"{provider_label} request failed without a response payload.")
    choices = payload.get("choices") if isinstance(payload, dict) else []
    if not choices:
        raise RuntimeError(f"{provider_label} response did not include choices.")
    message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
    text = str(message.get("content") or choices[0].get("text") or "").strip()
    if not text:
        raise RuntimeError(f"{provider_label} response did not include text content.")
    return text

PROVIDER_ATTEMPT_EVENT_TYPE = "slide_generate_attempt"

PROVIDER_POSTPROCESS_EVENT_TYPE = "slide_generate_postprocess"

PROVIDER_ATTEMPT_PAYLOAD_KEYS = (
    "provider",
    "requested_model",
    "actual_model",
    "provider_outcome",
    "usage_status",
    "usage",
    "usage_contract",
    "usage_unavailable_reason",
    "failure_reason",
    "http_status",
    "key_index",
    "generation_run_id",
)

PROVIDER_POSTPROCESS_SEGMENT_KEYS = ("extract_svg_ms", "write_svg_ms")

def shape_provider_request_events(
    project_name: str,
    slide_id: int,
    generation_request_id: int | str,
    records: dict,
    *,
    first_attempt_seq: int = 1,
) -> list[dict]:
    """Build page-event rows for the provider requests this page generation actually issued.

    Only requests stamped for this project and slide are shaped, so a batch drain can be split
    across slides without inventing an association. Durations stay None when unmeasured instead of
    becoming zero.
    """
    target_slide_id = int(slide_id)
    events: list[dict] = []
    seq = int(first_attempt_seq)
    for attempt in list(records.get("attempts") or []):
        if not isinstance(attempt, dict):
            continue
        if attempt.get("project_name") != project_name or attempt.get("slide_id") != target_slide_id:
            continue
        payload = {key: attempt.get(key) for key in PROVIDER_ATTEMPT_PAYLOAD_KEYS}
        payload["generation_request_id"] = generation_request_id
        payload["attempt_id"] = f"{generation_request_id}:{seq}"
        duration_ms = attempt.get("request_duration_ms")
        seq += 1
        events.append(
            {
                "event_type": PROVIDER_ATTEMPT_EVENT_TYPE,
                "phase": "generation",
                "status": "ok" if attempt.get("provider_outcome") == "response_received" else "error",
                "started_at": str(attempt.get("request_started_at") or ""),
                "ended_at": str(attempt.get("request_ended_at") or ""),
                "duration_ms": duration_ms if isinstance(duration_ms, int) and not isinstance(duration_ms, bool) else None,
                "payload": payload,
            }
        )
    for segment in list(records.get("postprocess") or []):
        if not isinstance(segment, dict):
            continue
        if segment.get("project_name") != project_name or segment.get("slide_id") != target_slide_id:
            continue
        measured = {key: int(segment[key]) for key in PROVIDER_POSTPROCESS_SEGMENT_KEYS if key in segment}
        duration_ms = segment.get("duration_ms")
        events.append(
            {
                "event_type": PROVIDER_POSTPROCESS_EVENT_TYPE,
                "phase": "generation",
                "status": "",
                "started_at": "",
                "ended_at": "",
                "duration_ms": duration_ms if isinstance(duration_ms, int) and not isinstance(duration_ms, bool) else None,
                "payload": {
                    "generation_request_id": generation_request_id,
                    "generation_run_id": segment.get("generation_run_id"),
                    "segments": measured,
                },
            }
        )
    return events
