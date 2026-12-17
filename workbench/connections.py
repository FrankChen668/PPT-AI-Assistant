from __future__ import annotations

import http.client
import json
import os
import re
import tempfile
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from workbench.http_transport import open_no_redirect

from workbench.generation_settings import (
    DEFAULT_DEEPSEEK_BASE_URL,
    DEFAULT_DEEPSEEK_MODEL,
    DEFAULT_GOOGLE_MODEL,
    DEFAULT_SETTINGS_PATH,
    DEFAULT_SILICONFLOW_BASE_URL,
    DEFAULT_SILICONFLOW_MODEL,
    DEFAULT_XIAOMI_BASE_URL,
    DEFAULT_XIAOMI_MODEL,
    PROVIDER_PRIMARY_ENV,
    _normalize_env_var_name,
    _read_local_settings,
    default_model_for_provider,
    generation_model_presets,
)

DEFAULT_CONNECTIONS_PATH = Path(__file__).resolve().parent / "connections.local.json"
CONNECTIONS_FILE_VERSION = 1
KNOWN_CONNECTION_PROVIDERS = ("google", "xiaomi", "siliconflow", "deepseek", "openai_compatible")
GOOGLE_MODELS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"
CONNECTION_TEST_TIMEOUT_SECONDS = 10
CONNECTION_GENERATION_PROBE_TIMEOUT_SECONDS = 30
CONNECTION_ERROR_LIMIT = 500
_CONNECTIONS_LOCK = threading.RLock()
MISSING_KEY_MESSAGE = "未配置 API 密钥：环境变量引用 {env} 未配置或为空，系统凭据库中也没有该连接密钥。"
CONNECTION_SECRET_PATTERNS = (
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.I),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{8,}\b"),
    re.compile(r"([?&](?:api_key|key|token|access_token)=)[^&\s]+", re.I),
)

__all__ = [
    "DEFAULT_CONNECTIONS_PATH",
    "KNOWN_CONNECTION_PROVIDERS",
    "create_connection",
    "delete_connection",
    "list_connection_models",
    "list_connections",
    "probe_unsaved_connection",
    "provider_presets",
    "seed_connection_from_settings",
    "test_connection",
    "update_connection",
]


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read_connections_file(path: Path) -> dict:
    with _CONNECTIONS_LOCK:
        if not path.exists():
            return {"version": CONNECTIONS_FILE_VERSION, "connections": []}
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        records = payload.get("connections")
        if not isinstance(records, list):
            records = []
        data = {"version": CONNECTIONS_FILE_VERSION, "connections": [item for item in records if isinstance(item, dict)]}
        if payload.get("seeded_from_settings"):
            data["seeded_from_settings"] = True
        return data


def _write_connections_file(path: Path, payload: dict) -> None:
    import copy

    with _CONNECTIONS_LOCK:
        persisted = copy.deepcopy(payload)
        for record in persisted.get("connections", []):
            record.pop("api_key", None)
            record.pop("api_keys", None)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, prefix=".connections-", suffix=".tmp", delete=False
            ) as stream:
                temp_path = Path(stream.name)
                stream.write(json.dumps(persisted, ensure_ascii=False, indent=2) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)


def _derived_env_name(connection_id: str) -> str:
    suffix = re.sub(r"[^A-Za-z0-9]", "", str(connection_id).removeprefix("conn-")).upper()
    return f"WORKBENCH_CONNECTION_{suffix}_API_KEY"


def _connection_api_key(record: dict) -> str:
    env_name = str(record.get("api_key_env") or "").strip()
    if env_name:
        from workbench.secret_store import _ENV_NAME_RE

        if not _ENV_NAME_RE.fullmatch(env_name):
            raise ValueError("api_key_env must be a valid environment variable name.")
        secret = str(os.environ.get(env_name) or "").strip()
        if secret:
            return secret
    if record.get("api_key_storage") != "keyring":
        return ""
    from workbench.secret_store import SecretStoreError, get_secret

    try:
        return get_secret(_connection_secret_slot(record)) or ""
    except SecretStoreError as exc:
        raise ValueError(str(exc)) from exc


