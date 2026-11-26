from fastapi import FastAPI

from vte.routes import health


def create_app() -> FastAPI:
    app = FastAPI(title="Vendor Trust Engine")
    app.include_router(health.router, prefix="/api")
    return app


app = create_app()
