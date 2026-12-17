from fastapi import APIRouter

from workbench.api.legacy import dispatch_request, register_legacy_routes

router = APIRouter()
ROUTES = (
    ("GET", "/api/workbench/generation-settings"),
    ("GET", "/api/workbench/connections"),
    ("GET", "/api/workbench/connection-presets"),
    ("GET", "/api/workbench/provider-presets"),
    ("GET", "/api/workbench/role-routing"),
    ("GET", "/api/workbench/connections/{connection_id}/models"),
    ("POST", "/api/workbench/connections"),
    ("POST", "/api/workbench/connections/probe"),
    ("POST", "/api/workbench/connections/{connection_id}/test"),
    ("PATCH", "/api/workbench/generation-settings"),
    ("PATCH", "/api/workbench/role-routing"),
    ("PATCH", "/api/workbench/connections/{connection_id}"),
    ("DELETE", "/api/workbench/connections/{connection_id}"),
)
LEGACY_ROUTES = tuple(item for item in ROUTES if item[1] not in {
    "/api/workbench/connection-presets",
    "/api/workbench/connections/probe",
    "/api/workbench/provider-presets",
})
ROUND1_ROUTES = tuple(item for item in ROUTES if item[1] in {
    "/api/workbench/connection-presets",
    "/api/workbench/connections/probe",
})
PROVIDER_PRESETS_ALIAS = (("GET", "/api/workbench/provider-presets"),)
register_legacy_routes(router, tuple(item for item in ROUTES if item not in PROVIDER_PRESETS_ALIAS))
router.add_api_route(PROVIDER_PRESETS_ALIAS[0][1], dispatch_request, methods=[PROVIDER_PRESETS_ALIAS[0][0]], include_in_schema=False)