def _connection_secret_slot(record: dict) -> str:
    connection_id = str(record.get("id") or "").strip()
    slot = str(record.get("secret_slot") or connection_id).strip()
    if slot != connection_id and not re.fullmatch(rf"{re.escape(connection_id)}:v[1-9][0-9]*", slot):
        raise ValueError("secret_slot must belong to its connection_id.")
    return slot


def _next_secret_slot(record: dict) -> str:
    connection_id = str(record.get("id") or "").strip()
    if not connection_id:
        raise ValueError("A stable connection_id is required for credential storage.")
    current = _connection_secret_slot(record)
    match = re.fullmatch(rf"{re.escape(connection_id)}:v([1-9][0-9]*)", current)
    revision = int(match.group(1)) + 1 if match else 1
    return f"{connection_id}:v{revision}"


def _connection_snapshot(path: Path | None, connection_id: str) -> tuple[dict, str]:
    import copy

    with _CONNECTIONS_LOCK:
        record = copy.deepcopy(_find_connection(_read_connections_file(path or DEFAULT_CONNECTIONS_PATH), connection_id))
        return record, _connection_api_key(record)


def _default_connection_snapshot(path: Path | None) -> tuple[dict, str] | None:
    import copy

    with _CONNECTIONS_LOCK:
        data = _read_connections_file(path or DEFAULT_CONNECTIONS_PATH)
        record = next(
            (
                item
                for item in data["connections"]
                if item.get("enabled", True)
                and any(str(model or "").strip() for model in item.get("models") or [])
            ),
            None,
        )
        if record is None:
            return None
        record = copy.deepcopy(record)
        return record, _connection_api_key(record)


def normalized_base_url(value: object) -> str:
    return str(value or "").strip().rstrip("/")


def validate_connection_base_url(value: object, *, required: bool = False) -> str:
    base_url = str(value or "").strip()
    if not base_url:
        if required:
            raise ValueError("base_url is required for openai_compatible connections.")
        return ""
    try:
        parsed = urlsplit(base_url)
        hostname = (parsed.hostname or "").lower()
        parsed.port
    except ValueError as exc:
        raise ValueError("base_url must be a valid absolute HTTPS URL or local HTTP URL.") from exc
    if not parsed.netloc or not hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("base_url must be a valid absolute HTTPS URL or local HTTP URL.")
    if parsed.scheme == "https":
        return base_url
    if parsed.scheme == "http" and hostname in {"localhost", "127.0.0.1", "::1"}:
        return base_url
    raise ValueError("External Base URL must use HTTPS; HTTP is allowed only for localhost, 127.0.0.1, or [::1].")


def _api_key_hint(record: dict, api_key: str | None = None) -> str:
    # C07：仅在公开视图派生末 4 位；短密钥（<8 位）不展示，避免泄露过半内容。
    api_key = _connection_api_key(record) if api_key is None else api_key
    if len(api_key) < 8:
        return ""
    return api_key[-4:]


def sanitize_connection_error_message(message: object, secrets: list[str] | None = None) -> str:
    text = re.sub(r"\s+", " ", str(message or "")).strip()
    for secret in secrets or []:
        clean = str(secret or "").strip()
        if clean:
            text = text.replace(clean, "[redacted]")
    for pattern in CONNECTION_SECRET_PATTERNS:
        text = pattern.sub(lambda match: f"{match.group(1)}[redacted]" if match.lastindex else "[redacted]", text)
    if len(text) > CONNECTION_ERROR_LIMIT:
        text = text[: CONNECTION_ERROR_LIMIT - 3].rstrip() + "..."
    return text


