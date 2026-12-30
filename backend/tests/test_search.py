"""Tests for retrieval and streamed search events. No live LLM or database required."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.agent.services.agent_service import AgentService, retrieval_phase
from app.agent.stream import streaming, tool_status
from app.rag.retrieval import retriever_main as retrieval
from app.rag.retrieval.section_results import format_sections


def hit(section_id, title="Title"):
    return SimpleNamespace(payload={
        "act": "limitation", "section_number": "1", "section_id": section_id,
        "section_title": title, "is_intact_section": True,
        "text": f"[Act: Limitation Act\n Section: 1::{title}]\n\n[Original note]",
    })


def event_data(chunk):
    return json.loads(chunk.split("data: ", 1)[1])


class SearchTests(unittest.IsolatedAsyncioTestCase):
    def test_deduplicate_chunks_but_keep_articles_and_bracketed_text(self):
        section = hit("limitation_section_1", "[Title with brackets]")
        article = hit("limitation_schedule-article-1")
        results = format_sections([section, section, article], act_key="act")
        self.assertEqual([r["section_id"] for r in results], [
            "limitation_section_1", "limitation_schedule-article-1",
        ])
        self.assertEqual(results[0]["text"], "[Original note]")
        self.assertEqual(results[0]["act"], "limitation")

    async def test_invalid_router_output_uses_original_query(self):
        router = SimpleNamespace(ainvoke=AsyncMock(return_value=None))
        with patch.object(retrieval, "_hybrid_search", return_value=[hit("a")]) as search:
            result = await retrieval.retrieve("original", None, None, None, router)
        enriched, categories = search.await_args.args[3:5]
        self.assertEqual((enriched.dense_query, enriched.bm25_keywords), ("original", "original"))
        self.assertEqual(categories, [])
        self.assertEqual(retrieval_phase(result), {"phase": "rag", "status": "complete", "count": 1})

    async def test_empty_category_search_retries_without_filter(self):
        route = retrieval.QueryResponse(
            requires_retrieval=True, category_ids=["CAT_002", "unknown"],
            enriched_query={"dense_query": "question", "bm25_keywords": "keywords"},
        )
        with patch.object(retrieval, "_hybrid_search", side_effect=[[], []]) as search:
            result = await retrieval.retrieve_routed("question", None, None, None, route)
        self.assertEqual([call.args[4] for call in search.await_args_list], [["CAT_002"], []])
        self.assertEqual(retrieval_phase(result)["status"], "empty")

    async def test_greeting_skips_search(self):
        route = retrieval.QueryResponse(
            requires_retrieval=False, category_ids=[],
            enriched_query={"dense_query": "", "bm25_keywords": ""},
        )
        with patch.object(retrieval, "_hybrid_search") as search:
            result = await retrieval.retrieve_routed("hello", None, None, None, route)
        search.assert_not_awaited()
        self.assertEqual(retrieval_phase(result)["status"], "skipped")

    async def test_index_failure_stops_before_agent_and_reports_retry(self):
        runtime = SimpleNamespace(
            llm_rag=SimpleNamespace(ainvoke=AsyncMock(side_effect=TimeoutError)),
            dense_model=None, sparse_model=None, qdrant=None,
        )
        with patch.object(retrieval, "_hybrid_search", side_effect=ConnectionError):
            chunks = [event_data(c) async for c in AgentService(runtime).run_query("question", "test")]
        self.assertEqual([c["status"] for c in chunks[:-1]], ["running", "fallback", "running", "failed"])
        self.assertEqual(chunks[-2]["count"], 0)
        self.assertIn("try again", chunks[-1]["text"])

    async def test_tool_results_and_caught_errors_close_the_right_steps(self):
        async def events(*args, **kwargs):
            for key in ("one", "two"):
                yield {"event": "on_tool_start", "name": "get_section", "run_id": key,
                       "data": {"input": {}}}
            yield {"event": "on_tool_end", "name": "get_section", "run_id": "two",
                   "data": {"output": {"found": False, "error": "No match"}}}
            yield {"event": "on_chain_end", "name": "tools"}
        graph = SimpleNamespace(astream_events=events, aget_state=AsyncMock(return_value=None))
        ends = [event_data(c) async for c in streaming(graph, {}, {}, {})
                if c.startswith("event: thinking_end")]
        self.assertEqual([(e["id"], e["status"]) for e in ends], [("two", "empty"), ("one", "failed")])
        self.assertEqual(tool_status({"error": "unavailable"}), "failed")
        self.assertEqual(tool_status('{"count": 2}'), "complete")
