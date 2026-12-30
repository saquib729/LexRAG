"""Isolated offline integration tests for the production stack on Docker Engine."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
LABEL = "com.docker.compose.project="
VOLUMES = {"models", "vectors", "pgdata", "caddy_data", "caddy_config"}


def run(args, *, env=None, stdin=None, check=True):
    result = subprocess.run(args, cwd=ROOT, env=env, stdin=stdin or subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode:
        raise RuntimeError("Command failed. Check the current stage and local Docker prerequisites.")
    return result.stdout.decode(errors="replace").strip()


def ids(tag, kind):
    cmd = {"container": ["ps", "-aq"], "network": ["network", "ls", "-q"],
           "volume": ["volume", "ls", "-q"]}[kind]
    return run(["docker", *cmd, "--filter", "label="+LABEL+tag]).splitlines()


def exercise(tmp, tag, port, reuse):
    print("Temporary preview project", tag, flush=True)
    for kind in ("container", "volume", "network"):
        if ids(tag, kind):
            raise RuntimeError("New project name required")
    for name in ("schema", "backend", "edge"):
        if run(["docker", "images", "-q", tag+"-"+name]):
            raise RuntimeError("Image name already in use")

    config = (ROOT/"deploy/.env.production.example").read_text()
    for role in ("ADMIN", "OWNER", "APP"):
        config = config.replace(f"PG_{role}_PASSWORD=", f"PG_{role}_PASSWORD="+secrets.token_hex(32))
    config = config.replace("PREVIEW_PORT=18080", f"PREVIEW_PORT={port}")
    config = config.replace("ALLOWED_USER_IDS=", "ALLOWED_USER_IDS=11111111-1111-4111-8111-111111111111,"
                            "22222222-2222-4222-8222-222222222222")
    path = tmp/"preview.env"
    path.write_text(config)
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    for line in config.splitlines():
        env.pop(line.split("=")[0], None)
    base = ["docker", "compose", "--env-file", path, "-p", tag, "-f", "deploy/docker-compose.prod.yaml"]
    preview = base+["-f", "deploy/docker-compose.preview.yaml"]
    fixture = preview+["-f", "deploy/tests/fixtures.yaml"]
    folder = reuse or tmp/"export"

    def dc(*args, stack=preview, stdin=None):
        return run(stack+list(args), env=env, stdin=stdin)

    for stack in (base, preview, fixture):
        dc("--profile", "maintenance", "config", "--quiet", stack=stack)
    services = json.loads(dc("config", "--format", "json"))["services"]
    bindings = [(k, p["host_ip"], int(p["published"])) for k, svc in services.items() for p in svc.get("ports", [])]
    if bindings != [("edge", "127.0.0.1", port)] or set(services["backend"]["networks"]) != {"sql", "vectors", "offline"}:
        raise RuntimeError("Unsafe preview configuration")
    try:
        def data(action):
            return run([sys.executable, "-B", "backend/scripts/production_data.py", action, folder, "--project", tag])

        if not reuse:
            print("Exporting allowlisted corpus from the local databases", flush=True)
            print(data("export"), flush=True)
        print("Building pinned images and checking both Caddy configurations", flush=True)
        dc("build", "backend", "schema", "edge")
        for file in ("Caddyfile", "Caddyfile.preview"):
            dc("run", "--rm", "-T", "--no-deps", "--entrypoint", "caddy", "edge",
               "validate", "--adapter", "caddyfile", "--config", "/etc/caddy/"+file)
        print("Initializing fresh databases and seeding offline models", flush=True)
        dc("up", "-d", "--wait", "--wait-timeout", "180", "postgres", "qdrant")
        dc("run", "--rm", "-T", "--no-deps", "schema")
        with (folder/"models.tar").open("rb") as stream:
            dc("run", "--rm", "-T", "--no-deps", "schema", "--seed", stdin=stream)
        print("Importing and comparing corpus and vectors", flush=True)
        print(data("import"), flush=True)
        print("Starting the unmodified preview", flush=True)
        start = ("up", "--no-build", "-d", "--wait", "--wait-timeout", "180")
        dc(*start)
        http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with http.open(f"http://127.0.0.1:{port}/", timeout=10) as response:
            if b'id="root"' not in response.read():
                raise RuntimeError("Root document missing")
        dc("run", "--rm", "-T", "--no-deps", "-v", str(ROOT/"backend/tests")+":/tests:ro",
           "--entrypoint", "python", "backend", "-B", "-m", "unittest", "discover", "-s", "/tests")
        print("Backend units and loopback root passed. Running simulated identities and AI", flush=True)
        dc(*start, stack=fixture)
        print(dc("exec", "-T", "backend", "python", "-B", "/probe/verify.py", stack=fixture), flush=True)
    finally:
        print("Removing only temporary resources belonging to", tag, flush=True)
        dc("down", "--timeout", "20", stack=fixture)
        for volume in ids(tag, "volume"):
            if volume in {f"{tag}_{name}" for name in VOLUMES}:
                run(["docker", "volume", "rm", volume])
        for name in ("schema", "backend", "edge"):
            run(["docker", "image", "rm", "--no-prune", tag+"-"+name+":latest"], check=False)
        if any(ids(tag, kind) for kind in ("container", "volume", "network")):
            raise RuntimeError("Check temporary resources for the printed project ID")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--export", type=Path, help="Reuse a trusted local corpus-only export")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if not 1024 <= args.port <= 65535 or args.port in (5173, 9000):
            sys.exit("Choose a separate unprivileged port")
        with closing(socket.socket()) as sock:
            sock.bind(("127.0.0.1", args.port))
        with tempfile.TemporaryDirectory(prefix="lexrag-preview-") as tmp:
            exercise(Path(tmp), "lexrag-preview-"+secrets.token_hex(6), args.port,
                     args.export.resolve() if args.export else None)
    except RuntimeError as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit("Preview stopped ("+type(error).__name__+"). Review the last completed stage.")