def public_connection_view(record: dict, api_key: str | None = None) -> dict:
    api_key = _connection_api_key(record) if api_key is None else api_key
    return {
        "id": str(record.get("id") or ""),
        "name": str(record.get("name") or ""),
        "provider": str(record.get("provider") or ""),
        "base_url": str(record.get("base_url") or ""),
        "models": [str(item) for item in record.get("models") or [] if str(item or "").strip()],
        "api_key_env": str(record.get("api_key_env") or ""),
        "api_key_configured": bool(api_key),
        "api_key_hint": _api_key_hint(record, api_key),
        "enabled": bool(record.get("enabled", True)),
        "supports_vision": record.get("supports_vision") is True,
        "created_at": str(record.get("created_at") or ""),
        "updated_at": str(record.get("updated_at") or ""),
    }


def list_connections(path: Path | None = None) -> list[dict]:
    with _CONNECTIONS_LOCK:
        payload = _read_connections_file(path or DEFAULT_CONNECTIONS_PATH)
        return [public_connection_view(record, _connection_api_key(record)) for record in payload["connections"]]


def _seed_connection_from_settings_unlocked(path: Path | None = None, settings_path: Path | None = None) -> None:
    """C08-b 一次性迁移：连接列表为空且旧体系 settings 有显式 provider 时，自动建一条连接。

    幂等保证：文件顶层 seeded_from_settings 标记落盘后不再触发，即使用户删光连接。
    """
    target = path or DEFAULT_CONNECTIONS_PATH
    data = _read_connections_file(target)
    if data["connections"] or data.get("seeded_from_settings"):
        return
    resolved_settings = settings_path or DEFAULT_SETTINGS_PATH
    if not resolved_settings.exists():
        return
    local = _read_local_settings(resolved_settings)
    provider = str(local.get("generation_provider") or local.get("provider") or "").strip().lower()
    if provider == "gemini":
        provider = "google"
    if provider not in PROVIDER_PRIMARY_ENV:
        return
    # 迁移语义是“搬 settings 文件里的显式配置”，不能走 load_generation_config（会混入本机环境变量）。
    default_base_urls = {
        "xiaomi": DEFAULT_XIAOMI_BASE_URL,
        "siliconflow": DEFAULT_SILICONFLOW_BASE_URL,
        "deepseek": DEFAULT_DEEPSEEK_BASE_URL,
        "google": "",
    }
    model = str(local.get(f"{provider}_model") or "").strip() or default_model_for_provider(provider)
    base_url = str(local.get(f"{provider}_base_url") or "").strip().rstrip("/") or default_base_urls[provider]
    api_key_env = _normalize_env_var_name(str(local.get(f"{provider}_api_key_env") or "")) or PROVIDER_PRIMARY_ENV[provider]
    now = _now_iso()
    record = {
        "id": f"conn-{uuid.uuid4().hex[:8]}",
        "name": "默认连接（迁移自全局设置）",
        "provider": provider,
        "base_url": base_url,
        "models": [model] if model else [],
        "api_key_env": api_key_env,
        "enabled": True,
        "supports_vision": False,
        "created_at": now,
        "updated_at": now,
    }
    data["connections"].append(record)
    data["seeded_from_settings"] = True
    _write_connections_file(target, data)


def seed_connection_from_settings(path: Path | None = None, settings_path: Path | None = None) -> None:
    with _CONNECTIONS_LOCK:
        _seed_connection_from_settings_unlocked(path, settings_path)


def _coerce_models(value: object) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("models must be a list of model ids.")
    result: list[str] = []
    for item in value:
        clean = str(item or "").strip()
        if clean and clean not in result:
            result.append(clean)
    return result


def _apply_secret_fields(record: dict, payload: dict) -> str:
    api_key = str(payload.get("api_key") or "").strip()
    api_key_env = str(payload.get("api_key_env") or "").strip()
    if api_key and api_key_env:
        raise ValueError("api_key and api_key_env are mutually exclusive; provide only one credential source.")
    if api_key:
        record["api_key_env"] = ""
        record["api_key_storage"] = "keyring"
        return api_key
    if "api_key_env" in payload:
        raw_env = payload.get("api_key_env")
        raw_value = str(raw_env or "").strip()
        env_name = _normalize_env_var_name(raw_value) if raw_value else ""
        if raw_value and not env_name:
            raise ValueError("api_key_env must be a valid environment variable name.")
        record["api_key_env"] = env_name
        record.pop("api_key_storage", None)
        record.pop("secret_slot", None)
        return ""
    return ""


