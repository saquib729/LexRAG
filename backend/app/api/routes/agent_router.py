import asyncio
import json
from datetime import datetime, timezone
from uuid import UUID
from fastapi import APIRouter, Request, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, Field

from app.agent.services.agent_service import AgentService
from app.common.auth import verify_jwt 
from app.common.config import settings
from app.common.production import admission, check_query
from app.db.session import get_db_users 
from app.db.user_models.chat_message import Chat_Message, Role 
from app.db.user_models.chat_session import Chat_Session

router = APIRouter(
    prefix="/agent", 
    tags=["Agent"]
)

class ChatRequest(BaseModel):
    query: str = Field(pattern=r"\S")
    thread_id: UUID


async def admit_chat(
    body: ChatRequest,
    user_id: str = Depends(verify_jwt),
    db: AsyncSession = Depends(get_db_users),
):
    check_query(body.query)
    thread_id = str(body.thread_id)
    owned_session = await db.execute(
        select(Chat_Session.session_id).where(
            Chat_Session.session_id == thread_id,
            Chat_Session.user_id == user_id,
        )
    )
    if owned_session.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    # Request-scoped yield holds the slot through the last SSE byte or disconnect.
    async with admission.generation(user_id):
        yield body, user_id


@router.post("/chat")
async def chat(
    request: Request,
    admitted=Depends(admit_chat, scope="request"),
    db: AsyncSession = Depends(get_db_users),
):
    body, user_id = admitted
    agent: AgentService = request.app.state.agent_service
    thread_id = str(body.thread_id)

    # generator to stream data and capture the final text
    async def response_generator():
        run_task = asyncio.current_task()
        if run_task is None:
            return
        agent.register_active_run(thread_id, run_task)
        final_agent_text = ""
        try:
            timeout = settings.AI_TIMEOUT_SECONDS if settings.production else None
            async with asyncio.timeout(timeout), agent.thread_lock(thread_id):
                owned_session = await db.execute(
                    select(Chat_Session.session_id).where(
                        Chat_Session.session_id == thread_id,
                        Chat_Session.user_id == user_id,
                    )
                )
                if owned_session.scalar_one_or_none() is None:
                    yield "event: error\ndata: " + json.dumps({"error": "Conversation not found."}) + "\n\n"
                    return

                db.add(Chat_Message(
                    session_id=thread_id,
                    user_id=user_id,
                    role=Role.USER,
                    content=body.query,
                    created_at=datetime.now(timezone.utc),
                ))
                await db.commit()

                async for chunk in agent.run_query(query=body.query, thread_id=thread_id):
                    if chunk.startswith("event: message"):
                        data_json = json.loads(chunk.split("data: ", 1)[1].strip())
                        final_agent_text += data_json.get("text", "")
                    elif chunk.startswith("event: error"):
                        yield chunk
                        return
                    elif chunk.startswith("event: metadata"):
                        continue
                    yield chunk

                if not final_agent_text.strip():
                    yield 'event: error\ndata: {"error":"The response was empty. Please retry."}\n\n'
                    return

                # The advisory lock ensures deletion waits for this write or
                # wins first and causes the ownership check above to fail.
                db.add(Chat_Message(
                    session_id=thread_id,
                    user_id=user_id,
                    role=Role.AGENT,
                    content=final_agent_text,
                    created_at=datetime.now(timezone.utc),
                ))
                await db.commit()
        except asyncio.CancelledError:
            await db.rollback()
            raise
        except Exception:
            await db.rollback()
            yield "event: error\ndata: " + json.dumps({"error": "Could not complete this response."}) + "\n\n"
        finally:
            agent.unregister_active_run(thread_id, run_task)

    # Return the stream using FastAPI's native StreamingResponse
    return StreamingResponse(response_generator(), media_type="text/event-stream",
                             headers={"Cache-Control": "private, no-store"})
