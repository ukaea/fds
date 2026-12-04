from fastapi import APIRouter, FastAPI
from starlette.routing import Route

from fds import __version__
from fds.api.exception_handlers import add_exception_handlers
from fds.api.explorer import add_explorer
from fds.api.identifiers import router as identifier_router
from fds.api.middleware import AuditMiddleware, NoStoreForTokens
from fds.api.protected_resource import router as protected_resource_router
from fds.api.v1 import (
    activity_router,
    catalog_router,
    collection_router,
    dataset_router,
    experiment_router,
    facility_router,
    federation_router,
    file_access_router,
    source_router,
)
from fds.core.config import config
from fds.core.db import engine
from fds.core.logging import setup_logging
from fds.core.telemetry import setup_telemetry
from fds.mcp.server import mcp
from fds.mcp.sign_in import RefuseInvalidTokens

setup_logging()

mcp_app = mcp.http_app(path="/mcp", stateless_http=True)

app = FastAPI(
    title=config.app_name,
    version=__version__,
    lifespan=mcp_app.lifespan,
    docs_url=None,
    redoc_url=None,
)

app.add_middleware(AuditMiddleware)
app.add_middleware(NoStoreForTokens)
setup_telemetry(app, engine)

add_exception_handlers(app)
add_explorer(app)


@app.get("/health", tags=["health"], summary="Liveness probe")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


# The API's version. Every versioned route sits under it; the identifiers and
# /health carry no version.
v1 = APIRouter(prefix="/v1")
v1.include_router(facility_router.router, prefix="/facilities", tags=["facilities"])
v1.include_router(experiment_router.router, tags=["experiments"])
v1.include_router(source_router.router, prefix="/sources", tags=["sources"])
v1.include_router(activity_router.router, prefix="/activities", tags=["activities"])
v1.include_router(dataset_router.router, tags=["datasets"])
v1.include_router(collection_router.router, tags=["collections"])
v1.include_router(catalog_router.router, tags=["catalog"])
v1.include_router(
    file_access_router.router, prefix="/file-access", tags=["file-access"]
)
v1.include_router(federation_router.router, prefix="/federation", tags=["federation"])

app.include_router(identifier_router)
app.include_router(protected_resource_router)
app.include_router(v1)

app.router.routes.append(Route("/mcp", RefuseInvalidTokens(mcp_app)))
