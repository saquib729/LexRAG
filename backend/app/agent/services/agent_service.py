import json
import asyncio
from contextlib import asynccontextmanager

from psycopg import AsyncConnection

from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.runnables import RunnableConfig

from app.rag.retrieval.retriever_main import retrieve_routed, route_query, unavailable_statute
from app.agent.stream import streaming
from app.agent.runtime.runtime_model import AgentRuntime
from app.common.config import settings


def retrieval_phase(result: dict) -> dict:
    if result.get("retrieval_failed"):
        status = "failed"
    elif not result.get("requires_retrieval"):
        status = "skipped"
    elif result.get("results"):
        status = "complete"
    else:
        status = "empty"
    return {"phase": "rag", "status": status, "count": len(result.get("results") or [])}


class AgentService:

    def __init__(self, runtime):
        self.runtime = runtime
        self._active_runs: dict[str, set[asyncio.Task]] = {}

    @asynccontextmanager
    async def thread_lock(self, thread_id: str):
        """Serialize agent runs and deletion for a thread across API workers."""
        async with await AsyncConnection.connect(self.runtime.checkpointer_db_uri) as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (thread_id,),
                )
                yield

    def register_active_run(self, thread_id: str, task: asyncio.Task) -> None:
        self._active_runs.setdefault(thread_id, set()).add(task)

    def unregister_active_run(self, thread_id: str, task: asyncio.Task) -> None:
        tasks = self._active_runs.get(thread_id)
        if not tasks:
            return
        tasks.discard(task)
        if not tasks:
            self._active_runs.pop(thread_id, None)

    def cancel_active_runs(self, thread_id: str) -> None:
        for task in tuple(self._active_runs.get(thread_id, ())):
            task.cancel()

    async def run_query(self, query: str, thread_id: str):

        runtime: AgentRuntime = self.runtime

        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id
            },
            "recursion_limit": settings.AI_GRAPH_STEPS if settings.production else 200
        }

        yield "event: phase\ndata: " + json.dumps({"phase": "intent", "status": "running"}) + "\n\n"
        if unavailable_statute(query):
            yield 'event: phase\ndata: {"phase":"intent","status":"complete"}\n\n'
            yield 'event: phase\ndata: {"phase":"rag","status":"empty","count":0}\n\n'
            yield "event: message\ndata: " + json.dumps({
                "text": "The requested Act is outside this indexed collection. I cannot verify its "
                        "provisions here. Please check the official text on India Code."
            }) + "\n\n"
            return
        route = await route_query(query, runtime.llm_rag)
        yield "event: phase\ndata: " + json.dumps({
            "phase": "intent", "status": "complete" if route is not None else "fallback"
        }) + "\n\n"
        if route is None or route.requires_retrieval:
            yield "event: phase\ndata: " + json.dumps({"phase": "rag", "status": "running"}) + "\n\n"
        rag_result = await retrieve_routed(
            query=query,
            client=runtime.qdrant,
            dense_model=runtime.dense_model,
            sparse_model=runtime.sparse_model,
            result=route,
        )

        phase = retrieval_phase(rag_result)
        yield "event: phase\ndata: " + json.dumps(phase) + "\n\n"
        if phase["status"] == "failed":
            # Save a visible explanation in chat history instead of an unsupported answer.
            yield "event: message\ndata: " + json.dumps({
                "text": "I couldn't access the legal search index to check the sources. Please try again in a moment."
            }) + "\n\n"
            return

        evaluation_dict = {
            "seed_rag_result": rag_result
        }

        # Construct initial message
        seed_message = (
            f"User Query: {query}\n\n"
            "Use only verified provisions from search or tools for statutory claims. "
            "State any gaps explicitly. Never invent a citation or rely on omitted text.\n"
            f"Initial hybrid search: {json.dumps(rag_result, ensure_ascii=False)}"
        )

        # Get existing graph state
        current_state = await runtime.graph.aget_state(config)

        existing_messages = current_state.values.get(
            "executor_messages", []
        )

        current_context_window = current_state.values.get(
            "current_context_window", 0
        )

        token_usage = current_state.values.get(
            "token_usage", {}
        )

        is_new_thread = len(existing_messages) == 0

        # Prepare messages
        messages_to_send = []

        if is_new_thread:
            messages_to_send.append(
                SystemMessage(runtime.system_prompt)
            )

        messages_to_send.append(
            HumanMessage(seed_message)
        )

        cfg = runtime.cfg

        payload = {
            "executor_messages": messages_to_send,
            "task": query,
            "iteration": 0,
            "context_window": cfg.llm.providers[
                cfg.llm.agent.active_provider
            ].context_window,
            "compression_threshold": cfg.llm.providers[
                cfg.llm.agent.active_provider
            ].compression_threshold,
            "current_context_window": current_context_window,
            "is_compressed": False,
            "token_usage": token_usage
        }

        
        async for chunk in streaming(
            graph=runtime.graph,
            payload=payload,
            config=config,
            evaluation_dict=evaluation_dict
        ):
            yield chunk