def create_connection(path: Path | None, payload: dict) -> dict:
    target = path or DEFAULT_CONNECTIONS_PATH
    name = str(payload.get("name") or "").strip()
    provider = str(payload.get("provider") or "").strip()
    base_url = str(payload.get("base_url") or "").strip()
    if str(payload.get("api_key") or "").strip() and str(payload.get("api_key_env") or "").strip():
        raise ValueError("api_key and api_key_env are mutually exclusive; provide only one credential source.")
    if not name:
        raise ValueError("name is required.")
    if provider not in KNOWN_CONNECTION_PROVIDERS:
        raise ValueError(f"provider must be one of: {', '.join(KNOWN_CONNECTION_PROVIDERS)}.")
    base_url = validate_connection_base_url(base_url, required=provider == "openai_compatible")
    now = _now_iso()
    record = {
        "id": f"conn-{uuid.uuid4().hex[:8]}",
        "name": name,
        "provider": provider,
        "base_url": base_url,
        "models": _coerce_models(payload.get("models") if payload.get("models") is not None else []),
        "api_key_env": "",
        "enabled": True,
        "supports_vision": payload.get("supports_vision") is True,
        "created_at": now,
        "updated_at": now,
    }
    secret = _apply_secret_fields(record, payload)
    if secret:
        record["secret_slot"] = _next_secret_slot(record)
    with _CONNECTIONS_LOCK:
        data = _read_connections_file(target)
        data["connections"].append(record)
        if secret:
            from workbench.secret_store import SecretStoreError, delete_secret, set_secret

            try:
                set_secret(record["secret_slot"], secret)
            except SecretStoreError as exc:
                raise ValueError(str(exc)) from exc
            try:
                _write_connections_file(target, data)
            except Exception:
                try:
                    delete_secret(record["secret_slot"])
                except SecretStoreError:
                    pass
                raise
        else:
            _write_connections_file(target, data)
    return public_connection_view(record, api_key=secret or None)


def _find_connection(data: dict, connection_id: str) -> dict:
    for record in data["connections"]:
        if str(record.get("id") or "") == connection_id:
            return record
    raise KeyError(connection_id)


CONNECTION_UPDATE_FIELDS = {"name", "base_url", "models", "api_key", "api_key_env", "enabled", "supports_vision"}


