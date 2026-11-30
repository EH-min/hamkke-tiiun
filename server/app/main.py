from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.firebase import get_firebase_app
from app.routers.activity_recommendations import router as activity_recommendations_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_firebase_app()
    yield


app = FastAPI(title="Together Tiiun API", lifespan=lifespan)
app.include_router(activity_recommendations_router)


@app.exception_handler(HTTPException)
async def api_error_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        error = exc.detail
    else:
        error = {"code": "REQUEST_ERROR", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": error}, headers=exc.headers)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}
