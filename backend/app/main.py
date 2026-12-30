import asyncio
import psycopg
from fastapi import FastAPI, Request, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager

from app.common.config import settings
from app.common.production import safe_logs
from app.agent.runtime.runtime_factory import create_agent_runtime
from app.agent.services.agent_service import AgentService

from app.api.routes.agent_router import router as agent_router
from app.api.routes.user_router import router as user_router
from app.api.routes.session_router import router as session_router


@asynccontextmanager
async def lifespan(app: FastAPI):

    async with create_agent_runtime() as runtime:
        
        app.state.agent_service = AgentService(runtime)

        yield


app = FastAPI(
    lifespan=lifespan,
    openapi_url=None if settings.production else "/openapi.json",
    docs_url=None if settings.production else "/docs",
    redoc_url=None if settings.production else "/redoc",
)

if settings.production:
    safe_logs()

    # No CORS grants. Reject cross-origin browser writes before calling JWT or AI services.
    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin is not None and origin != settings.APP_ORIGIN:
            return JSONResponse({"detail": "Origin not allowed."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse({"detail": "Invalid request."}, status_code=422)

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        return JSONResponse({"detail": "Request could not be completed."}, status_code=500)

    @app.get("/ready")
    async def ready(request: Request):
        try:
            async with asyncio.timeout(5):
                for url, query in (
                    (settings.DATABASE_URL_CORPUS, "SELECT count(DISTINCT act)=42 AND count(*)=7958 FROM sections"),
                    (settings.DATABASE_URL_USERS, "SELECT 1 FROM chat_sessions, chat_messages, users_meta, ai_usage LIMIT 0"),
                    (settings.DATABASE_URL_MAIN, "SELECT 1 FROM checkpoints, checkpoint_blobs, checkpoint_writes LIMIT 0"),
                ):
                    async with await psycopg.AsyncConnection.connect(url.replace("postgresql+psycopg://", "postgresql://", 1)) as conn:
                        cursor = await conn.execute(query)
                        if url == settings.DATABASE_URL_CORPUS and not (await cursor.fetchone())[0]:
                            raise ValueError()
                client = request.app.state.agent_service.runtime.qdrant
                for name, count in ((settings.QDRANT_ACTS_COLLECTION_NAME, 42),
                                    (settings.QDRANT_CORPUS_COLLECTION_NAME, 10932)):
                    info = await client.get_collection(name)
                    params = info.config.params
                    if (params.vectors["dense"].size != 384 or "bm25" not in params.sparse_vectors
                            or (info.config.metadata or {}).get("model") != settings.DENSE_MODEL_NAME
                            or (await client.count(name, exact=True)).count != count):
                        raise ValueError()
        except Exception:
            raise HTTPException(503, "Service is not ready.") from None
        return {"status": "ready"}

app.include_router(agent_router)
app.include_router(user_router)
app.include_router(session_router)


@app.get("/")
def root():
    return {
        "app_name": settings.APP_NAME,
        "environment": settings.ENVIRONMENT
    }
 
    
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "LexRAG-backend"
    }
