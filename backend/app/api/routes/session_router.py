from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from datetime import datetime, timezone
import uuid
from uuid import UUID
import logging
import asyncio
import re
from langchain_core.messages import HumanMessage, SystemMessage
from app.common.production import admission, check_query
from pydantic import BaseModel, Field, field_validator

from app.common.auth import verify_jwt 
from app.db.session import get_db_users 
from app.db.user_models.chat_session import Chat_Session 
from app.db.user_models.chat_message import Chat_Message, Role 
from app.agent.llm.router import _MODELS

router = APIRouter(
    prefix="/sessions", 
    tags=["Sessions"]
)
logger = logging.getLogger(__name__)


class CreateSessionRequest(BaseModel):
    query: str

    @field_validator("query")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("A question is required.")
        return value.strip()


class RenameSessionRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)

    @field_validator("title", mode="before")
    @classmethod
    def trim_title(cls, value):
        if not isinstance(value, str):
            return value
        value = value.strip()
        if not value:
            raise ValueError("Title cannot be empty.")
        if len(value) > 100:
            raise ValueError("Title must be 100 characters or fewer.")
        return value


class SessionResponse(BaseModel):
    session_id: str
    title: str
    updated_at: datetime
    
def _plain(text):
    return " ".join(re.sub(r"[*_#~\x60<>|\\\[\]]", " ", text).split()).strip(" .?!:–—-\"'“”")


def _topics(text):
    filler = set("what when can could have should someone about under legal india indian "
                 "does from that will rights case with this help please section".split())
    return {word.rstrip("s") for word in re.findall(r"\w{3,}", text.casefold()) if word not in filler}


async def generate_title(question):
    # Only the first turn. Never append thread messages or write back to an existing session.
    try:
        async with asyncio.timeout(12):
            response = await _MODELS["gemini"].ainvoke([
                SystemMessage("Write one plain 3 to 6 word title for this question. Retain its key "
                              "nouns. No labels, formatting, answers or additional topics."),
                HumanMessage(question),
            ])
        value = getattr(response, "content", response)
        if isinstance(value, list):
            value = " ".join(b.get("text", "") for b in value
                             if isinstance(b, dict) and b.get("type") == "text")
        if isinstance(value, str) and len(value.strip().splitlines()) == 1:
            candidate = re.sub(r"^title\s*:\s*", "", _plain(value), flags=re.I)
            terms = _topics(candidate)
            overlap = terms & _topics(question)
            if (2 <= len(candidate.split()) <= 8 and len(candidate) <= 72
                    and terms and len(overlap) >= min(2, len(terms))
                    and 2 * len(overlap) >= len(terms)):
                return candidate
    except Exception:
        logger.warning("Title generation unavailable, using question excerpt")
    excerpt = re.sub(r"^(what should i do if|how (can|do) i|can i|please explain)\s+",
                     "", _plain(question), flags=re.I)
    if len(excerpt) > 68:
        excerpt = (excerpt[:68].rsplit(" ", 1)[0] or excerpt[:68]) + "…"
    return excerpt[:1].upper() + excerpt[1:] if excerpt else "New chat"


@router.post("")
async def create_session(
    request: Request,
    session_request: CreateSessionRequest,
    user_id: str = Depends(verify_jwt), 
    db: AsyncSession = Depends(get_db_users) 
):
    """Creates a new session and generates a title using an LLM."""
    check_query(session_request.query)
    session_id = str(uuid.uuid4())
    
    async with admission.generation(user_id):
        title = await generate_title(session_request.query)

    new_session = Chat_Session(
        session_id=session_id, 
        user_id=user_id, 
        title=title, 
        created_at=datetime.now(timezone.utc), 
        updated_at=datetime.now(timezone.utc) 
    )
    
    db.add(new_session)
    await db.commit()
    
    return {
        "session_id": session_id, 
        "title": title
    }

@router.get("")
async def list_sessions(
    user_id: str = Depends(verify_jwt), 
    db: AsyncSession = Depends(get_db_users) 
):
    """Fetches all sessions for the logged-in user to populate the sidebar."""
    result = await db.execute(
        select(Chat_Session)
        .where(Chat_Session.user_id == user_id) 
        .order_by(desc(Chat_Session.updated_at)) 
    )
    sessions = result.scalars().all()
    
    return [
        {
            "session_id": s.session_id, 
            "title": s.title, 
            "updated_at": s.updated_at
        } for s in sessions
    ]

@router.get("/{session_id}/messages")
async def get_session_history(
    session_id: str,
    user_id: str = Depends(verify_jwt), 
    db: AsyncSession = Depends(get_db_users) 
):
    """Loads the chat history when a user clicks a past session in the sidebar."""
    
    session_result = await db.execute(
        select(Chat_Session).where(
            Chat_Session.session_id == session_id, 
            Chat_Session.user_id == user_id 
        )
    )
    if not session_result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, 
            detail="Not authorized to view this session"
        )

    msg_result = await db.execute(
        select(Chat_Message)
        .where(Chat_Message.session_id == session_id, Chat_Message.user_id == user_id)
        .order_by(Chat_Message.created_at) 
    )
    messages = msg_result.scalars().all()
    
    return [
        {
            "message_id": m.message_id, 
            "role": m.role.value,
            "content": m.content, 
            "created_at": m.created_at
        } for m in messages
    ]


@router.patch("/{session_id}", response_model=SessionResponse)
async def rename_session(
    session_id: UUID,
    body: RenameSessionRequest,
    user_id: str = Depends(verify_jwt),
    db: AsyncSession = Depends(get_db_users),
):
    """Rename a conversation owned by the authenticated user."""
    normalized_id = str(session_id)
    result = await db.execute(
        select(Chat_Session).where(
            Chat_Session.session_id == normalized_id,
            Chat_Session.user_id == user_id,
        )
    )
    session = result.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

    session.title = body.title
    session.updated_at = datetime.now(timezone.utc)
    try:
        await db.commit()
        await db.refresh(session)
    except Exception:
        await db.rollback()
        logger.exception("Could not rename conversation")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not rename conversation. Please try again.",
        ) from None

    return SessionResponse(
        session_id=session.session_id,
        title=session.title,
        updated_at=session.updated_at,
    )


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: UUID,
    request: Request,
    user_id: str = Depends(verify_jwt),
    db: AsyncSession = Depends(get_db_users),
):
    """Permanently delete one owned conversation and its agent state."""
    normalized_id = str(session_id)
    agent = request.app.state.agent_service

    # Check ownership before cancelling an active run, then check it again under
    # the per-thread lock to close the race with another delete request.
    result = await db.execute(
        select(Chat_Session).where(
            Chat_Session.session_id == normalized_id,
            Chat_Session.user_id == user_id,
        )
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

    agent.cancel_active_runs(normalized_id)
    try:
        async with agent.thread_lock(normalized_id):
            result = await db.execute(
                select(Chat_Session)
                .where(
                    Chat_Session.session_id == normalized_id,
                    Chat_Session.user_id == user_id,
                )
                .with_for_update()
            )
            session = result.scalar_one_or_none()
            if session is None:
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Conversation not found.",
                )

            # LangGraph's supported deletion API also removes checkpoint blobs
            # and checkpoint writes associated with this exact thread_id.
            await agent.runtime.checkpointer.adelete_thread(normalized_id)
            await db.delete(session)
            await db.commit()
    except HTTPException:
        raise
    except Exception:
        await db.rollback()
        logger.exception("Could not delete conversation")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not delete conversation. Please try again.",
        ) from None
