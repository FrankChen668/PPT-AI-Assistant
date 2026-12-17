from __future__ import annotations

import io
import json
import re
import base64
import urllib.error
import urllib.request
from typing import Any

from workbench.generation_settings import GEMINI_ENDPOINT
from workbench.http_transport import open_no_redirect

_LITELLM = None


def _litellm_module():
    global _LITELLM
    if _LITELLM is None:
        try:
            import litellm
        except ImportError as exc:
            raise RuntimeError("LiteLLM is not installed; install the pinned Workbench SDK dependencies.") from exc
        litellm.suppress_debug_info = True
        litellm.telemetry = False
        litellm.set_verbose = False
        litellm.verbose = False
        for name in ("callbacks", "input_callback", "success_callback", "failure_callback", "service_callback"):
            setattr(litellm, name, [])
        _LITELLM = litellm
    return _LITELLM


def _field(value: Any, name: str, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def _safe_error(exc: BaseException, api_key: str, prompt: str) -> str:
    message = str(exc or "")
    for secret in (str(api_key or ""), str(prompt or "")):
        if secret:
            message = message.replace(secret, "[redacted]")
    message = re.sub(r"Bearer\s+[^\s,;]+", "Bearer [redacted]", message, flags=re.I)
    message = re.sub(r"([?&](?:api_key|key|token|access_token)=)[^&\s]+", r"\1[redacted]", message, flags=re.I)
    message = re.sub(r"(data:image/[^;,]+;base64,)[A-Za-z0-9+/=]+", r"\1[redacted]", message, flags=re.I)
    message = re.sub(r'("(?:data|image_url)"\s*:\s*")[A-Za-z0-9+/=]{256,}("?)', r"\1[redacted]\2", message, flags=re.I)
    return re.sub(r"\s+", " ", message).strip()[:900]


def _raise_transport_error(exc: BaseException, *, endpoint: str, api_key: str, prompt: str) -> None:
    status = getattr(exc, "status_code", None)
    response = getattr(exc, "response", None)
    if status is None:
        status = getattr(response, "status_code", None)
    message = _safe_error(exc, api_key, prompt) or type(exc).__name__
    if isinstance(status, int) and 100 <= status <= 599:
        body = json.dumps({"error": {"message": message}}, ensure_ascii=False).encode("utf-8")
        raise urllib.error.HTTPError(endpoint, status, message, getattr(response, "headers", None), io.BytesIO(body)) from exc
    if "timeout" in type(exc).__name__.lower() or "connection" in type(exc).__name__.lower():
        raise urllib.error.URLError(TimeoutError(message) if "timeout" in type(exc).__name__.lower() else message) from exc
    raise RuntimeError(message) from exc


def gemini_generate_content(
    model: str, api_key: str, prompt: str, *, timeout: int, temperature: float, max_output_tokens: int,
    image: tuple[str, bytes] | None = None, allow_redirects: bool = False, response_mime_type: str | None = None,
) -> dict:
    """Keep Gemini's native generateContent contract; LiteLLM's chat mapping changes its response semantics."""
    if allow_redirects:
        raise ValueError("Provider redirects are disabled to prevent credential forwarding.")
    endpoint = GEMINI_ENDPOINT.format(model=model)
    parts: list[dict[str, Any]] = [{"text": prompt}]
    if image is not None:
        mime_type, image_bytes = image
        if mime_type not in {"image/png", "image/jpeg", "image/webp"} or not image_bytes:
            raise ValueError("Visual request requires a supported image and MIME type.")
        parts.append({"inlineData": {"mimeType": mime_type, "data": base64.b64encode(image_bytes).decode("ascii")}})
    generation_config: dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_output_tokens}
    if response_mime_type:
        generation_config["responseMimeType"] = response_mime_type
    body = json.dumps({"contents": [{"parts": parts}], "generationConfig": generation_config}).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    with open_no_redirect(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("Gemini returned a non-object generateContent response.")
    return payload


def chat_completion(
    *,
    provider: str,
    model: str,
    api_key: str,
    api_base: str,
    prompt: str,
    timeout: int,
    temperature: float,
    max_tokens: int,
    image: tuple[str, bytes] | None = None,
    extra_body: dict | None = None,
    allow_redirects: bool = False,
) -> dict:
    """Use LiteLLM's OpenAI-compatible transport while preserving the configured endpoint and model id."""
    if allow_redirects:
        raise ValueError("Provider redirects are disabled to prevent credential forwarding.")
    litellm = _litellm_module()
    from httpx import Client as HTTPXClient
    from openai import OpenAI

    http_client = HTTPXClient(follow_redirects=False)
    openai_client = OpenAI(
        api_key=api_key,
        base_url=api_base,
        timeout=timeout,
        max_retries=0,
        http_client=http_client,
    )
    message_content: str | list[dict[str, Any]] = prompt
    if image is not None:
        mime_type, image_bytes = image
        if mime_type not in {"image/png", "image/jpeg", "image/webp"} or not image_bytes:
            raise ValueError("Visual request requires a supported image and MIME type.")
        data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
        message_content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]
    kwargs = {
        "model": model,
        "custom_llm_provider": "openai",
        "api_key": api_key,
        "api_base": api_base,
        "messages": [{"role": "user", "content": message_content}],
        "timeout": timeout,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        "num_retries": 0,
        "max_retries": 0,
        "client": openai_client,
    }
    if extra_body:
        kwargs["extra_body"] = extra_body
    try:
        response = litellm.completion(**kwargs)
    except Exception as exc:  # noqa: BLE001 - normalize SDK errors to provider_runtime's existing classes
        safe_prompt = prompt
        _raise_transport_error(exc, endpoint=f"{api_base.rstrip('/')}/chat/completions", api_key=api_key, prompt=safe_prompt)
    finally:
        openai_client.close()
    choices = _field(response, "choices", []) or []
    normalized_choices = []
    for choice in choices:
        message = _field(choice, "message", {}) or {}
        normalized_message = {"content": _field(message, "content")}
        for field in ("reasoning_content", "reasoning", "refusal"):
            value = _field(message, field)
            if value is not None:
                normalized_message[field] = value
        normalized_choices.append({"message": normalized_message, "finish_reason": _field(choice, "finish_reason")})
    raw_usage = _field(response, "usage")
    usage = None
    if raw_usage is not None:
        usage = {
            "prompt_tokens": _field(raw_usage, "prompt_tokens"),
            "completion_tokens": _field(raw_usage, "completion_tokens"),
            "total_tokens": _field(raw_usage, "total_tokens"),
        }
    return {"model": str(_field(response, "model", "") or model), "choices": normalized_choices, "usage": usage}
