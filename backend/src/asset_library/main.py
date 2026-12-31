from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from asset_library import __version__
from asset_library.api.routes import admin_config, assets, authorizations, search, tags


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="tu-shipin-wenben Asset Library API",
        version=__version__,
        lifespan=lifespan,
    )
    app.include_router(assets.router)
    app.include_router(tags.router)
    app.include_router(tags.admin_router)
    app.include_router(search.router)
    app.include_router(admin_config.router)
    app.include_router(authorizations.router)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app


app = create_app()
