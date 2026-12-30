"""WSL/Linux Docker Engine. Read-only source export and empty-target import only."""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from uuid import UUID

import backup

ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    "acts": ("act_code,act_name,created_at,updated_at", "act_code", 0),
    "sections": ("act,section_id,section_content,section_number,section_title,chapter_number,"
                 "chapter_title,chapter_section_range,category_id,category_code,category_label,"
                 "document_title,created_at,updated_at", "section_id", 7958),
    "tocs": ("act,chapter_title,chapter_section_range,chapter_start_section,chapter_end_section,"
             "section_number,section_title,section_id,section_order,created_at,updated_at", "section_id", 7958),
}
ACTS = "legal_acts_full_v1"
DOCS = "legal_docs_full_v1"
COLLECTIONS = {ACTS: 42, DOCS: 10932}
PAYLOAD = set(("section_id act section_number section_title chapter_number chapter_title category_id "
               "category_code category_label document_title chunk_id chunk_index token_count text "
               "is_intact_section is_source_note").split())
FILES = [f"{t}.csv.gz" for t in TABLES] + [f"{c}.jsonl.gz" for c in COLLECTIONS] + ["models.tar"]
VECTOR = {"dense": {"size": 384, "distance": "Cosine"}}
SPARSE = {"bm25": {"modifier": "idf"}}
MODEL = "BAAI/bge-small-en-v1.5"


