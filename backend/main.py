"""ZELL's API server."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app import config
from app.api import explore, population, runs, system
from app.services.bundle import BundleError
from app.services.llm import LLMError, LLMUnavailable
from app.services.personas import recover_from_disk
from app.services.search import reload_index_from_db
from app.simulation import db
from app.simulation.orchestrator import RunError

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    recovered = recover_from_disk()
    interrupted = db.recover_unfinished()
    indexed = reload_index_from_db()
    logger.info(
        "Ready: %s answers indexed, %s agents recovered from disk, %s runs interrupted.",
        indexed,
        recovered,
        interrupted,
    )
    yield


app = FastAPI(title="ZELL", version="1.0.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2048)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    # Any port on this machine, so development and preview servers just work.
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|0\.0\.0\.0)(:\d+)?$",
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


def _handle(kind: type[Exception], status: int) -> None:
    @app.exception_handler(kind)
    async def reply(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status)


_handle(RunError, 400)
_handle(BundleError, 400)
_handle(db.NotFound, 404)
_handle(LLMError, 502)
_handle(LLMUnavailable, 503)

for module in (system, population, runs, explore):
    app.include_router(module.router)
