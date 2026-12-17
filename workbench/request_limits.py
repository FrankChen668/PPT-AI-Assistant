from __future__ import annotations

MAX_JSON_BODY_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_BODY_BYTES = 30 * 1024 * 1024


def request_body_limit(path: str) -> int:
    return MAX_UPLOAD_BODY_BYTES if path in {"/api/workbench/uploads", "/api/workbench/reconstruction/uploads"} else MAX_JSON_BODY_BYTES
