from fastapi import APIRouter

from workbench.api.legacy import register_legacy_routes

router = APIRouter()
ROUTES = (
    ("POST", "/api/outline/generate"),
    ("POST", "/api/outline/confirm"),
    ("GET", "/api/projects/{project}/status"),
    ("GET", "/api/projects/{project}/status-lite"),
    ("GET", "/api/projects/{project}/export-readiness"),
    ("GET", "/api/projects/{project}/svg"),
    ("GET", "/api/projects/{project}/agent-task"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/svg"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/preview"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/candidate"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/candidate-preview"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/svg-edit-state"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/task"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/revisions"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/review"),
    ("POST", "/api/projects/{project}/slides"),
    ("POST", "/api/projects/{project}/reorder-slides"),
    ("POST", "/api/projects/{project}/placeholder-svg"),
    ("POST", "/api/projects/{project}/auto-generate"),
    ("POST", "/api/projects/{project}/qa"),
    ("POST", "/api/projects/{project}/finalize"),
    ("POST", "/api/projects/{project}/budget-repair-task"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/qa"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/auto-generate"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/candidate-accept"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/candidate-reject"),
    ("PATCH", "/api/projects/{project}/slides/{slide_id}/svg-elements"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/export-pptx"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/budget-repair-task"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/executor-packet"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/insert-after"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/restore-revision"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/placeholder-svg"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/review"),
    ("PATCH", "/api/projects/{project}/slides/{slide_id}/draft"),
    ("DELETE", "/api/projects/{project}/slides/{slide_id}"),
)
register_legacy_routes(router, ROUTES)