def update_connection(path: Path | None, connection_id: str, payload: dict) -> dict:
    import copy

    target = path or DEFAULT_CONNECTIONS_PATH
    unknown = sorted(set(payload) - CONNECTION_UPDATE_FIELDS)
    if unknown:
        raise ValueError(f"Unsupported fields: {', '.join(unknown)}.")
    if str(payload.get("api_key") or "").strip() and str(payload.get("api_key_env") or "").strip():
        raise ValueError("api_key and api_key_env are mutually exclusive; provide only one credential source.")
    with _CONNECTIONS_LOCK:
        data = _read_connections_file(target)
        original = _find_connection(data, connection_id)
        old_record = copy.deepcopy(original)
        record = copy.deepcopy(old_record)
        if "name" in payload:
            name = str(payload.get("name") or "").strip()
            if not name:
                raise ValueError("name must not be empty.")
            record["name"] = name
        if "base_url" in payload:
            base_url = validate_connection_base_url(
                payload.get("base_url"), required=record.get("provider") == "openai_compatible"
            )
            if normalized_base_url(base_url) != normalized_base_url(old_record.get("base_url")):
                new_api_key = str(payload.get("api_key") or "").strip()
                old_api_key_env = str(old_record.get("api_key_env") or "").strip()
                new_api_key_env = str(payload.get("api_key_env") or "").strip()
                has_old_credential = old_record.get("api_key_storage") == "keyring" or bool(old_api_key_env)
                if (
                    has_old_credential
                    and not new_api_key
                    and ("api_key_env" not in payload or (new_api_key_env and new_api_key_env == old_api_key_env))
                ):
                    raise ValueError("修改 Base URL 必须重新提供 API Key，不能自动复用原密钥")
            record["base_url"] = base_url
        if "models" in payload:
            record["models"] = _coerce_models(payload.get("models"))
        if "enabled" in payload:
            record["enabled"] = bool(payload.get("enabled"))
        if "supports_vision" in payload:
            record["supports_vision"] = payload.get("supports_vision") is True
        secret = _apply_secret_fields(record, payload)
        old_secret_slot = _connection_secret_slot(old_record)
        if secret:
            record["secret_slot"] = _next_secret_slot(old_record)
        record["updated_at"] = _now_iso()
        data["connections"][data["connections"].index(original)] = record

        from workbench.secret_store import SecretStoreError, delete_secret, get_secret, set_secret

        old_secret = ""
        if "api_key_env" in payload and old_record.get("api_key_storage") == "keyring":
            try:
                old_secret = get_secret(old_secret_slot) or ""
            except SecretStoreError as exc:
                raise ValueError(str(exc)) from exc
        if secret:
            try:
                set_secret(record["secret_slot"], secret)
            except SecretStoreError as exc:
                raise ValueError(str(exc)) from exc
            try:
                _write_connections_file(target, data)
            except Exception:
                try:
                    delete_secret(record["secret_slot"])
                except SecretStoreError:
                    raise ValueError(
                        "Connection update failed; the saved record still points to its previous credential slot, "
                        "but the unused new slot could not be removed."
                    ) from None
                raise
            if old_record.get("api_key_storage") == "keyring":
                try:
                    delete_secret(old_secret_slot)
                except SecretStoreError:
                    pass
        else:
            _write_connections_file(target, data)
            if "api_key_env" in payload and old_record.get("api_key_storage") == "keyring":
                try:
                    delete_secret(old_secret_slot)
                except SecretStoreError as exc:
                    try:
                        _write_connections_file(target, _replace_connection_record(data, connection_id, old_record))
                        if old_secret:
                            set_secret(old_secret_slot, old_secret)
                    except Exception:
                        raise ValueError("Credential update failed and its previous state could not be restored.") from None
                    raise ValueError(str(exc)) from exc
        api_key_view = secret if secret else _connection_api_key(record)
    return public_connection_view(record, api_key=api_key_view)


def _replace_connection_record(data: dict, connection_id: str, record: dict) -> dict:
    import copy

    restored = copy.deepcopy(data)
    index = next(i for i, item in enumerate(restored["connections"]) if str(item.get("id") or "") == connection_id)
    restored["connections"][index] = copy.deepcopy(record)
    return restored


def delete_connection(path: Path | None, connection_id: str) -> dict:
    # 物理删除连接记录和该 connection_id 的系统凭据；共享环境变量归用户管理。
    import copy

    target = path or DEFAULT_CONNECTIONS_PATH
    from workbench.secret_store import SecretStoreError, delete_secret, get_secret, set_secret

    with _CONNECTIONS_LOCK:
        data = _read_connections_file(target)
        record = copy.deepcopy(_find_connection(data, connection_id))
        removed = public_connection_view(record)
        secret_slot = _connection_secret_slot(record)
        old_secret = ""
        if record.get("api_key_storage") == "keyring":
            try:
                old_secret = get_secret(secret_slot) or ""
            except SecretStoreError as exc:
                raise ValueError(str(exc)) from exc
        data["connections"] = [item for item in data["connections"] if str(item.get("id") or "") != connection_id]
        _write_connections_file(target, data)
        if record.get("api_key_storage") == "keyring":
            try:
                delete_secret(secret_slot)
            except SecretStoreError as exc:
                try:
                    restored = copy.deepcopy(data)
                    restored["connections"].append(record)
                    _write_connections_file(target, restored)
                    if old_secret:
                        set_secret(secret_slot, old_secret)
                except Exception:
                    raise ValueError("Connection deletion failed and its previous state could not be restored.") from None
                raise ValueError(str(exc)) from exc
    return removed


