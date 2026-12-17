from fastapi import APIRouter

from workbench.api.legacy import register_legacy_routes

router = APIRouter()
ROUTES = (
    ("GET", "/api/templates"),
    ("GET", "/api/projects/{project}/qa-report"),
    ("GET", "/api/projects/{project}/qa-contact-sheet"),
    ("GET", "/api/projects/{project}/export-pptx"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/export-pptx"),
    ("POST", "/api/workbench/uploads"),
    ("POST", "/api/workbench/reconstruction/uploads"),
    ("GET", "/api/workbench/reconstruction/uploads/{upload_id}/pages/{page_no}"),
    ("GET", "/api/workbench/reconstruction/model"),
    ("POST", "/api/workbench/reconstruction/start"),
    ("GET", "/api/projects/{project}/slides/{slide_id}/source"),
    ("POST", "/api/projects/{project}/slides/{slide_id}/reconstruct"),
)
register_legacy_routes(router, ROUTES)
