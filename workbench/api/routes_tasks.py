from fastapi import APIRouter

from workbench.api.legacy import register_legacy_routes

router = APIRouter()
ROUTES = (
    ("GET", "/api/projects"),
    ("GET", "/api/workbench/session"),
    ("GET", "/api/workbench/tasks"),
    ("GET", "/api/workbench/tasks/{task_id}"),
    ("GET", "/api/workbench/tasks/{task_id}/events"),
    ("GET", "/api/workbench/tasks/{task_id}/page-events"),
    ("GET", "/api/workbench/tasks/{task_id}/slide-reviews"),
    ("POST", "/api/projects"),
    ("POST", "/api/workbench/tasks"),
    ("POST", "/api/workbench/tasks/{task_id}/events"),
    ("POST", "/api/workbench/tasks/{task_id}/activate"),
    ("POST", "/api/workbench/tasks/{task_id}/archive"),
    ("POST", "/api/workbench/tasks/{task_id}/delete"),
    ("POST", "/api/workbench/tasks/{task_id}/sync"),
    ("PATCH", "/api/workbench/session"),
    ("DELETE", "/api/workbench/tasks/{task_id}"),
)
register_legacy_routes(router, ROUTES)
