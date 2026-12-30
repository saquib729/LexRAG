"""Build or verify CPU search collections without replacing the live ones."""

import argparse
import hashlib
import json
import re
import time
import uuid
from pathlib import Path

from bs4 import BeautifulSoup
from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client import QdrantClient, models
from sqlalchemy import select, update
from tokenizers import Tokenizer

from app.common.act_code_mapping import ACT_CODE_TO_NAME
from app.common.config import settings
from app.db.corpus_models.section import Section
from app.db.session import SessionLocal_corpus


MODEL = "BAAI/bge-small-en-v1.5"
CACHE = "/models/fastembed"
SOURCE = Path("/app/app/rag/data_ingestion/parsed/aaalll")
DIM = 384


def source_notes():
    notes = {}
    for file in sorted(SOURCE.glob("*_sections.json")):
        for row in json.loads(file.read_text(encoding="utf-8")):
            article = row["article"]
            if article["content"].strip():
                continue
            html = BeautifulSoup(article["html"], "html.parser")
            note = " ".join(p.get_text(" ", strip=True) for p in html.select("article.dead .repnote"))
            if note:
                notes[row["id"]] = note
    return notes


def split_body(body, tokenizer, limit):
    """Cut on original text offsets so no content disappears at model truncation."""
    offsets = tokenizer.encode(body, add_special_tokens=False).offsets
    if not offsets or limit <= 64:
        raise ValueError("Invalid section content or header length")
    start = 0
    while True:
        end = min(start + limit, len(offsets))
        if end < len(offsets):
            # Keep the next window at a word boundary.
            while end > start + limit - 25 and not body[offsets[end][0]-1].isspace():
                end -= 1
        stop = offsets[end][0] if end < len(offsets) else len(body)
        yield body[offsets[start][0]:stop].strip()
        if end == len(offsets):
            return
        start = end - 48
        while start > 0 and not body[offsets[start][0]-1].isspace() and start > end - 60:
            start -= 1


def passages(rows, notes, tokenizer):
    for row in rows:
        sid = row.section_id
        body = row.section_content.strip() or notes.get(sid)
        if not body:
            raise ValueError(f"Missing original content for {sid}")
        title = ACT_CODE_TO_NAME[row.act]
        label = "Article" if "article" in sid or row.act == "constitution" else "Section"
        header = (f"[Act: {title}\n Chapter: {row.chapter_title or ''}\n"
                  f" {label}: {row.section_number}::{row.section_title or ''}]\n\n")
        limit = 504 - len(tokenizer.encode(header, add_special_tokens=False).ids)
        parts = list(split_body(body, tokenizer, limit))
        for n, part in enumerate(parts):
            text = header + part
            length = len(tokenizer.encode(text).ids)
            if length > 512:
                raise ValueError(f"Overlong chunk in {sid}")
            payload = {key: getattr(row, key) for key in (
                "section_id", "act", "section_number", "section_title", "chapter_number",
                "chapter_title", "category_id", "category_code", "category_label",
            )}
            payload.update(document_title=title, chunk_id=f"{sid}_chunk_{n}", chunk_index=n,
                           token_count=length, text=text, is_intact_section=len(parts) == 1,
                           is_source_note=sid in notes)
            yield text, payload


