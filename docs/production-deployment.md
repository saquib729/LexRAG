# Deploying LexRAG privately with Docker and Caddy

The four-service configuration has been tested locally on Linux amd64 under WSL2. Public hosting, native ARM64 execution and certificate issuance remain unverified. See the [readiness checklist](#production-readiness-checklist), [image manifests](compatibility/image-manifests.csv) and [Python wheel inventory](compatibility/python-wheels.csv). These inventories record build candidates, not native execution.

| Task | Start here |
| --- | --- |
| Test the production build on Windows without publishing it | [Local preview](#1-local-preview-in-wsl) |
| Understand the credentials, quotas and demo restrictions | [Configuration](#2-configuration-reference) and [provider requirements](#3-provider-requirements) |
| Prepare a private ARM machine after approval | [OCI and SSH](#4-oci-and-ssh-after-approval) and [transfer](#5-transfer-only-the-release-files-and-public-corpus) |
| Initialize a blank target | [First boot](#6-first-boot-on-a-fresh-target) |
| Plan a later release | [DNS and HTTPS](#7-dns-and-https-after-separate-public-release-approval) |
| Run, update or recover an installation | [Operations](#8-operations-and-recovery) and [troubleshooting](#9-troubleshooting) |

## How the services fit together

| Service | Function | Isolation and limits |
| --- | --- | --- |
| `edge` | One Caddy process serves compiled React and proxies API calls to `backend:9000`. | Only service with host ports. 0.5 CPU, 384 MiB. `caddy_data` holds certificate keys and `caddy_config` holds configuration state. |
| `backend` | One Uvicorn worker with FastAPI, Gemini, LangGraph and CPU retrieval. | Private port 9000, 1.75 CPUs, 3 GiB. Read-only filesystem and `models`, temporary `/tmp`. Only this service receives the Gemini credential. |
| `postgres` | PostgreSQL 17.12, project volume `pgdata`. | Only the internal SQL network, 1 CPU, 2 GiB. |
| `qdrant` | Qdrant 1.20.3, project volume `vectors`. | Only the internal vector network, 1.25 CPUs, 3 GiB. No external API port. |
| `schema` | One-off maintenance job for Alembic, checkpoint tables, grants and verified model seeding. | Separate owner credentials. No persistent fifth server. |

CPU limits are individual ceilings. The host still shares just two OCPUs. Serving processes restart unless manually stopped. The API gets 50 seconds to drain within a 60-second shutdown window. Other services get 45 seconds. A failed health probe alone does not restart a running container. Monitor health separately.

Keep the [production file](../deploy/docker-compose.prod.yaml) and the [preview overlay](../deploy/docker-compose.preview.yaml) separate from the existing development files. Always specify the files, private environment file and project name explicitly. Never merge the development override into the release. The development addresses remain `http://localhost:5173` and `http://localhost:9000/docs`.

## 1. Local preview in WSL

**New checkout with an authorized bundle.** Skip the source container checks and start at [the preview procedure](#non-destructive-preview-that-stays-available). Use a separate Docker project on blank storage. In the first block, replace the final export command with the following two lines. Set the path to the directory containing the seven files. Compare the manifest against a trusted copy obtained separately before running the checksum command.

~~~bash
bundle="$HOME/lexrag-approved/corpus"
(cd "$bundle" && sha256sum -c SHA256SUMS)
~~~

Stop on any mismatch. Continue with the preview function and commands in order. The schema jobs run migrations and seed the model volume from `models.tar`. The import copies three PostgreSQL tables and two Qdrant collections and checks the result. Keep the bundle outside the checkout. Without this bundle or a matching authorized source installation, use [the browser tests](local-development.md#testing).

**Maintainers preparing a bundle.** The source checks below apply only to an existing installation. Export only after confirming permission to transfer both the corpus and models. Keep the full database backup private.

Use Ubuntu Bash for all shell blocks unless marked PowerShell. Start Ubuntu from PowerShell with `wsl.exe -d Ubuntu`. Docker Desktop is unnecessary. The development host needs Python 3.11+, Docker Engine, the Compose plugin with [!override support](https://docs.docker.com/reference/compose-file/merge/#replace-value) and either a verified corpus bundle or an existing source installation with its model cache. Use Docker Engine 28 or newer for [loopback port isolation](https://docs.docker.com/engine/network/port-publishing/). The tested combination was Engine 29.4.1 and Compose 5.1.3.

```bash
# Run from the project root on the existing source installation
docker info --format '{{.ServerVersion}} {{.Architecture}}'
docker compose version
docker inspect postgres qdrant --format '{{.Name}} {{.State.Status}} {{range .Mounts}}{{.Name}} {{.Destination}} {{end}}'
```

If the engine is stopped and systemd is enabled, use `sudo systemctl start docker`. Confirm both original mount names match `lexrag_e_recovered_postgres` and `lexrag_e_recovered_qdrant`. Stop if they differ. If these containers are stopped and you need a new export, start only them and wait for readiness.

```bash
docker start postgres qdrant
docker inspect postgres --format '{{.State.Health.Status}}'
python3 -B - <<'PY'
import sys
sys.path.insert(0, "backend/scripts")
import backup
print(backup.collections(backup.qdrant_url("qdrant")))
PY
```

Expect healthy PostgreSQL and counts of 10,932 and 42 for the two `_full_v1` collections, plus 320 and 42 for the older pair. No development frontend, API or index worker is needed.

### Non-destructive preview that stays available

Use a fresh Bash session at the repo root. Start with an unused port and an unused project name. These commands create private files under the Linux home directory and preserve the preview after stopping. Leave the existing local `.env` alone.

```bash
set -euo pipefail
umask 077
work=$(mktemp -d "$HOME/lexrag-preview-XXXXXXXX")
project=lexrag-preview-$(date -u +%Y%m%d%H%M%S)
cfg="$work/preview.env"
bundle="$work/corpus"
printf 'Preview directory %s\nProject %s\n' "$work" "$project"
python3 - "$cfg" <<'PY'
import secrets, sys
from pathlib import Path
s = Path("deploy/.env.production.example").read_text()
for role in ("ADMIN", "OWNER", "APP"):
    name = f"PG_{role}_PASSWORD="
    s = s.replace(name, name + secrets.token_hex(32))
with open(sys.argv[1], "x") as f:
    f.write(s)
PY
python3 -B backend/scripts/production_data.py export "$bundle"
```

Record the directory and project name privately. Environment variables exported by the shell can take precedence over the file. Start with a clean shell and use the following function to remove inherited values for this command only. It also works with the private VM preview in section 6.

```bash
preview() (
  unset COMPOSE_FILE COMPOSE_PROFILES COMPOSE_PROJECT_NAME
  while IFS='=' read -r key value; do
    if [[ $key =~ ^[A-Z][A-Z0-9_]*$ ]]; then unset "$key"; fi
  done < "$cfg"
  docker compose --env-file "$cfg" -p "$project" -f deploy/docker-compose.prod.yaml \
    -f deploy/docker-compose.preview.yaml "$@"
)
preview --profile maintenance config --quiet
preview build backend schema edge
preview up -d --wait --wait-timeout 180 postgres qdrant
preview run -T --no-deps schema </dev/null
preview run -T --no-deps schema --seed < "$bundle/models.tar"
python3 -B backend/scripts/production_data.py import "$bundle" --project "$project"
preview up -d --no-build --wait --wait-timeout 180
preview ps
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18080/
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18080/sessions
```

Open `http://127.0.0.1:18080/` on Windows. Expect 200 for the page, 401 for sessions without authentication and 404 for `/docs`. Only loopback HTTP is published. The API has no internet route in preview. The default browser values are synthetic. Do not try real sign-in. The browser itself can still request external fonts or contact the configured Supabase origin. Use the original browser fixtures for account flows. The standalone preview uses real local models and databases but cannot deliver live AI answers.

Stop with `preview stop`. Later restore the variables and function in Bash and use `preview start` for the existing services. Skip export, seeding and import on an initialized project. Keep all volumes and stopped jobs. Never substitute a previous fixture project for fresh production storage.

### Optional automated integration exercise

From the project root in WSL, `python3 -B deploy/tests/test_production.py --port 18472` creates its own isolated project, uses simulated JWT identities and Gemini output, and tests real retrieval and streaming through Caddy. It removes its own temporary project, files, test images and volumes on exit. Run it only when that automatic cleanup is permitted. To reuse a trusted export, add `--export "$bundle"`. This script is excluded from the release archive. An internet connection may be needed to build images. The fixture API has no internet access.

For the existing browser regression tests run these in PowerShell from `frontend` with the respective Playwright browsers already available.

```powershell
npm.cmd run lint
$env:BROWSER_CHANNEL = "chrome"
npm.cmd test
$env:BROWSER_CHANNEL = "webkit"
npm.cmd test
```

Use `PLAYWRIGHT_BROWSERS_PATH` if WebKit is installed outside the default location. The edge Docker build already performs the configured Vite production build.

## 2. Configuration reference

Use the [example](../deploy/.env.production.example) and the secure generation block in section 1 to make a new file outside the release directory, setting `cfg` to a previously unused path. Edit it privately on the host, use `chmod 600 "$cfg"` and keep an encrypted copy. Never use the development environment file on a server.

| Variable | Value to supply and effect |
| --- | --- |
| `PUBLIC_DOMAIN` | Keep `preview.invalid` for preview. For a later approved release supply a registered hostname alone, without scheme, port, path, spaces or trailing slash. |
| `EDGE_BIND_IP` | Default `127.0.0.1`. After public approval use the VM interface address or `0.0.0.0` for IPv4. An OCI public NAT address may not exist on the VM interface. |
| `PREVIEW_PORT` | Default `18080` on IPv4 loopback. The preview browser origin must match exactly. |
| `PG_ADMIN_PASSWORD` | Independent 64-character random hex secret for administration. |
| `PG_OWNER_PASSWORD` | Different hex secret for `lexrag_owner`, used for migrations and grants. |
| `PG_APP_PASSWORD` | Third hex secret for `lexrag_app`, with read-only corpus access and scoped writes for chat and checkpoints. Hex avoids URL escaping. |
| `SUPABASE_URL` | Dedicated project HTTPS origin on `supabase.co` with the actual lowercase project reference and no trailing slash. The browser build, CSP and JWT issuer must agree. |
| `SUPABASE_PUBLISHABLE` | Dedicated project's browser-safe publishable key only. The build rejects old JWT-shaped keys and administrative formats. |
| `GEMINI_API_KEY` | Server-only credential from an approved separate project. Preview uses a dummy. Leave billing disabled for free-only use. |
| `RELEASE_MODE` | Keep `demo`. Title and chat requests must use approved questions. `full` permits free text and needs a separate privacy decision. Invitations apply in both modes. |
| `ALLOWED_USER_IDS` | Comma-separated canonical Supabase user UUIDs. Empty denies API access for everyone. Keep these IDs private. |
| `REQUESTS_PER_MINUTE` | 60 requests per invited user per rolling minute across protected routes. |
| `AI_PER_USER_MINUTE`, `AI_GLOBAL_MINUTE` | Six admissions per user and 12 total per rolling minute. |
| `AI_DAILY_LIMIT` | 100 admissions per UTC day across all users in `lexrag_users.ai_usage`. Set 0 and recreate the API to stop new AI work. |
| `AI_CONCURRENT` | Two simultaneous generations across titles and replies, including active streams. |
| `AI_TIMEOUT_SECONDS` | 120 seconds for chat work. The title timeout is 30 seconds. |
| `MAX_QUERY_CHARS` | 2,000 characters. Caddy also caps request bodies at 32 KiB. |
| `AI_MAX_OUTPUT_TOKENS`, `AI_GRAPH_STEPS` | 2,048 tokens per generation and 16 graph recursion steps. |
| `DB_POOL_SIZE`, `EMBEDDING_THREADS` | Two idle connections per SQLAlchemy engine and two ONNX threads. Keep a single worker for cancellation and process-local limits. |
| `LOG_SIZE`, `LOG_FILES` | Docker JSON log rotation defaults to `10m` and three files per service. Protect logs and keep access logging disabled. |

The [production definition](../deploy/docker-compose.prod.yaml) supplies the remaining settings directly.

- `ENVIRONMENT=production` disables documentation endpoints and enables limits. `APP_ORIGIN` is the HTTPS origin in production or the loopback HTTP origin in preview. No cross-origin browser grants. `VITE_API_URL` is empty. `VITE_RELEASE_MODE`, `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` become public JavaScript during the build. Rebuild the edge and recreate the API when changing project or mode.
- `POSTGRES_USER` and `POSTGRES_PASSWORD` depend on the service. `POSTGRES_DB_MAIN`, `POSTGRES_DB_USERS` and `POSTGRES_DB_CORPUS` are `lexrag_main`, `lexrag_users` and `lexrag_corpus`. `DATABASE_URL_MAIN`, `DATABASE_URL_USERS` and `DATABASE_URL_CORPUS` are built per role using `postgresql+psycopg` at `postgres:5432`. The initialization SQL receives `OWNER_PASSWORD` and `APP_PASSWORD`. Editing the file alone cannot rotate an existing database password.
- `QDRANT_URL=http://qdrant:6333`, `QDRANT_INFERENCE_CUDA=false`, `QDRANT_CORPUS_COLLECTION_NAME=legal_docs_full_v1`, `QDRANT_ACTS_COLLECTION_NAME=legal_acts_full_v1` and `QDRANT_CORPUS_DENSE_VECTOR=dense`. Keep cosine 384 and BM25 IDF together.
- `DENSE_MODEL_NAME=BAAI/bge-small-en-v1.5` and `SPARSE_MODEL_NAME=Qdrant/bm25` use `/models/fastembed`. `HF_HUB_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY` and `HF_HUB_DISABLE_SYMLINKS` are enabled. The maintenance job seeds the cache. The API reads it. No DashScope, CUDA or hosted embedding key is required.

**Secret handling.** Use `config --quiet`. Expanded configuration, full container inspection, shell tracing and command arguments can disclose values. Docker administrators can read container environments. Use fresh production database, SSH and Gemini credentials. Rotate any real secret previously shared, packaged or exposed to unintended readers. Review permissions on local backups and development settings. Preserve recovery access through rotations. Keep administrative keys and any DuckDNS updater credential out of images. The browser-safe publishable value is intentionally visible and requires Supabase-side authorization.

## 3. Provider requirements

### Supabase

1. Use a dedicated project for a fresh release. Leave local accounts and callbacks in place. Enable asymmetric ES256 or RS256 [signing keys](https://supabase.com/docs/guides/auth/signing-keys) discoverable through JWKS. The server verifies signature, issuer, audience, expiry, issued-at, role, UUID and invitation. Anonymous sessions are refused.
2. Set Site URL and [allowed redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls) to the exact approved HTTPS origin, including its root callback. Registration, Google login and reset use `window.location.origin`. Preserve `http://localhost:5173` on the development project. Configure Google's authorized callback using the Supabase project's OAuth callback URL. Avoid production wildcard redirects.
3. Configure [custom SMTP](https://supabase.com/docs/guides/auth/auth-smtp) and verify the sender. Default delivery is restricted to project team addresses and currently limited to two messages an hour. Check SPF, DKIM, DMARC, delivery limits, confirmation and recovery templates, expired links and spam handling. Check mail costs separately.
4. Limiting the API to invited users does not prevent Supabase signups. Restrict signups in the dedicated project for a closed demonstration. Invite approved adults and add only those UUIDs. Test login, registration if enabled, verification, password reset, reauthentication, change password and logout with disposable accounts. Browser mocks cannot prove real mail delivery.

### Gemini and legal privacy

Google's [API terms](https://ai.google.dev/gemini-api/terms) cover professional or business use in eligible regions, restrict access by minors and require paid services for clients offered in the EEA, Switzerland or UK. Unpaid use may involve human review and product improvement. Never send sensitive, confidential or personal information through unpaid services. Recheck eligibility and terms before any external access.

Keep the invitation-only demo and its two predefined Indian contract-law questions. The server enforces the selection for both titles and answers. Screen invitees for age, geography and purpose. Document retention, deletion and abuse reporting. Begin with empty history. Never enable demo over a history of real cases without isolating prior context. Do not offer unrestricted public legal queries under the free-service assumptions.

Suggested invitation notice, alongside the existing in-app warnings

> For invited adult professionals only. Use the example questions. Keep personal details and confidential information out of questions and conversation titles. Supabase handles login. LexRAG saves conversations and research context. Gemini processes questions and relevant context. Human review may occur. Check the cited law and seek qualified advice before relying on an answer. Deleted chats may remain in retained backups.

[Gemini 3.1 Flash-Lite pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite) lists eligible free use. Check the project's actual [quota dashboard](https://ai.google.dev/gemini-api/docs/rate-limits). A new chat and its first answer use two local admissions. Routing, tools and fallback can make further model calls. Failed or cancelled work counts. Local quotas cannot guarantee a spending ceiling. The minute and concurrency counters reset on worker restart. Daily admissions persist in PostgreSQL.

## 4. OCI and SSH after approval

The following procedure applies only to an authorized private deployment. Local preview requires no cloud resources or DNS. Recheck current eligibility and prices with the provider before provisioning.

1. In the OCI home region check the current [Always Free eligibility and quotas](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm). Look for an eligible Ubuntu 24.04 **ARM64** image on one `VM.Standard.A1.Flex` with 2 OCPUs, 12 GB and a 50 GB boot volume. Check the entire tenancy's current use and the estimated bill before creating anything. In a 744-hour month this uses 1,488 of 1,500 OCPU-hours and 8,928 of 9,000 GB-hours. The combined boot and block allowance is 200 GB. A second overlapping A1 can exceed the quota.
2. Target **US$0/month** within eligible allowances. Verify storage performance, backup counts, addresses, network transfer, SMTP, Supabase and Gemini separately. No paid load balancer is needed here. Avoid paid fallbacks and trial-credit dependencies. Stop on unavailable capacity or a billable estimate. Budget alerts only warn. Idle VMs may be reclaimed. Keep an independent encrypted recovery copy.
3. Prepare an SSH key in the Linux home directory of WSL. If a suitable key exists, reuse it. Otherwise create a passphrase-protected key with an unused name.

```bash
install -d -m 700 "$HOME/.ssh"
key="$HOME/.ssh/lexrag-oci"
test ! -e "$key" && test ! -e "$key.pub" && ssh-keygen -t ed25519 -f "$key"
```

Supply only the public `.pub` file at provisioning. Use [OCI instance access guidance](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/accessinginstance.htm) and verify the first SSH host fingerprint through a trusted channel. Keep SSH TCP 22 restricted to your administrative IP or a private access path. Leave public web ingress closed for rehearsal. Never open 5173, 9000, 5432, 6333, 6334, 2019 or the preview port. Review both [OCI security rules](https://docs.oracle.com/en-us/iaas/Content/Network/Concepts/securityrules.htm) and the VM firewall. Docker-published ports can bypass ordinary host firewall assumptions.

```bash
read -rp 'Approved server IP or SSH hostname: ' host
ssh -i "$key" "ubuntu@$host"
```

Run the next block **on the new Ubuntu server**. Confirm `aarch64`, `arm64`, Ubuntu 24.04 and sufficient disk space. If Docker is already installed, inspect it first and skip installation when it meets the requirements. Avoid replacing an existing engine or managing other projects.

```bash
uname -m
dpkg --print-architecture
. /etc/os-release
printf '%s %s\n' "$ID" "$VERSION_ID"
df -h /
```

For a fresh Ubuntu 24.04 host only, configure [Docker's official apt repository](https://docs.docker.com/engine/install/ubuntu/) and install Engine, Buildx and the Compose plugin. Stop if the proposed repository files exist and review them before making changes.

```bash
set -eu
test ! -e /etc/apt/keyrings/docker.asc
test ! -e /etc/apt/sources.list.d/docker.sources
sudo apt-get update
sudo apt-get install -y ca-certificates curl python3 openssh-client
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
printf '%s\n' 'Types: deb' 'URIs: https://download.docker.com/linux/ubuntu' \
  'Suites: noble' 'Components: stable' 'Architectures: arm64' \
  'Signed-By: /etc/apt/keyrings/docker.asc' | sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker version
sudo docker compose version
```

The helper scripts invoke `docker` directly on the Linux host. Use a trusted Docker administrator. Membership of the [docker group grants root-level access](https://docs.docker.com/engine/install/linux-postinstall/). On a dedicated VM, if authorized, add the administrative Ubuntu account with `sudo usermod -aG docker ubuntu`, sign out and reconnect. Confirm `docker info`, `docker compose version`, `docker buildx inspect` and `python3 --version`. Do not make the Docker socket world writable.

## 5. Transfer only the release files and public corpus

From the project root on the source host, use the verified databases from section 1. Stop indexing and legal corpus changes. Normal account data is excluded. The export reads different stores sequentially, so they must represent the same corpus version.

- The [transfer list](../deploy/release-files.txt) names 95 individual release files, including both Docker contexts, Caddy, schema definitions, the example file and the two Python migration modules. Review it for new imports or migrations on each update. Keep the working configuration, private records, tests, evaluation datasets, full backups, source rollbacks and private keys off the VM.
- [production_data.py](../backend/scripts/production_data.py) uses [PostgreSQL COPY](https://www.postgresql.org/docs/17/sql-copy.html) in UTF-8 CSV with explicit columns. Expected rows are 7,958 sections, 7,958 TOCs and zero in the separate `acts` table. The 42 Act codes come from the sections and active Act registry. Schema and initial checkpoint metadata are generated on the destination.
- Only the two active Qdrant collections travel. Existing UUIDs, allowlisted legal payloads, named dense vectors, sparse indices and values, and model/build metadata are carried as logical records. Target verification compares every row, point and payload. Sparse values must match exactly. Dense values allow a 0.000001 absolute difference per component for cosine normalization. No embedding is regenerated.
- The [model manifest](../backend/app/db/model_cache.sha256) pins 47 files. The exported tar contains only those files. The destination refuses unexpected paths and checksum changes.
- These logical formats avoid raw amd64 database storage. The same process passed on amd64. A native ARM64 restore, model warmup and retrieval are still required. Legacy collections, local profiles, messages, passwords, hosted sessions, checkpoint history and API credentials do not belong in a clean launch.

Create a fresh private transfer directory. This example exports a new corpus. To reuse a trusted immutable package, verify its independently saved checksums and transfer the same seven files instead of re-exporting. Recheck rights to distribute the legal material and model files.

```bash
set -euo pipefail
umask 077
stage=$(mktemp -d "$HOME/lexrag-transfer-XXXXXXXX")
python3 -B backend/scripts/production_data.py export "$stage/corpus"
python3 - <<'PY'
from pathlib import Path
root = Path.cwd()
files = Path("deploy/release-files.txt").read_text().splitlines()
assert files and len(files) == len(set(files))
for item in files:
    path = Path(item)
    assert not path.is_absolute() and ".." not in path.parts
    assert path.is_file() and path.resolve() == root / path
    assert not any(part.startswith(".env") for part in path.parts) or item == "deploy/.env.production.example"
    assert path.parts[0] in {"LICENSE", "NOTICE.md", "backend", "frontend", "deploy"}
PY
tar -czf "$stage/source.tar.gz" --no-recursion --verbatim-files-from -T deploy/release-files.txt
(cd "$stage/corpus" && sha256sum -c SHA256SUMS)
(cd "$stage" && sha256sum source.tar.gz corpus/SHA256SUMS > TRANSFER.sha256)
```

Inspect `tar -tzf "$stage/source.tar.gz"` before transfer. Store a trusted copy of `TRANSFER.sha256` separately. Hash files traveling with an archive alone cannot authenticate it. Use a new, empty remote directory and the SSH variables from section 4 in the WSL shell.

```bash
release=$(date -u +%Y%m%d%H%M%S)
printf 'Release ID %s\n' "$release"
ssh -i "$key" "ubuntu@$host" "umask 077 && mkdir -p lexrag/releases && mkdir lexrag/releases/$release"
scp -i "$key" -r "$stage/source.tar.gz" "$stage/TRANSFER.sha256" "$stage/corpus" \
  "ubuntu@$host:lexrag/releases/$release/"
```

On the VM, verify the transfer manifest against your trusted copy first. Extract only the reviewed archive to an empty directory.

```bash
set -euo pipefail
umask 077
read -rp 'Release ID from WSL: ' release
[[ $release =~ ^[0-9]{14}$ ]]
work="$HOME/lexrag/releases/$release"
cd "$work"
sha256sum -c TRANSFER.sha256
(cd corpus && sha256sum -c SHA256SUMS)
mkdir app
tar --no-same-owner -xzf source.tar.gz -C app
cd app
bundle="$work/corpus"
```

## 6. First boot on a fresh target

**Use only blank project storage.** Use a stable name beginning with `lexrag-prod` for the eventual installation or `lexrag-preview-` for isolated rehearsals. The importer checks the Compose labels and exact volume names. Never reuse a fixture project or an incomplete import.

1. In the VM's extracted `app` directory set `project=lexrag-prod` and `cfg="$HOME/lexrag/production.env"`. For the first rehearsal keep synthetic settings, empty invitations and the preview overlay. Generate the file with the Python block in section 1, preserving these variable values. Reuse these same database passwords for the life of these volumes. Define the `preview` function from section 1.
2. Check `docker ps -a --filter "label=com.docker.compose.project=$project"` and `docker volume ls --filter "label=com.docker.compose.project=$project"`. Stop on unexpected resources. Confirm the selected machine is native ARM64. Do not force `linux/amd64` or install emulation.
3. Run the following from the release's `app` directory. Stop on the first failure. The schema job runs both Alembic upgrades and LangGraph setup as the owner, then grants only the required application rights. The seed job reads its tar from stdin.

```bash
preview --profile maintenance config --quiet
preview build backend schema edge
preview run -T --no-deps --entrypoint caddy edge validate --config /etc/caddy/Caddyfile.preview --adapter caddyfile </dev/null
preview up -d --wait --wait-timeout 180 postgres qdrant
preview run -T --no-deps schema </dev/null
preview run -T --no-deps schema --seed < "$bundle/models.tar"
python3 -B backend/scripts/production_data.py import "$bundle" --project "$project"
preview up -d --no-build --wait --wait-timeout 180
preview ps
preview exec -T backend python -m pip check
preview exec -T backend python -c 'import platform,onnxruntime; print(platform.machine(), onnxruntime.get_available_providers())'
preview exec -T backend python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:9000/ready",timeout=8).status)'
```

Import verifies new private tables are empty before and after copying the corpus. A repeated import is refused. For later read-only verification run `python3 -B backend/scripts/production_data.py verify "$bundle" --project "$project"`. An interrupted import is not transactional across services. Keep the partial project isolated and use new empty storage for a controlled retry. Never replace live collections, run the indexer or point the local recovery script at the VM.

Confirm real CPU inference and hybrid retrieval privately on the target with a public sample. This reads the cache and Qdrant directly without using an account, creating a chat or contacting Gemini.

```bash
preview exec -T backend python -B - <<'PY'
import asyncio
from fastembed import TextEmbedding, SparseTextEmbedding
from qdrant_client import AsyncQdrantClient
from app.common.config import settings as s
from app.rag.retrieval.retriever_main import retrieve_routed

async def check():
    opts = dict(cache_dir="/models/fastembed", providers=["CPUExecutionProvider"])
    dense = TextEmbedding(model_name=s.DENSE_MODEL_NAME, threads=s.EMBEDDING_THREADS, **opts)
    sparse = SparseTextEmbedding(model_name=s.SPARSE_MODEL_NAME, **opts)
    question = "What are the remedies for breach of contract?"
    assert len(next(dense.embed([question]))) == 384
    client = AsyncQdrantClient(url=s.QDRANT_URL)
    try:
        hits = await retrieve_routed(question, client, dense, sparse, None)
        assert hits["results"]
        print("Resolved sections", len(hits["results"]))
    finally:
        await client.close()

asyncio.run(check())
PY
```

Use an SSH tunnel from WSL to view the VM preview without opening a public application port. With default preview settings and local port 18080 free, use `ssh -i "$key" -N -L 127.0.0.1:18080:127.0.0.1:18080 "ubuntu@$host"`. Open `http://127.0.0.1:18080/`. Close the tunnel with Ctrl+C. For later authenticated end-to-end tests, use a separately authorized HTTPS staging origin with restricted ingress and provider egress. Keep the public launch blocked until all gates pass.

## 7. DNS and HTTPS after separate public release approval

Enable public ingress, live accounts and certificate issuance only after a separate release review. A public endpoint can be reached by uninvited people even if the API requires an invitation.

1. Select an owner-controlled hostname through [DuckDNS](https://www.duckdns.org/). Set its IPv4 address to the VM's public address. Remove stale IPv6 records or configure end-to-end IPv6 routing and firewall rules before advertising them. Check the name from outside the VM with `nslookup` or `dig`. For a changing address, arrange an [HTTPS update](https://www.duckdns.org/spec.jsp) on the VM. Protect the updater secret in a private service configuration and disable URL logging.
2. In the protected host environment replace the placeholder hostname, project URL, browser publishable value and server Gemini credential. Verify invitees, provider terms, SMTP, redirects and usage restrictions first. Keep `RELEASE_MODE=demo`. Confirm an external encrypted backup exists. The browser can make requests to the Supabase project independently of Docker networking.
3. In the same release directory, keep the initialized `project`, `bundle` and `cfg`. Define a second command for the base file. This command excludes the preview overlay. The production Caddy configuration can contact certificate authorities even if the host binding is loopback. Do not start the production edge during an offline rehearsal.

```bash
prod() (
  unset COMPOSE_FILE COMPOSE_PROFILES COMPOSE_PROJECT_NAME
  while IFS='=' read -r key value; do
    if [[ $key =~ ^[A-Z][A-Z0-9_]*$ ]]; then unset "$key"; fi
  done < "$cfg"
  docker compose --env-file "$cfg" -p "$project" -f deploy/docker-compose.prod.yaml "$@"
)
prod --profile maintenance config --quiet
prod build backend schema edge
prod run -T --no-deps --entrypoint caddy edge validate --config /etc/caddy/Caddyfile --adapter caddyfile </dev/null
```

4. Confirm that the project is a clean launch candidate with no fixtures or private local history. If transitioning a preview using the same project, stop the preview edge and API with `preview stop edge backend`. Leave database volumes in place. After explicit approval set `EDGE_BIND_IP` to the chosen interface, allow only TCP 80 and 443 for web traffic in OCI and on the host, and keep SSH restricted. Do not advertise HTTP/3 over UDP unless it is deliberately configured and tested. Keep all internal ports closed.
5. Start the approved release and verify DNS, certificate, redirect, routing and health. Obtain the hostname from the owner rather than reading the secret file into the shell.

```bash
prod config --quiet
prod up -d --no-build --wait --wait-timeout 180
prod ps
read -rp 'Approved public hostname: ' domain
curl -sSI "http://$domain/" | head -n 1
curl -fsS -o /dev/null -w '%{http_code}\n' "https://$domain/"
curl -sS -o /dev/null -w '%{http_code}\n' "https://$domain/sessions"
curl -sS -o /dev/null -w '%{http_code}\n' "https://$domain/docs"
```

Expect an HTTP redirect, HTTPS 200, unauthenticated 401 and hidden docs 404. Repeat from outside the VM. Verify that HTTPS resolves to the correct site and hostname without bypassing certificate verification. Caddy handles [automatic HTTPS and renewal](https://caddyserver.com/docs/automatic-https). Retain `caddy_data` across updates and restarts. The local Caddy admin API is disabled. Use a controlled edge recreation when a mounted config change needs applying.

The [shared Caddy routes](../deploy/caddy/site) preserve exact and nested `/sessions`, `/agent` and `/users` paths without stripping prefixes. Only compiled assets receive immutable caching. The HTML fallback supports React callbacks. API responses use private no-store caching. Caddy limits headers and body size, sets CSP and framing protection, and allows the existing font and Supabase origins. The production site adds HSTS. Check that arbitrary paths cannot serve private files. [Caddy streams SSE](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#streaming) and the API keeps ownership checks across generation and deletion. Test incremental arrival, cancellation, simultaneous streams, quota exhaustion, session ownership and recovery using disposable accounts.

## 8. Operations and recovery

### Health, capacity and cost

Run from the active release directory with the correct project, protected environment file and `prod` function. Use `preview` instead when operating a private preview.

```bash
prod ps
prod exec -T backend python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:9000/ready",timeout=8).status)'
prod exec -T postgres psql -X -U postgres -d lexrag_users -Atc "SELECT day, admitted FROM ai_usage ORDER BY day DESC LIMIT 7"
docker stats --no-stream $(prod ps -q)
df -h /
free -h
```

Check status after every change. Watch restart counts, 429s, request latency, TLS expiry, disk growth and free memory during long responses and backups. Report only aggregate counts. Review logs privately, without exporting full URLs, headers, SQL, questions or traces. Use the OCI budget and provider dashboards daily at launch. Compare all resources against free quotas, including outbound traffic, mail, storage and backups. Block new AI work if demand exceeds the approved budget. The app can operate independently of the development host once the VM hosts all volumes, backups, DNS updates and credentials.

### Back up a real production installation

The [original backup procedure](database-backup.md) is for the local recovered installation. Its complete snapshots include personal data. Keep those archives local. For this production version the legal corpus and index are read-only to the application. Preserve the exact verified **corpus-only release bundle** as their recovery copy. Re-verify it against the running target before each backup. If the comparison fails, stop and investigate. The bundle cannot recover changes outside its approved baseline.

Keep encrypted off-host copies of the trusted source archive and checksums, model and corpus bundle, production configuration, image digests, Caddy state and the two private data dumps below. Protect each separately. The Supabase identity project, SMTP setup, OAuth settings, DNS and provider access need independent recovery arrangements. Never package production user dumps with a clean demo export.

For this schema, take a backup before each release and on an agreed schedule. The example uses a short maintenance window to prevent a chat changing between database snapshots. Confirm the correct project and sufficient disk. The target directory must be new on protected storage. Backups contain private conversations and credential material. No automatic encryption, scheduling, remote transfer or expiry policy is configured by this example.

```bash
set -euo pipefail
umask 077
save=$(mktemp -d "$HOME/lexrag-backup-XXXXXXXX")
printf 'Backup directory %s\n' "$save"
prod stop edge
prod stop backend
python3 -B backend/scripts/production_data.py verify "$bundle" --project "$project"
prod exec -T postgres pg_dump -U postgres -Fc --data-only --no-owner --no-acl \
  -t public.users_meta -t public.chat_sessions -t public.chat_messages -t public.ai_usage \
  lexrag_users > "$save/users.dump"
prod exec -T postgres pg_dump -U postgres -Fc --data-only --no-owner --no-acl \
  -t public.checkpoints -t public.checkpoint_blobs -t public.checkpoint_writes \
  lexrag_main > "$save/main.dump"
for db in main users; do
  prod exec -T postgres pg_restore --list < "$save/$db.dump" >/dev/null
done
prod run -T --no-deps --entrypoint tar edge -czf - /data /config > "$save/caddy.tar.gz"
tar -tzf "$save/caddy.tar.gz" >/dev/null
(cd "$save" && sha256sum users.dump main.dump caddy.tar.gz > SHA256SUMS)
prod up -d --no-build --wait --wait-timeout 180
```

The Caddy archive contains private certificate material. Store it with restricted access and restore it only to the same authorized hostname. Retain a trusted copy of the checksum list separately. Keep the backup set linked to its source build, environment and schema versions. Record aggregate counts at capture. Archive listing proves readability only. Perform a restore drill on new private storage. If a command fails the example stops, so check service health and deliberately restart the known-good version after investigating. Review these table allowlists whenever the schema changes.

### Restore or roll back

1. First determine whether the goal is a clean demo or recovery of an existing production service. **A clean demo stops after the section 6 corpus import.** Never restore private history to a new public demonstration. For disaster recovery obtain authorization, preserve the original installation and stop incoming writes.
2. On a separate private host or new uniquely named Compose project, restore the exact trusted release and its immutable corpus bundle. Use the matching database major version and schema migrations. Follow section 6 only through the initial import. Keep the backend and edge stopped. The owner job recreates schema, grants, Alembic versions and LangGraph migration records. Keep the original identity project for a real recovery so account UUIDs still match.
3. For authorized production recovery only, verify the private backup against the separately trusted checksums. Confirm all seven destination data tables are empty. With `save` set to the private recovery directory and `preview` targeting the **new offline project**, restore only the data. [pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html) and [pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html) support these logical archives. Each command is transactional within its database. There is no shared transaction between them.

```bash
(cd "$save" && sha256sum -c SHA256SUMS)
preview exec -T postgres pg_restore -U postgres -d lexrag_users --data-only \
  --single-transaction --exit-on-error --no-owner --no-acl < "$save/users.dump"
preview exec -T postgres pg_restore -U postgres -d lexrag_main --data-only \
  --single-transaction --exit-on-error --no-owner --no-acl < "$save/main.dump"
python3 -B backend/scripts/production_data.py verify "$bundle" --project "$project"
```

4. If a restore fails, keep the partial target isolated. Start over with fresh storage. Compare row counts, versions, thread continuity, deletion, grants and daily limits before accepting writes. Validate auth and old-session ownership privately. Test backup recovery and a restart. Keep the previous host offline during a switch.
5. For a confirmed same-hostname disaster recovery, only on the new empty Caddy volumes before the edge starts, inspect the trusted archive paths and restore with `preview run -T --no-deps --entrypoint tar edge -xzf - -C / < "$save/caddy.tar.gz"`. Do not load live certificates into a trial. Verify HTTPS renewal separately before reopening.
6. For an application-only rollback with unchanged compatible schema, stop the current edge and backend. Use the previous trusted release directory, original project name, matching production environment and retained image versions. Rebuild the known-good images if required and start the previous release with the same storage. If schema or data have changed incompatibly, recover on fresh storage and reconcile new writes first. Keep one writer at a time.

### Updating a release

Build a new timestamped directory using the reviewed manifest, keeping the previous source and image versions. Test with a **different project** on separate storage. Check release notes and migrations and reserve space for rollback. Take and verify a backup. During the maintenance window use the original production project name and the correct configuration from the new directory. Stop the edge and backend before incompatible schema work. Build the pinned targets, run the schema job when required and recreate the changed services. Validate Caddy and all health checks. Never import a fresh corpus over a populated project. A different embedding model, vector space or index needs a separately approved migration. Do not remove volumes or prune Docker as part of an update.

## 9. Troubleshooting

| Symptom | First checks |
| --- | --- |
| Docker unavailable after Windows restart | Open the correct WSL distribution, check the daemon and original volume identities. Only start services you need. |
| Unknown `!override` tag or ports look wrong | Check the Compose plugin version, explicit files, project and effective port list. Do not expose a development port to work around it. |
| CPU architecture error or missing wheel | Confirm native CPU and manifest child. Review [the wheel list](compatibility/python-wheels.csv). Stop if ONNX cannot initialize. Avoid changing the encoder or enabling emulation. |
| Model seed fails | Verify the archive and the pinned 47-file manifest. Preserve a nonmatching cache and use fresh storage. Check Linux permissions and available space. |
| Import refuses the target | Check project name, exact Docker labels and volumes, service health and blank tables. Use `verify` if previously imported. Never force an import. |
| API unhealthy or Caddy returns 502 | Verify PostgreSQL and Qdrant first, then schema grants, model seeding, exact collection dimensions/counts and internal `/ready`. Check the API and edge share the expected network. |
| 401 or 403 | Check token expiry, system clock, signing key type, issuer, invited UUID, role, exact browser origin and permitted question. The preview API intentionally has no internet route. |
| 413, 422 or 429 | Check request bytes, question length, active streams, rolling rates and persisted UTC admissions. Wait for capacity. Do not increase caps without checking costs. |
| No email or reset returns to the wrong site | Verify custom SMTP, sender limits, templates, redirect allowlist and browser origin. Keep recovery links and fragments private. |
| Certificate issuance fails | Check A/AAAA, VM ingress, host firewall, clock, outbound connectivity and writable certificate volumes. Avoid repeated issuance retries. |
| Stream arrives all at once | Verify the response type is `text/event-stream`, the exact `/agent/chat` route and any buffering introduced by an extra proxy. Test directly through Caddy. |
| Low disk or reboot loop | Check free space, service limits and restart status. Protect all databases and backups. Account for Qdrant sparse files and image cache. |

## Production readiness checklist

### Verified locally on amd64

- [x] Separate Compose definitions, explicit build targets, health checks, isolated networks and volumes, loopback preview and private data services.
- [x] Both Caddy configurations validated. SPA fallback, asset caching, callback paths, hidden docs, 401 handling, request size limits and streaming through the local edge tested.
- [x] Corpus-only migration tested, all 10,932 passage points and 42 Act points matched, private destination tables empty before mock exercises, repeat import refused.
- [x] Mock account isolation, profile sync, rename, permanent delete, checkpoint removal, SSE, concurrent and rolling limits, persistent daily cap and SQL role checks.
- [x] Chrome and WebKit regression suites, backend units, lint, Vite build and release-only builds. Manifest inspection and ARM64 Buildx checks completed without execution.

### Before authorizing a private rehearsal

- [ ] Confirm authorization for the private deployment. Verify tenancy access, home region, free capacity, storage, budgets and network charges. Confirm the eligible audience and a clean demonstration identity project.
- [ ] Review release files, secrets, backup permissions and trusted checksums. Prepare an encrypted off-host recovery copy. Make no public DNS or ingress changes during private rehearsal.

### During the authorized private rehearsal

- [ ] Run the native ARM64 build, blank import, model warmup and retrieval test. Measure RAM, CPU and disk during startup, parallel requests, backup and recovery.

### Before any public release

- [ ] Confirm legal corpus permissions, provider terms, geography, age restrictions, privacy notice, data retention, invitation management and incident response. Approve any billing separately.
- [ ] Verify SMTP, signups, OAuth, recovery, password changes, trusted JWT issuer, isolation and real streaming with disposable eligible users and non-sensitive examples only.
- [ ] Test rejection of abusive traffic, including unauthenticated requests before token checks. Assess upstream throttling and alerting. In-app quotas apply after authentication.
- [ ] Verify native restart, backup restoration on clean storage, certificate state, monitoring, rollback and one-writer cutover. Test on physical phones as well as browsers.
- [ ] Obtain separate release approval. Confirm domain ownership, least-privilege firewall rules, HTTPS redirect, renewal, security headers, hidden internal ports and external health. Keep the launch closed if any required check fails.
