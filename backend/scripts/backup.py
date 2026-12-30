"""LexRAG database backup and non-overwriting restore. Run from Ubuntu in WSL."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import uuid


HERE = Path(__file__).resolve().parent
VOLUMES = {
    "postgres": "lexrag_e_recovered_postgres",
    "qdrant": "lexrag_e_recovered_qdrant",
}
PGDATA = "/var/lib/postgresql/data"
FILES = ["postgres.tar.gz", "qdrant.snapshot", "manifest.json", "images.yaml", "restore.py"]
# Never send local database requests to an HTTP proxy.
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def docker(*args, **kwargs):
    return subprocess.check_output(["docker", *args], **kwargs).decode().strip()


def inspect(container, field):
    return docker("inspect", "--format", field, container)


def image_for(container):
    image = inspect(container, "{{.Image}}")
    refs = docker("image", "inspect", "--format", "{{json .RepoDigests}}", image)
    return json.loads(refs)[0]


def qdrant_url(container):
    networks = json.loads(inspect(container, "{{json .NetworkSettings.Networks}}"))
    addr = next(net["IPAddress"] for net in networks.values() if net.get("IPAddress"))
    return "http://" + addr + ":6333"


def request(url, method="GET", data=None):
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with http.open(req, timeout=300) as response:
        return json.load(response)["result"]


def collections(url):
    counts = {}
    for item in request(url + "/collections")["collections"]:
        name = item["name"]
        endpoint = url + "/collections/" + urllib.parse.quote(name, safe="")
        counts[name] = request(endpoint + "/points/count", "POST", b'{"exact":true}')["count"]
    return counts


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def snapshot(url, path):
    info = request(url + "/snapshots?wait=true", "POST")
    location = url + "/snapshots/" + urllib.parse.quote(info["name"], safe="")
    with http.open(location, timeout=600) as src, path.open("xb") as dst:
        shutil.copyfileobj(src, dst)
        dst.flush()
        os.fsync(dst.fileno())
    if path.stat().st_size != info["size"] or (info.get("checksum") and digest(path) != info["checksum"]):
        raise RuntimeError("Qdrant snapshot download failed verification")
    # Only clear the temporary server copy created in this call.
    request(location + "?wait=true", "DELETE")


def backup():
    project = HERE.parent.parent
    if not (project / "docker-compose.override.yaml").is_file():
        raise SystemExit("Run the project copy of backend/scripts/backup.py to create a backup.")
    images = {}
    for service, volume in VOLUMES.items():
        mounts = json.loads(inspect(service, "{{json .Mounts}}"))
        if not any(m.get("Name") == volume for m in mounts):
            raise SystemExit(f"{service} is not using {volume}. Check the running project.")
        images[service] = image_for(service)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S_UTC")
    root = project.parent / "LexRAG Backups"
    folder = root / (stamp + ".partial")
    folder.mkdir(mode=0o700, parents=True)
    print("Backing up PostgreSQL ...", flush=True)
    pg_vars = docker("exec", "postgres", "printenv", "POSTGRES_USER", "POSTGRES_DB_MAIN",
                     "POSTGRES_DB_CORPUS", "POSTGRES_DB_USERS").splitlines()
    with (folder / "postgres.tar.gz").open("xb") as out:
        subprocess.run(["docker", "exec", "-u", "postgres", "postgres", "pg_basebackup",
                        "-U", pg_vars[0], "-D", "-", "-Ft", "-z", "-X", "fetch", "-c", "fast"],
                       stdout=out, check=True)
        out.flush()
        os.fsync(out.fileno())
    print("Taking a full Qdrant snapshot ...", flush=True)
    url = qdrant_url("qdrant")
    counts = collections(url)
    snapshot(url, folder / "qdrant.snapshot")
    manifest = {"created": stamp, "images": images, "postgres": pg_vars, "collections": counts}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (folder / "images.yaml").write_text("services:\n" + "".join(
        f"  {service}:\n    image: {image}\n" for service, image in images.items()))
    shutil.copyfile(__file__, folder / "restore.py")
    shutil.copyfile(project / "docs" / "database-backup.md", folder / "READ-ME.md")
    (folder / "SHA256SUMS").write_text("".join(f"{digest(folder / f)}  {f}\n" for f in FILES))
    restore(folder, test=True)
    destination = root / stamp
    if destination.exists():
        raise SystemExit("Destination already exists. The verified copy is in " + str(folder))
    folder.rename(destination)
    print("Verified backup:", destination)


def wait_ready(container, probe):
    for _ in range(120):
        if inspect(container, "{{.State.Running}}") != "true":
            raise RuntimeError("Test server failed to start: " + docker("logs", "--tail", "8", container))
        try:
            if probe():
                return
        except (OSError, subprocess.CalledProcessError):
            pass
        time.sleep(1)
    raise RuntimeError("Timed out starting " + container)


def restore(folder, test):
    checksums = "".join(f"{digest(folder / f)}  {f}\n" for f in FILES)
    if checksums != (folder / "SHA256SUMS").read_text():
        raise SystemExit("Checksum mismatch. No volumes were created.")
    meta = json.loads((folder / "manifest.json").read_text())
    pg, qd = (meta["images"][key] for key in ("postgres", "qdrant"))
    if not re.fullmatch(r"postgres@sha256:[a-f0-9]{64}", pg) or not re.fullmatch(
            r"qdrant/qdrant@sha256:[a-f0-9]{64}", qd):
        raise SystemExit("Unexpected image in backup")
    tag = "lexrag-recovery-" + uuid.uuid4().hex[:12]
    volumes = {k: tag + "-" + k for k in VOLUMES} if test else VOLUMES
    existing = set(docker("volume", "ls", "-q").splitlines())
    if existing.intersection(volumes.values()):
        raise SystemExit("Existing volume detected. Restore refused. Use --check for an isolated test.")
    print("Checking a temporary restore ..." if test else "Restoring new volumes ...", flush=True)
    with ExitStack() as cleanup:
        for volume in volumes.values():
            docker("volume", "create", "--label", "lexrag.restore=" + tag, volume)
            if docker("volume", "inspect", "--format", '{{index .Labels "lexrag.restore"}}', volume) != tag:
                raise RuntimeError("Volume belongs to another process")
            if test:
                cleanup.callback(docker, "volume", "rm", volume)
        pg_mount = volumes["postgres"] + ":" + PGDATA
        with (folder / "postgres.tar.gz").open("rb") as archive:
            docker("run", "--rm", "-i", "--network", "none", "-v", pg_mount,
                   "--entrypoint", "sh", pg, "-ec",
                   'cd "$PGDATA"; test -z "$(ls -A)"; tar -xzf -; chmod 700 .; '
                   'chown postgres:postgres .; pg_verifybackup .', stdin=archive)
        pg_id = docker("run", "-d", "--network", "none", "-v", pg_mount, pg)
        cleanup.callback(docker, "rm", "-v", pg_id)
        cleanup.callback(docker, "stop", "--timeout", "60", pg_id)
        user, main, corpus, users = meta["postgres"]

        def sql(db, statement):
            return docker("exec", pg_id, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                          "-U", user, "-d", db, "-c", statement)

        wait_ready(pg_id, lambda: "accepting connections" in docker(
            "exec", pg_id, "pg_isready", "-U", user, "-d", main, stderr=subprocess.DEVNULL))
        wait_ready(pg_id, lambda: sql(main, "SELECT NOT pg_is_in_recovery()") == "t")
        sql(main, "SELECT count(*) FROM checkpoints")
        sql(users, "SELECT count(*) FROM chat_messages")
        rows = sql(corpus, "SELECT count(*), count(DISTINCT act) FROM sections")
        print("PostgreSQL verified. Sections and Acts:", rows, flush=True)

        network = docker("network", "create", "--internal", tag)
        cleanup.callback(docker, "network", "rm", network)
        qd_id = docker("run", "-d", "--network", network, "-v", volumes["qdrant"] + ":/qdrant/storage",
                       "-v", str(folder / "qdrant.snapshot") + ":/restore/backup.snapshot:ro",
                       qd, "./qdrant", "--disable-telemetry", "--storage-snapshot", "/restore/backup.snapshot")
        cleanup.callback(docker, "rm", "-v", qd_id)
        cleanup.callback(docker, "stop", "--timeout", "60", qd_id)
        url = qdrant_url(qd_id)
        wait_ready(qd_id, lambda: collections(url) == meta["collections"])
        print("Qdrant verified:", meta["collections"], flush=True)
    print("Test volumes removed." if test else "Volumes restored. Start LexRAG from the project folder.")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Test this backup using disposable Docker volumes")
    group.add_argument("--restore", action="store_true", help="Restore only into absent LexRAG volumes")
    args = parser.parse_args()
    if args.check or args.restore:
        restore(HERE, test=args.check)
    elif Path(__file__).name == "restore.py":
        parser.print_help()
    else:
        backup()
