"""One-off production setup. Never run with the API role or dev settings."""
import asyncio
import hashlib
from pathlib import Path
import subprocess
import sys
import tarfile

import psycopg

from app.common.config import settings


def seed_models():
    root = Path("/models/fastembed")
    expected = {path: digest for digest, path in (
        line.split("  ", 1) for line in Path(__file__).with_name("model_cache.sha256").read_text().splitlines()
    )}
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
        for member in archive:
            if not member.isfile() or member.name not in expected or member.size > 70_000_000:
                raise ValueError("Unexpected model file")
            data = archive.extractfile(member).read()
            if hashlib.sha256(data).hexdigest() != expected.pop(member.name):
                raise ValueError("Model checksum mismatch")
            path = root / member.name
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("Unexpected model path")
            path.parent.mkdir(exist_ok=True, parents=True)
            if path.exists() and path.read_bytes() == data:
                continue
            with path.open("xb") as out:
                out.write(data)
    if expected:
        raise ValueError("Incomplete model set")
    print("Verified offline CPU model files")


def uri(url):
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


async def initialize():
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    for name in ("corpus", "users"):
        subprocess.run(["alembic", "-c", f"alembic-{name}.ini", "upgrade", "head"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    async with AsyncPostgresSaver.from_conn_string(uri(settings.DATABASE_URL_MAIN)) as saver:
        await saver.setup()
    with psycopg.connect(uri(settings.DATABASE_URL_CORPUS)) as conn:
        conn.execute("GRANT SELECT ON acts, sections, tocs TO lexrag_app")
    with psycopg.connect(uri(settings.DATABASE_URL_USERS)) as conn:
        conn.execute("GRANT SELECT, INSERT ON users_meta TO lexrag_app")
        conn.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON chat_sessions, chat_messages TO lexrag_app")
        conn.execute("""CREATE TABLE IF NOT EXISTS ai_usage (
            day date PRIMARY KEY, admitted integer NOT NULL CHECK (admitted >= 0))""")
        conn.execute("GRANT SELECT, INSERT, UPDATE ON ai_usage TO lexrag_app")
    with psycopg.connect(uri(settings.DATABASE_URL_MAIN)) as conn:
        conn.execute("""GRANT SELECT, INSERT, UPDATE, DELETE ON checkpoints,
                     checkpoint_writes, checkpoint_blobs TO lexrag_app""")
    print("Schema and application grants ready")


if __name__ == "__main__":
    if not settings.production or settings.POSTGRES_USER != "lexrag_owner":
        sys.exit("Use the production schema job")
    try:
        if sys.argv[1:] == ["--seed"]:
            seed_models()
        elif len(sys.argv) == 1:
            asyncio.run(initialize())
        else:
            sys.exit("Unknown operation")
    except Exception as exc:
        sys.exit(f"Setup stopped ({type(exc).__name__}). Check schema version and private settings.")
