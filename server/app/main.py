import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.firebase import get_firebase_app
from app.routers.activity_recommendations import router as activity_recommendations_router
from app.routers.cultivation_help import router as cultivation_help_router
from app.routers.cultivations import router as cultivations_router
from app.routers.records import router as records_router
from app.routers.tasks import router as tasks_router
from app.routers.users import router as users_router
from app.services.queue import close_cloud_tasks_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_firebase_app()
    try:
        yield
    finally:
        await asyncio.to_thread(close_cloud_tasks_client)


app = FastAPI(title="Together Tiiun API", lifespan=lifespan)
app.include_router(activity_recommendations_router)
app.include_router(cultivation_help_router)
app.include_router(cultivations_router)
app.include_router(records_router)
app.include_router(tasks_router)
app.include_router(users_router)


@app.exception_handler(StarletteHTTPException)
async def api_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        error = exc.detail
    else:
        error = {"code": "REQUEST_ERROR", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": error}, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    _request: Request, _exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "INVALID_REQUEST", "message": "요청 형식이나 값을 확인해 주세요."}},
    )


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}
