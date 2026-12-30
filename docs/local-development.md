# Local development and operations

## Local setup

Use Linux or Ubuntu on WSL2 with Docker Engine, Compose and Python 3.11+ for host utilities. Node 22.12+ and Chrome support frontend tests. A GPU is optional. See [WSL installation](https://learn.microsoft.com/windows/wsl/install) and [Docker Engine for Ubuntu](https://docs.docker.com/engine/install/ubuntu/).

### New checkout

Run commands from the project root. A checkout excludes credentials, database contents, generated text and model files. **Full search requires a verified corpus and model cache.** The [browser tests](#testing) run without a database or credentials.

| Goal | What to use |
|---|---|
| Review the interface and behavior | Open the [walkthrough](../README.md#application-demo) or run the browser tests with simulated services. |
| Check the backend without live services | Use the isolated development image commands under [tests](#testing). |
| Initialize a blank local preview | Obtain an authorized corpus-only bundle with matching models and independently verified checksums. Follow [the new checkout procedure](production-deployment.md#1-local-preview-in-wsl). |
| Recover a private installation | Follow [the recovery guide](database-backup.md) with your own verified backup, original configuration and pinned images. |

The preview runs SQL migrations, seeds 47 model files and imports the corpus and vectors into fresh storage. It uses synthetic provider settings and cannot generate live Gemini answers. The default development override expects existing external volumes. Running `docker compose up` on a fresh checkout cannot reconstruct the indexed corpus.

### Development configuration

Only configure real providers for an authorized development installation. The isolated tests and local preview need no personal API keys.

1. For a new installation only, use `cp -n .env.example .env`. In the private copy set the Gemini key, Supabase URL and browser publishable key. Configure asymmetric JWT signing, email and optional Google callbacks for the local origin. Never pass an administrative key to Vite.
2. Follow [.env.example](../.env.example) for matching PostgreSQL credentials and database names in all three URLs, URL-safe random values, internal Qdrant URL and Linux UID/GID. Private recovery requires the original matching environment.
3. If the checkout lost Unix permissions, run `chmod +x backend/entrypoint.sh backend/postgres/init/01-create-corpus.sh` in Linux before using development bind mounts. Keep shell scripts in LF format.

### Existing recovered installation

For an existing four-container installation, open Ubuntu (`wsl.exe -d Ubuntu` on Windows) and verify mounts from the project root.

```bash
docker info --format '{{.ServerVersion}}'
docker compose config --quiet
docker inspect postgres qdrant --format '{{.Name}} {{index .Config.Labels "com.docker.compose.project"}} {{range .Mounts}}{{.Name}} {{.Destination}} {{end}}'
```

If Docker is inactive, run `sudo systemctl start docker` and repeat the checks. Confirm project `lexrag` and both volumes `lexrag_e_recovered_postgres` and `lexrag_e_recovered_qdrant`. **Stop if they differ.** Keep the matching private environment and automatic Compose override. The base file alone can select different databases.

```bash
docker start postgres qdrant
docker inspect postgres --format '{{.State.Health.Status}}'
# Once PostgreSQL is healthy and Qdrant is ready
python3 -B backend/scripts/check_integrity.py && docker start fastapi_backend lexrag_frontend
docker compose ps
```

Keep Ubuntu open. Allow time for model warmup, then visit [LexRAG](http://localhost:5173), [health](http://localhost:9000/health) or [interactive API docs](http://localhost:9000/docs). Development publishes 5173 and 9000 on the Docker host. Use a trusted local environment and avoid forwarding them.

To stop, finish active requests and run:

```bash
docker stop lexrag_frontend fastapi_backend
docker stop postgres qdrant
```

Repeat the start sequence to restart. Back up before rebuilding.

## Compose file layout

Compose automatically loads `docker-compose.yaml` and `docker-compose.override.yaml` from the repository root. The override selects the recovered database volumes, collection names and embedding models. Run `docker compose up -d` and `docker compose ps` only on a configured installation with the expected mounts. For an existing stopped installation, the staged startup above lets you check the data before serving requests.

The [production stack](../deploy/docker-compose.prod.yaml), [local preview overlay](../deploy/docker-compose.preview.yaml) and [integration fixtures](../deploy/tests/fixtures.yaml) resolve relative paths from `deploy/`. Select these files explicitly as described in the [deployment guide](production-deployment.md). Keep private configuration outside the release tree.

## API reference

Supply a Supabase bearer token on protected routes. The Vite proxy preserves these paths.

| Method and path | Purpose |
|---|---|
| GET / and GET /health | Metadata and liveness |
| POST /users/sync | Create a missing profile |
| POST /sessions | Send `query` to create a titled thread |
| GET /sessions | List owned conversations |
| GET /sessions/{id}/messages | Load owned history |
| PATCH /sessions/{id} | Rename with a trimmed title of 1–100 characters |
| DELETE /sessions/{id} | Remove an owned session, messages and checkpoint thread |
| POST /agent/chat | Send `query` and `thread_id`. Read streamed message, phase, tool and error events. |

The private deployment configuration defaults to an invitation-only demo and keeps readiness checks internal.

## Testing

From the root on Windows with Node.js and Chrome installed. The suite exercises the React bundle with simulated services.

```powershell
Set-Location frontend
if (!(Test-Path node_modules)) { npm.cmd ci }
npm.cmd run lint
npm.cmd test
```

For WebKit, run `npx playwright-core install webkit` from the frontend directory and set `$env:BROWSER_CHANNEL="webkit"` for the second browser. To build, set only public `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`, then run `npm.cmd run build`.

For isolated backend tests, build from the project root in Ubuntu. The build may need internet access. The test process has no network or database mounts.

```bash
docker build --target development -t lexrag-unit:local ./backend
docker run --rm --network none --read-only --tmpfs /tmp --env-file .env.example -e HOME=/tmp -e HF_HUB_OFFLINE=1 --entrypoint python lexrag-unit:local -B -m unittest discover -s tests
```

For the recovered installation only, run these in Ubuntu with the local stack running. The final index check also needs the matching parsed source files under `backend/app/rag/data_ingestion/parsed/aaalll`, excluded from the repository.

```bash
docker compose exec -T backend python -B -m unittest discover -s tests
python3 -B backend/scripts/check_integrity.py
docker compose exec -T backend python -Bu - full_v1 --verify-only < backend/scripts/index_corpus.py
```

## Previously recorded results

| Local checks | Outcome |
|---|---|
| Chrome and WebKit with simulated providers | 24/24 each, including portrait and landscape |
| Backend | 13/13 isolated unit and graph tests |
| Build | ESLint, configured Vite build and Compose validation passed |
| Private integration | Real SQL, vectors, HTTP streaming, ownership, quotas and checkpoint operations with mock identity and AI |
| Direct retrieval on 46 supported questions | 91.30% Recall@5, 95.65% Recall@10, 18.26% single-label Precision@5 |
| Ten selected missing-statute questions | All ten triggered explicit coverage feedback |

[Evaluation method, dataset and limitations](evaluation.md) · [Historical benchmark](benchmarks/runtime.json). In a prior paired local test, serving targets reduced idle memory from 1,146.9 to 950.4 MiB. The first benchmark run with distinct sections had a median retrieval time of 15.25 ms. End-to-end Gemini latency remains unmeasured.

## Project map

```text
assets/                Screenshots and video demonstrations
backend/app/agent/     LangGraph, tools, prompts and streaming
backend/app/api/       FastAPI routes
backend/app/common/    JWT validation, settings and admission controls
backend/app/db/        SQL models, sessions and release schema
backend/app/rag/       Ingestion, embeddings, search and evaluation
backend/tests/         Offline tests and retrieval benchmark
frontend/src/          React UI, auth and mobile behavior
frontend/tests/        Browser fixtures and regression tests
backend/scripts/       Integrity, indexing, backup, migration and diagnostics
deploy/                Caddy, initialization and release manifest
deploy/tests/          Offline preview runner, provider substitutes and HTTP checks
docs/                  Architecture, evidence and operations
```

Optional [CPU and CUDA diagnostics](../backend/scripts/diagnostics/cuda_check.py) use [separate dependencies](../backend/scripts/diagnostics/requirements-cuda-check.txt) and inspect only the interpreter running the script.

## Backup and troubleshooting

Run `python3 -B backend/scripts/backup.py` in Ubuntu with databases running and writes paused. Keep the whole dated folder private and encrypted off-device. See [backup and isolated recovery](database-backup.md) and the [private deployment guide](production-deployment.md). The script does not encrypt archives or back up hosted accounts.

| Symptom | Check |
|---|---|
| Missing volume | Confirm Ubuntu distribution, engine and override before starting anything. |
| Login redirects incorrectly | Check Supabase callbacks and exact browser origin. |
| Model errors | Check cache, 384 dimensions, named dense vector, BM25 and both full_v1 collections together. |
| API unavailable | Allow for migrations and model warmup. Check Docker health and free space. |
| Gemini unavailable | Check provider quota privately. A fallback title can work even during an outage. |


## Interface and implementation

A reader may describe damage to a parked car without knowing the statutory terminology. Keyword matching can miss a paraphrase. A fluent model can invent a citation. LexRAG combines semantic and lexical search and lets an agent request full provisions when a passage is incomplete. The reader still needs to check the law and the facts.

- **Research** — browse 42 Acts, follow streamed search progress and read Markdown answers with section references, tables, lists and code blocks.
- **Conversations** — create, restore, switch, rename and permanently delete owned threads. Titles use the first question and fall back to an excerpt if generation fails validation.
- **Account controls** — email signup, confirmation, login, Google OAuth, sign-out, recovery links, reauthentication and password changes.
- **Responsive UI** — drawer navigation, dynamic viewport handling, a growing composer and a return-to-bottom control.
- **Local retrieval** — CPU embeddings and database-backed memory with an offline test harness.

| Layer | Implementation |
|---|---|
| Browser | React 19, Vite, Supabase JS, fetch-based SSE reader |
| API | Python 3.12, FastAPI, Uvicorn, Pydantic, SQLAlchemy, Alembic |
| Agent | LangGraph, LangChain Google integration, Gemini 3.1 Flash-Lite |
| Search | FastEmbed, ONNX Runtime on CPU, Qdrant, reciprocal rank fusion |
| Persistence | PostgreSQL 17 for corpus, user data and LangGraph checkpoints |
| Runtime | Docker Compose, optional private Caddy preview |

### Agentic RAG workflow

A structured Gemini route decides whether to retrieve, selects categories and produces semantic and keyword queries. Routing failure falls back to the original question. LangGraph seeds the executor with retrieved context and saved messages. The executor can call `get_act`, `view_toc`, `get_section` and `search_sections`. Long context can be summarized. Gemini routes share a provider and quota.

![Agent workflow](diagrams/agent.svg)

### Hybrid search and corpus

BGE-small-en-v1.5 generates 384-dimensional dense vectors. Qdrant combines cosine and sparse BM25 rankings with reciprocal rank fusion. Initial search selects up to five distinct sections and retries without a category restriction when a filter yields no matches.

| Verified local snapshot | Count |
|---|---:|
| Acts / categories | 42 / 10 |
| Sections and articles / TOC entries | 7,958 / 7,958 |
| Passages in `legal_docs_full_v1` | 10,932 |
| Titles in `legal_acts_full_v1` | 42 |

The corpus includes 296 source notes for omissions and repeals. Act counts come from section metadata.

[Embeddings](diagrams/search.svg) · [Ingestion](diagrams/ingestion.svg) · [User query](diagrams/query.svg) · [Authentication](diagrams/auth.svg) · [Databases](diagrams/data.svg) · [Docker](diagrams/docker.svg) · [Mermaid sources](diagrams/README.md)
