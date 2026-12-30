"""Offline test substitutes, never copied into production images."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

if os.environ.get("SUPABASE_URL") != "https://preview.supabase.co" or not os.environ.get(
        "APP_ORIGIN", "").startswith("http://127.0.0.1:"):
    raise RuntimeError("Offline preview only")

from app.main import app
from app.common import auth
from app.agent.llm.router import _MODELS
from app.rag.retrieval.retriever_main import retrieve_routed
from langgraph.checkpoint.base import empty_checkpoint

key = ec.generate_private_key(ec.SECP256R1())
os.umask(0o077)
Path("/tmp/fixture.pem").write_bytes(key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
auth.jwks_client.get_signing_key_from_jwt = lambda value: SimpleNamespace(key=key.public_key())
original = app.router.lifespan_context


@asynccontextmanager
async def offline(application):
    async with original(application):
        _MODELS["gemini"] = SimpleNamespace(ainvoke=AsyncMock(return_value="Sample contract"))
        service = application.state.agent_service
        rt = service.runtime

        async def run_query(query, thread_id):
            result = await retrieve_routed(query, rt.qdrant, rt.dense_model, rt.sparse_model, None)
            if not result["results"]:
                raise RuntimeError("No search matches")
            cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
            await rt.checkpointer.aput(cfg, empty_checkpoint(), {}, {})
            if not await rt.checkpointer.aget_tuple(cfg):
                raise RuntimeError("Checkpoint missing")
            yield "event: phase\ndata: " + json.dumps({"count": result["count"]}) + "\n\n"
            await asyncio.sleep(1.5)
            yield 'event: message\ndata: {"text":"Offline response"}\n\n'

        service.run_query = run_query
        yield


app.router.lifespan_context = offline
