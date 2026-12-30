"""Isolated title, scope and retrieval regressions. No remote calls."""
import asyncio
import csv
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from app.api.routes import session_router as sessions
from app.agent.services.agent_service import AgentService
from app.rag.retrieval import retriever_main as search

CAR = "What should I do if someone damages my parked car and refuses to compensate me?"


class ConversationAndRetrievalRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_unrelated_title(self):
        model = AsyncMock(return_value="Reporting Public Verbal Abuse")
        with patch.dict(sessions._MODELS, gemini=SimpleNamespace(ainvoke=model)):
            title = await sessions.generate_title(CAR)
        self.assertIn("parked car", title)
        self.assertNotIn("Abuse", title)
        self.assertEqual(model.await_args.args[0][-1].content, CAR)

    async def test_parallel_first_turns(self):
        async def respond(messages):
            if messages[-1].content == CAR:
                await asyncio.sleep(.01)
                return SimpleNamespace(content=[{"type": "text", "text": "**Parked Car Damage**"}])
            return "# Title: Reporting Public Verbal Abuse"
        with patch.dict(sessions._MODELS, gemini=SimpleNamespace(ainvoke=respond)):
            self.assertEqual(await asyncio.gather(
                sessions.generate_title(CAR), sessions.generate_title("Reporting public verbal abuse?")),
                ["Parked Car Damage", "Reporting Public Verbal Abuse"])

    async def test_bad_outputs_and_provider_timeout(self):
        for result in (TimeoutError(), None, [], "###", "A" * 250, "parked car\nsecond line"):
            with patch.dict(sessions._MODELS, gemini=SimpleNamespace(ainvoke=AsyncMock(side_effect=[result]))):
                self.assertIn("parked car", await sessions.generate_title(CAR))
        with self.assertRaises(ValueError):
            sessions.CreateSessionRequest(query="  ")

    async def test_known_missing_statutes_stop_before_provider(self):
        service = AgentService(SimpleNamespace())
        with Path(__file__).with_name("everyday.tsv").open() as f:
            for row in csv.DictReader(f, delimiter="\t"):
                q = row["question"]
                if row["act"] == "-":
                    events = [item async for item in service.run_query(q, "offline")]
                    self.assertIn("outside this indexed collection", json.loads(
                        events[-1].split("data: ")[1])["text"])
                else:
                    self.assertFalse(search.unavailable_statute(q))
        self.assertFalse(search.unavailable_statute("Compare the Copyright Act and the IT Act"))

    async def test_section_budget(self):
        vector = SimpleNamespace(tolist=lambda: [1])
        dense = SimpleNamespace(embed=lambda _: iter([vector]))
        sparse = SimpleNamespace(embed=lambda _: iter([SimpleNamespace(indices=vector, values=vector)]))
        points = [SimpleNamespace(payload={"section_id": key}) for key in "AABC"]
        client = SimpleNamespace(query_points=AsyncMock(return_value=SimpleNamespace(points=points)))
        terms = search.EnrichedQuery(dense_query="test", bm25_keywords="test")
        result = await search._hybrid_search(client, dense, sparse, terms, ["CAT_002"], 3)
        self.assertEqual([p.payload["section_id"] for p in result], list("ABC"))
        self.assertEqual(client.query_points.await_args.kwargs["prefetch"][0].filter.must[0].key, "category_id")


    async def test_graph_follow_up_and_thread_separation(self):
        from langchain_core.messages import AIMessage, HumanMessage
        from langchain_core.runnables import RunnableLambda
        from app.agent.graph.graph import create_graph

        def reply(messages):
            return AIMessage(content=" | ".join(m.content for m in messages if isinstance(m, HumanMessage)))

        graph = create_graph(RunnableLambda(reply), [])

        async def turn(thread, question):
            result = await graph.ainvoke(
                {"executor_messages": [HumanMessage(question)], "task": question, "iteration": 0,
                 "compression_threshold": 1000, "current_context_window": 0},
                config={"configurable": {"thread_id": thread}})
            return result["executor_messages"][-1].content

        self.assertEqual(await turn("one", "car"), "car")
        self.assertEqual(await turn("two", "lease"), "lease")
        self.assertEqual(await turn("one", "damage"), "car | damage")

    async def test_incomplete_stream_has_no_empty_agent_row(self):
        from app.api.routes.agent_router import chat

        class StreamService:
            register_active_run = unregister_active_run = lambda *args: None

            def thread_lock(self, thread):
                return asyncio.Lock()

            async def run_query(self, **kwargs):
                yield 'event: metadata\\ndata: {}\\n\\n'

        from unittest.mock import Mock
        db = Mock()
        db.execute = AsyncMock(return_value=Mock())
        db.commit = AsyncMock()
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(agent_service=StreamService())))
        response = await chat(request, (SimpleNamespace(query="test", thread_id="fake"), "owner"), db)
        chunks = [chunk async for chunk in response.body_iterator]
        self.assertIn("event: error", chunks[-1])
        self.assertEqual(db.add.call_count, 1)