class MigrationError(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise MigrationError(reason)


def sql(pg, statement, database="lexrag_corpus", data=None):
    # Fixed COPY statements and STDIN data. Never execute SQL supplied by an archive.
    mode = "off" if data is not None else "on"
    return subprocess.run(
        ["docker", "exec", "-i", "-e", f"PGOPTIONS=-c default_transaction_read_only={mode} -c timezone=UTC",
         "-e", "PGCLIENTENCODING=UTF8", pg, "sh", "-ec",
         'exec psql -U "$POSTGRES_USER" "$@"', "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
         "-d", database, "-c", statement],
        check=True, input=data or b"", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ).stdout


def source():
    for container, volume in backup.VOLUMES.items():
        require(any(m.get("Name") == volume for m in json.loads(backup.inspect(container, "{{json .Mounts}}"))),
                "Expected recovered LexRAG volumes are not attached")
    return "postgres", backup.qdrant_url("qdrant")


def destination(project):
    require(re.fullmatch(r"lexrag-(?:prod|preview|p4)(?:-[a-z0-9-]+)?", project), "Unexpected target project")
    ids = []
    for service, volume, path in (("postgres", "pgdata", backup.PGDATA), ("qdrant", "vectors", "/qdrant/storage")):
        cid = backup.docker("ps", "-q", "--filter", "label=com.docker.compose.project="+project,
                            "--filter", "label=com.docker.compose.service="+service)
        require(bool(re.fullmatch("[a-f0-9]{12}", cid)), "Expected one running database per service")
        mounts = json.loads(backup.inspect(cid, "{{json .Mounts}}"))
        require(any(m.get("Name") == f"{project}_{volume}" and m.get("Destination") == path for m in mounts),
                "Refusing unknown or development storage")
        ids.append(cid)
    return ids[0], backup.qdrant_url(ids[1])


def corpus(pg, table):
    cols, order, count = TABLES[table]
    require(int(sql(pg, f"SELECT count(*) FROM {table}")) == count, "Corpus baseline changed")
    return sql(pg, f"COPY (SELECT {cols} FROM {table} ORDER BY {order} COLLATE \"C\") TO STDOUT WITH CSV")


def api(url, method="GET", body=None):
    data = json.dumps(body, allow_nan=False).encode() if body is not None else None
    return backup.request(url, method, data)


def points(endpoint):
    offset = None
    while True:
        page = api(endpoint+"/points/scroll", "POST", dict(
            limit=128, offset=offset, with_payload=True, with_vector=True))
        yield from page["points"]
        offset = page.get("next_page_offset")
        if offset is None:
            return


def check_point(name, point):
    UUID(point["id"])
    payload, vec = point["payload"], point["vector"]
    require(set(payload) == ({"act_code"} if name == ACTS else PAYLOAD), "Unapproved payload keys")
    require(all(x is None or isinstance(x, (str, int, bool)) for x in payload.values()), "Nested payload")
    require(set(vec) == {"dense", "bm25"} and len(vec["dense"]) == 384, "Unexpected dimensions")
    sparse = vec["bm25"]
    require(set(sparse) == {"indices", "values"} and len(sparse["indices"]) == len(sparse["values"]),
            "Invalid sparse vector")
    require(all(isinstance(i, int) and i >= 0 for i in sparse["indices"]), "Invalid BM25 index")
    require(all(math.isfinite(i) for i in vec["dense"] + sparse["values"]), "Invalid vector")


def check_metadata(info):
    require(info["model"] == MODEL and re.fullmatch("[a-f0-9]{64}", info["build"]), "Model mismatch")
    return {k: info[k] for k in ("model", "build")}


def export(folder):
    pg, url = source()
    folder.mkdir(mode=0o700, exist_ok=False)
    require(int(sql(pg, "SELECT count(DISTINCT act) FROM sections")) == 42, "Act registry changed")
    for table in TABLES:
        with gzip.open(folder/f"{table}.csv.gz", "wb") as out:
            out.write(corpus(pg, table))
    for name, expected in COLLECTIONS.items():
        endpoint = url+"/collections/"+name
        cfg = api(endpoint)["config"]
        require(cfg["params"]["vectors"] == VECTOR and cfg["params"]["sparse_vectors"] == SPARSE,
                "Unexpected source vector configuration")
        with gzip.open(folder/f"{name}.jsonl.gz", "wt", encoding="utf8") as out:
            out.write(json.dumps(check_metadata(cfg["metadata"]))+"\n")
            count = 0
            for row in points(endpoint):
                check_point(name, row)
                out.write(json.dumps({k: row[k] for k in ("id", "payload", "vector")},
                                     ensure_ascii=False, allow_nan=False, separators=(",", ":"))+"\n")
                count += 1
            require(count == expected, "Point count changed")
            print(name, count, flush=True)
    with tarfile.open(folder/"models.tar", "x") as tar:
        tar.dereference = True
        for line in (ROOT/"backend/app/db/model_cache.sha256").read_text().splitlines():
            digest, filename = line.split("  ", 1)
            path = ROOT/"data/model_cache/fastembed"/filename
            require(backup.digest(path) == digest, "Model files changed")
            tar.add(path, arcname=filename, recursive=False)
    (folder/"SHA256SUMS").write_text("".join(f"{backup.digest(folder/f)}  {f}\n" for f in FILES))
    print("Corpus-only export complete. Keep SHA256SUMS independently.")


def validate(folder):
    require({p.name for p in folder.iterdir()} == set(FILES + ["SHA256SUMS"]), "Unexpected export files")
    require(all(p.is_file() and not p.is_symlink() for p in folder.iterdir()), "Unexpected export path")
    expected = "".join(f"{backup.digest(folder/f)}  {f}\n" for f in FILES)
    require((folder/"SHA256SUMS").read_text() == expected, "Checksum mismatch")


def records(file, name):
    seen = set()
    for line in file:
        row = json.loads(line)
        require(set(row) == {"id", "payload", "vector"} and row["id"] not in seen, "Unexpected point")
        check_point(name, row)
        seen.add(row["id"])
        yield row
    require(len(seen) == COLLECTIONS[name], "Unexpected collection count")


def ensure_private_empty(pg):
    for db, tables in (("lexrag_users", ("users_meta", "chat_sessions", "chat_messages", "ai_usage")),
                       ("lexrag_main", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"))):
        for table in tables:
            require(int(sql(pg, f"SELECT count(*) FROM {table}", db)) == 0, "Private tables must be empty")


def load(folder, pg, url):
    ensure_private_empty(pg)
    require(not api(url+"/collections")["collections"], "Refusing nonempty Qdrant")
    for table in TABLES:
        require(int(sql(pg, f"SELECT count(*) FROM {table}")) == 0, "Refusing nonempty PostgreSQL corpus")
    for name in COLLECTIONS:
        with gzip.open(folder/f"{name}.jsonl.gz", "rt", encoding="utf8") as f:
            metadata = check_metadata(json.loads(next(f)))
            endpoint = url+"/collections/"+name
            # Create only. Never drop, recreate, regenerate or reuse a collection.
            api(endpoint, "PUT", dict(vectors=VECTOR, sparse_vectors=SPARSE, metadata=metadata))
            batch = []
            for point in records(f, name):
                batch.append(point)
                if len(batch) == 128:
                    api(endpoint+"/points?wait=true", "PUT", {"points": batch})
                    batch = []
            if batch:
                api(endpoint+"/points?wait=true", "PUT", {"points": batch})
        print("Imported", name, flush=True)
    for table, (cols, _, _) in TABLES.items():
        with gzip.open(folder/f"{table}.csv.gz", "rb") as src:
            sql(pg, f"COPY {table} ({cols}) FROM STDIN WITH CSV", data=src.read())


def verify(folder, pg, url):
    for table in TABLES:
        with gzip.open(folder/f"{table}.csv.gz", "rb") as f:
            require(corpus(pg, table) == f.read(), "PostgreSQL content mismatch")
    require(int(sql(pg, "SELECT count(DISTINCT act) FROM sections")) == 42, "Act count mismatch")
    require(backup.collections(url) == COLLECTIONS, "Destination collections mismatch")
    for name in COLLECTIONS:
        endpoint = url+"/collections/"+name
        cfg = api(endpoint)["config"]
        require(cfg["params"]["vectors"] == VECTOR and cfg["params"]["sparse_vectors"] == SPARSE,
                "Destination vector configuration mismatch")
        with gzip.open(folder/f"{name}.jsonl.gz", "rt", encoding="utf8") as f:
            require(cfg["metadata"] == check_metadata(json.loads(next(f))), "Index metadata mismatch")
            for a, b in zip(records(f, name), points(endpoint), strict=True):
                require(a["id"] == b["id"] and a["payload"] == b["payload"], "Payload mismatch")
                for key in ("indices", "values"):
                    require(a["vector"]["bm25"][key] == b["vector"]["bm25"][key], "BM25 mismatch")
                # Cosine storage may normalize float32 again on the target CPU.
                require(all(abs(x-y) <= 1e-6 for x, y in zip(
                    a["vector"]["dense"], b["vector"]["dense"], strict=True)), "Dense mismatch")
        print("Verified", name, COLLECTIONS[name], flush=True)
    print("All allowlisted rows, payloads and vectors verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "import", "verify"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--project", default="")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "export":
            export(args.folder)
        else:
            validate(args.folder)
            pg, url = destination(args.project)
            if args.action == "import":
                load(args.folder, pg, url)
                ensure_private_empty(pg)
            verify(args.folder, pg, url)
    except MigrationError as exc:
        sys.exit(str(exc))
    except Exception as exc:
        sys.exit(f"Operation stopped ({type(exc).__name__}). Keep partial copies isolated. Retry on fresh storage.")
