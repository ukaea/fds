from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

# Swagger UI's JavaScript and CSS, at the version explorer/package-lock.json
# pins, and the FDS icon. The image build puts them here; a checkout has none, so
# FDS run from one serves the explorer unstyled.
ASSETS = Path(__file__).resolve().parents[2] / "explorer" / "assets"


def explorer(request: Request) -> HTMLResponse:
    """The OpenAPI explorer, which loads nothing from another site."""
    root = request.scope.get("root_path", "").rstrip("/")
    return get_swagger_ui_html(
        openapi_url=f"{root}{request.app.openapi_url}",
        title=f"{request.app.title} - Swagger UI",
        swagger_js_url=f"{root}/docs/assets/swagger-ui-bundle.js",
        swagger_css_url=f"{root}/docs/assets/swagger-ui.css",
        swagger_favicon_url=f"{root}/docs/assets/icon.svg",
        # Swagger UI's default sends the address of the OpenAPI document to
        # validator.swagger.io on every visit, for a badge.
        swagger_ui_parameters={"validatorUrl": None},
    )


def add_explorer(app: FastAPI) -> None:
    """Serve the OpenAPI explorer at /docs, with Swagger UI's files from FDS.

    Make the app with ``docs_url=None``: otherwise FastAPI's own page, which
    loads them from a CDN, answers first.
    """
    app.add_api_route("/docs", explorer, include_in_schema=False)
    # A checkout has no files; left unmounted, requests for them answer 404
    # rather than 500.
    if ASSETS.is_dir():
        app.mount("/docs/assets", StaticFiles(directory=ASSETS))
