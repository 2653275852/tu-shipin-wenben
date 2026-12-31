from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from asset_library import __version__
from asset_library.api.routes import admin_config, assets, authorizations, console, search, tags


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield


class ConsoleStaticFiles(StaticFiles):
    """Serve known frontend files and allow client-side routes beneath /console."""

    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)
        return response


def create_app(*, console_dist: Path | None = None) -> FastAPI:
    app = FastAPI(
        title="tu-shipin-wenben Asset Library API",
        version=__version__,
        lifespan=lifespan,
    )
    app.include_router(console.router)
    app.include_router(assets.router)
    app.include_router(tags.router)
    app.include_router(tags.admin_router)
    app.include_router(search.router)
    app.include_router(admin_config.router)
    app.include_router(authorizations.router)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    frontend = console_dist or Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if (frontend / "index.html").is_file():
        app.mount("/console", ConsoleStaticFiles(directory=frontend, html=True), name="console")
    else:

        @app.get("/console/{path:path}", include_in_schema=False)
        def console_unavailable(path: str):
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "Frontend build missing. Run npm ci and npm run build in frontend."
                },
            )

    return app


app = create_app()
