"""Run from /app with the development dependencies. No agent or provider calls."""
import asyncio
import csv
import json
import statistics
import sys
import time
from pathlib import Path

from fastembed import TextEmbedding, SparseTextEmbedding
from qdrant_client import AsyncQdrantClient
from app.common.config import settings as s
from app.rag.retrieval import retriever_main as search


async def main():
    baseline = "--baseline" in sys.argv
    opts = dict(cache_dir="/models/fastembed", providers=["CPUExecutionProvider"], threads=2)
    dense = TextEmbedding(model_name=s.DENSE_MODEL_NAME, **opts)
    sparse = SparseTextEmbedding(model_name=s.SPARSE_MODEL_NAME, **opts)
    client = AsyncQdrantClient(url=s.QDRANT_URL)
    cases = list(csv.DictReader(Path("tests/everyday.tsv").read_text().splitlines(), delimiter="\t"))
    ranks, times, missing = [], [], []
    await search._hybrid_search(client, dense, sparse, search.EnrichedQuery(
        dense_query="legal research", bm25_keywords="research"), [], 5)
    for i, case in enumerate(cases, 1):
        q = case["question"]
        t = time.perf_counter()
        if not baseline and search.unavailable_statute(q):
            if case["act"] != "-":
                raise ValueError("False refusal")
            missing.append(i)
            continue
        terms = search.EnrichedQuery(dense_query=q, bm25_keywords=q)
        hits = await search._hybrid_search(client, dense, sparse, terms, [], 10, distinct=not baseline)
        results = search.format_sections(hits)
        elapsed = (time.perf_counter() - t) * 1000
        if case["act"] == "-":
            continue
        times.append(elapsed)
        ranks.append(next((r for r, item in enumerate(results, 1)
                           if item["act_code"] == case["act"] and item["section_number"] == case["number"]), 0))
    await client.close()
    n = len(ranks)
    r5 = sum(0 < x <= 5 for x in ranks) / n
    print(json.dumps(dict(n=n, ranks=ranks, recall5=r5, recall10=sum(bool(x) for x in ranks)/n,
                          precision5=r5/5, mrr10=sum(1/x for x in ranks if x)/n,
                          median_ms=statistics.median(times), p95_ms=sorted(times)[int(.95*n)],
                          missing_guard=missing), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