def _http_get_json(url: str, headers: dict[str, str], timeout: int = CONNECTION_TEST_TIMEOUT_SECONDS) -> tuple[int, dict]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with open_no_redirect(request, timeout=timeout) as response:
            status = int(response.status)
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise OSError(f"HTTP {exc.code}: {exc.reason}") from exc
    except http.client.HTTPException as exc:
        raise OSError(f"HTTP protocol error: {type(exc).__name__}") from exc
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = {}
    return status, payload if isinstance(payload, dict) else {}


def _models_probe_target(record: dict, api_key: str) -> tuple[str, dict[str, str]]:
    if str(record.get("provider") or "") == "google":
        return f"{GOOGLE_MODELS_ENDPOINT}?key={api_key}", {}
    base_url = validate_connection_base_url(record.get("base_url"), required=True).rstrip("/")
    if not base_url:
        raise ValueError("base_url is required to reach this connection.")
    return f"{base_url}/models", {"Authorization": f"Bearer {api_key}"}


def test_connection(path: Path | None, connection_id: str) -> dict:
    record, api_key = _connection_snapshot(path, connection_id)
    env_name = str(record.get("api_key_env") or "") or "(未设置)"
    checked_at = _now_iso()
    provider = str(record.get("provider") or "")
    stored_models = [str(item) for item in record.get("models") or [] if str(item or "").strip()]
    model = stored_models[0] if stored_models else ""
    if not model:
        return {"ok": False, "status_code": 0, "message": "待配置模型：请先填写该自定义连接的模型 ID。", "checked_at": checked_at}
    if not api_key:
        return {"ok": False, "status_code": 0, "message": MISSING_KEY_MESSAGE.format(env=env_name), "checked_at": checked_at}
    validate_connection_base_url(record.get("base_url"), required=provider == "openai_compatible")
    # 用首个模型发一次最小真实生成调用：模型列表接口在项目被拒时仍返回 200，只有
    # 真正的 generateContent/chat 接口才会暴露 403/额度/模型不存在等问题，避免假绿灯。
    from workbench.generation import probe_connection_generation, user_facing_generation_error

    try:
        probe_connection_generation(
            provider,
            model,
            api_key,
            str(record.get("base_url") or ""),
            timeout=CONNECTION_GENERATION_PROBE_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
    except Exception as exc:  # noqa: BLE001 - 任何生成失败都应如实报告为连接测试失败
        return {
            "ok": False,
            "status_code": 0,
            "message": sanitize_connection_error_message(user_facing_generation_error(exc), secrets=[api_key]),
            "checked_at": checked_at,
        }
    return {
        "ok": True,
        "status_code": 200,
        "message": f"连接测试通过（已用 {model} 实测生成）。",
        "checked_at": checked_at,
    }


def provider_presets() -> list[dict]:
    models = generation_model_presets()
    return [
        {"provider": "google", "display_name": "Google Gemini", "base_url": "", "requires_base_url": False, "recommended_models": models.get("google", [DEFAULT_GOOGLE_MODEL])},
        {"provider": "deepseek", "display_name": "DeepSeek", "base_url": DEFAULT_DEEPSEEK_BASE_URL, "requires_base_url": False, "recommended_models": models.get("deepseek", [DEFAULT_DEEPSEEK_MODEL])},
        {"provider": "siliconflow", "display_name": "硅基流动", "base_url": DEFAULT_SILICONFLOW_BASE_URL, "requires_base_url": False, "recommended_models": models.get("siliconflow", [DEFAULT_SILICONFLOW_MODEL])},
        {"provider": "xiaomi", "display_name": "小米 MiMo", "base_url": DEFAULT_XIAOMI_BASE_URL, "requires_base_url": False, "recommended_models": models.get("xiaomi", [DEFAULT_XIAOMI_MODEL])},
        {"provider": "openai_compatible", "display_name": "自定义 OpenAI 兼容", "base_url": "", "requires_base_url": True, "recommended_models": []},
    ]


def probe_unsaved_connection(payload: object) -> dict:
    """Test one unsaved form payload without reading or changing saved connection state."""
    if not isinstance(payload, dict):
        raise ValueError("Connection probe payload must be an object.")
    if "connection_id" in payload:
        raise ValueError("connection_id is not accepted for an unsaved connection probe.")
    if "api_key_env" in payload:
        raise ValueError("Unsaved probes accept only an explicitly submitted temporary api_key; api_key_env is not allowed.")
    allowed = {"provider", "base_url", "model", "models", "api_key"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ValueError(f"Unsupported probe fields: {', '.join(unknown)}.")
    provider = str(payload.get("provider") or "").strip()
    if provider not in KNOWN_CONNECTION_PROVIDERS:
        raise ValueError(f"provider must be one of: {', '.join(KNOWN_CONNECTION_PROVIDERS)}.")
    base_url = str(payload.get("base_url") or "").strip()
    model = str(payload.get("model") or "").strip()
    if not model and payload.get("models") is not None:
        models = _coerce_models(payload.get("models"))
        model = models[0] if models else ""
    checked_at = _now_iso()
    if not model:
        return {"ok": False, "status_code": 0, "message": "待配置模型：请先填写可测试的模型 ID。", "checked_at": checked_at}
    base_url = validate_connection_base_url(base_url, required=provider == "openai_compatible")
    if provider == "google" and base_url:
        raise ValueError("Google Gemini uses its native endpoint and does not accept a custom Base URL.")
    api_key = str(payload.get("api_key") or "").strip()
    if not api_key:
        raise ValueError("Unsaved probes require an explicitly submitted non-empty temporary api_key.")
    if not model:
        return {"ok": False, "status_code": 0, "message": "待配置模型：请先填写可测试的模型 ID。", "checked_at": checked_at}

    from workbench.generation import probe_connection_generation, user_facing_generation_error

    try:
        probe_connection_generation(
            provider,
            model,
            api_key,
            base_url,
            timeout=CONNECTION_GENERATION_PROBE_TIMEOUT_SECONDS,
            max_attempts_per_key=1,
            max_total_attempts=1,
            clear_cooldown=False,
            record_cooldown=False,
            bypass_cooldown=True,
            allow_redirects=False,
        )
    except Exception as exc:  # noqa: BLE001 - return sanitized diagnostic without logging request data
        return {
            "ok": False,
            "status_code": 0,
            "message": sanitize_connection_error_message(user_facing_generation_error(exc), secrets=[api_key]),
            "checked_at": checked_at,
        }
    return {"ok": True, "status_code": 200, "message": f"连接测试通过（已用 {model} 实测生成）。", "checked_at": checked_at}


def _remote_model_ids(provider: str, payload: dict) -> list[str]:
    if provider == "google":
        raw_items = payload.get("models") or []
        names = [str(item.get("name") or "") for item in raw_items if isinstance(item, dict)]
        return [name.removeprefix("models/") for name in names if name]
    raw_items = payload.get("data") or []
    return [str(item.get("id") or "") for item in raw_items if isinstance(item, dict) and item.get("id")]


def list_connection_models(path: Path | None, connection_id: str) -> dict:
    record, api_key = _connection_snapshot(path, connection_id)
    provider = str(record.get("provider") or "")
    stored = [str(item) for item in record.get("models") or [] if str(item or "").strip()]
    if api_key:
        try:
            url, headers = _models_probe_target(record, api_key)
            _status, payload = _http_get_json(url, headers)
            remote = _remote_model_ids(provider, payload)
            if remote:
                return {"models": remote, "source": "remote"}
        except (OSError, ValueError):
            pass
    fallback: list[str] = []
    for model in stored + generation_model_presets().get(provider, []):
        if model and model not in fallback:
            fallback.append(model)
    return {"models": fallback, "source": "fallback"}