def build(client, dense, sparse, name, items, *, verify_only=False):
    # A matching content signature allows a stopped build to resume without
    # mixing different source texts or models in a collection.
    spec = json.dumps([MODEL, settings.SPARSE_MODEL_NAME, items], sort_keys=True)
    signature = hashlib.sha256(spec.encode()).hexdigest()
    if not client.collection_exists(name):
        if verify_only:
            raise ValueError(f"Missing collection: {name}")
        client.create_collection(
            name, vectors_config={"dense": models.VectorParams(size=DIM, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
            metadata={"build": signature, "model": MODEL},
        )
    info = client.get_collection(name)
    if (info.config.metadata or {}).get("build") != signature:
        raise ValueError(f"{name} has a different source or model. Choose a new suffix.")
    ids = [str(uuid.uuid5(uuid.NAMESPACE_URL, name + "/" + (p.get("chunk_id") or p["act_code"])))
           for _, p in items]
    if len(set(ids)) != len(items):
        raise ValueError("Duplicate index keys")
    if verify_only:
        # A point count alone cannot detect missing text or a mismatched vector.
        expected = {key: payload for key, (_, payload) in zip(ids, items, strict=True)}
        offset = None
        while True:
            points, offset = client.scroll(
                name, offset=offset, limit=256, with_payload=True, with_vectors=True
            )
            for point in points:
                if not point.payload or point.payload != expected.pop(str(point.id), None):
                    raise ValueError(f"Unexpected point or payload: {name}/{point.id}")
                vectors = point.vector or {}
                if len(vectors.get("dense", [])) != DIM or "bm25" not in vectors:
                    raise ValueError(f"Missing or incompatible vectors: {name}/{point.id}")
            if offset is None:
                break
        if expected:
            raise ValueError(f"{name}: missing {len(expected)} points")
        print(f"{name}: verified {len(items)} payloads and vector fields")
        return
    existing = set()
    offset = None
    while True:
        points, offset = client.scroll(name, offset=offset, limit=512, with_payload=False)
        existing.update(str(p.id) for p in points)
        if offset is None:
            break
    if not existing.issubset(ids):
        raise ValueError("Unexpected IDs in target collection")
    pending = [(key, item) for key, item in zip(ids, items) if key not in existing]
    # Group similar lengths for CPU inference, then mix batches for smooth progress.
    pending.sort(key=lambda x: x[1][1].get("token_count", 0))
    batches = [pending[n:n+32] for n in range(0, len(pending), 32)]
    batches = [b for pair in zip(batches[:len(batches)//2], reversed(batches)) for b in pair] + (
        [batches[len(batches)//2]] if len(batches) % 2 else [])
    start = time.monotonic()
    done = len(existing)
    print(f"{name}: {done}/{len(items)} already present")
    for batch_number, batch in enumerate(batches, start=1):
        texts = [item[0] for _, item in batch]
        vectors = dense.embed(texts, batch_size=8)
        keywords = sparse.embed(texts)
        points = []
        for (key, (_, payload)), vector, words in zip(batch, vectors, keywords, strict=True):
            points.append(models.PointStruct(
                id=key, payload=payload,
                vector={"dense": vector.tolist(), "bm25": models.SparseVector(
                    indices=words.indices.tolist(), values=words.values.tolist())}))
        client.upsert(name, points=points, wait=True)
        done += len(batch)
        if batch_number % 4 == 0 or done == len(items) or batch_number == 1:
            print(f"{name}: {done}/{len(items)} in {time.monotonic()-start:.1f}s")
    if client.count(name, exact=True).count != len(items):
        raise RuntimeError("Unexpected point count after build")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("suffix")
    parser.add_argument("--threads", type=int, default=6)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--restore-notes", action="store_true")
    mode.add_argument("--verify-only", action="store_true",
                      help="Read back all IDs, payloads and vector fields without writing to either database")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_]+", args.suffix):
        parser.error("Use a lowercase alphanumeric suffix")
    docs, acts = (f"legal_{kind}_{args.suffix}" for kind in ("docs", "acts"))
    active = {settings.QDRANT_CORPUS_COLLECTION_NAME, settings.QDRANT_ACTS_COLLECTION_NAME}
    if not args.verify_only and {docs, acts} & active:
        parser.error("Refusing to write into an active collection")
    notes = source_notes()
    with SessionLocal_corpus() as db:
        rows = db.scalars(select(Section).order_by(Section.section_id)).all()
    if {r.act for r in rows} != set(ACT_CODE_TO_NAME):
        raise ValueError("Act registry does not match the database")
    dense = TextEmbedding(model_name=MODEL, cache_dir=CACHE, threads=args.threads,
                          providers=["CPUExecutionProvider"])
    sparse = SparseTextEmbedding(model_name=settings.SPARSE_MODEL_NAME, cache_dir=CACHE)
    tokenizer = Tokenizer.from_str(dense.model.tokenizer.to_str())
    tokenizer.no_truncation()
    tokenizer.no_padding()
    chunks = list(passages(rows, notes, tokenizer))
    registry = [(f"{code} {title}", {"act_code": code}) for code, title in sorted(ACT_CODE_TO_NAME.items())]
    print(f"{len(rows)} sections, {len(notes)} source notes, {len(chunks)} passages, {len(registry)} Acts")
    client = QdrantClient(url=settings.QDRANT_URL, timeout=120)
    try:
        build(client, dense, sparse, acts, registry, verify_only=args.verify_only)
        build(client, dense, sparse, docs, chunks, verify_only=args.verify_only)
    finally:
        client.close()
    if args.restore_notes:
        with SessionLocal_corpus.begin() as db:
            filled = 0
            for sid, note in notes.items():
                result = db.execute(update(Section).where(
                    Section.section_id == sid, Section.section_content == ""
                ).values(section_content=note))
                filled += result.rowcount
            print(f"Filled {filled} previously blank rows using original notes")


if __name__ == "__main__":
    main()
