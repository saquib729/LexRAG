# LexRAG — Agentic RAG-Based Indian Legal Research Assistant

![Docker](https://img.shields.io/badge/local-Docker-116891) ![Python](https://img.shields.io/badge/Python-3.12-28597e) ![React](https://img.shields.io/badge/React-19-15675d) ![MIT](https://img.shields.io/badge/license-MIT-526474)

LexRAG combines hybrid search across **42 Indian Acts** with a LangGraph agent that can look up full sections before answering. Readers can inspect section references and return to saved research threads. It runs locally through Docker. Supabase handles authentication and Gemini handles language tasks. **There is no public deployment.**

[Walkthrough](#walkthrough) · [Tests](#tests-and-evaluation) · [Local setup](#local-setup) · [Architecture](docs/architecture.md) · [Evaluation](docs/evaluation.md) · [Recovery](docs/database-backup.md)

![LexRAG dashboard with the Acts library, new chat control and question composer](assets/screenshots/dashboard.png)

*Main dashboard from an earlier local build. The interface shows 41 Acts. The [verified corpus](#hybrid-search-and-corpus) contains 42.*

## Why build it?

A reader may describe damage to a parked car without knowing the statutory terminology. Keyword matching can miss a paraphrase. A fluent model can invent a citation. LexRAG combines semantic and lexical search and lets an agent request full provisions when a passage is incomplete. The reader still needs to check the law and the facts.

- **Research** — browse 42 Acts, follow streamed search progress and read Markdown answers with section references, tables, lists and code blocks.
- **Conversations** — create, restore, switch, rename and permanently delete owned threads. Titles use the first question and fall back to an excerpt if generation fails validation.
- **Account controls** — email signup, confirmation, login, Google OAuth, sign-out, recovery links, reauthentication and password changes.
- **Responsive UI** — drawer navigation, dynamic viewport handling, a growing composer and a return-to-bottom control.
- **Local retrieval** — CPU embeddings and database-backed memory with an offline test harness.

## Walkthrough

These desktop captures show LexRAG running locally. Browser controls, account details, password entry and unrelated conversation titles have been hidden. Select either thumbnail or its link to open the silent MP4. If a preview is unavailable, download the file to play it locally.

| Login and authentication | Legal research workflow |
|---|---|
| [![Sign-in form with email and password fields](assets/screenshots/login.png)](assets/videos/login-demo.mp4) | [![Generated response with section lookups and citations from the Motor Vehicles Act](assets/screenshots/response.png)](assets/videos/workflow-demo.mp4) |
| [Login demo · 32 seconds](assets/videos/login-demo.mp4) | [Complete workflow · 1 minute 8 seconds](assets/videos/workflow-demo.mp4) |
| Sign in, open the password settings and sign out. | Follow a question from retrieval to a cited answer, then manage the conversation and browse the Acts library. |

### Inside the research recording

The question is **“Can traffic police take away my bike keys?”** The response thumbnail is a frame from the recording. The generated answer illustrates how the interface presents sources. Check the current law independently before relying on it.

| Time | What to look for |
|---|---|
| 0:03 | LexRAG displays the submitted question and starts retrieval. |
| 0:33 | The agent searches the Motor Vehicles Act, opens its table of contents and requests individual sections. |
| 0:48 | The answer streams into the conversation with references to sections 206 and 207. |
| 0:54 | The conversation menu opens, followed by the rename field and deletion confirmation. |
| 1:02 | The Acts library opens with legislation grouped by subject. |

### Mobile interface and additional controls

These browser tests use a synthetic account and simulated responses. The mobile views show emulated screen sizes. [Registration](docs/media/registration.png) and [password settings](docs/media/password.png) are also available.

| Mobile research | Navigation drawer |
|---|---|
| <img src="docs/media/mobile.png" width="285" alt="Mobile research conversation"> | <img src="docs/media/drawer.png" width="285" alt="Mobile conversation history drawer"> |

## Architecture and stack

![System architecture](docs/diagrams/system.svg)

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

![Agent workflow](docs/diagrams/agent.svg)

### Hybrid search and corpus

BGE-small-en-v1.5 generates 384-dimensional dense vectors. Qdrant combines cosine and sparse BM25 rankings with reciprocal rank fusion. Initial search selects up to five distinct sections and retries without a category restriction when a filter yields no matches.

| Verified local snapshot | Count |
|---|---:|
| Acts / categories | 42 / 10 |
| Sections and articles / TOC entries | 7,958 / 7,958 |
| Passages in `legal_docs_full_v1` | 10,932 |
| Titles in `legal_acts_full_v1` | 42 |

The corpus includes 296 source notes for omissions and repeals. Act counts come from section metadata.

[Embeddings](docs/diagrams/search.svg) · [Ingestion](docs/diagrams/ingestion.svg) · [User query](docs/diagrams/query.svg) · [Authentication](docs/diagrams/auth.svg) · [Databases](docs/diagrams/data.svg) · [Docker](docs/diagrams/docker.svg) · [Mermaid sources](docs/diagrams/README.md)

## Local setup

Use Linux or Ubuntu on WSL2 with Docker Engine, Compose and Python 3.11+ for host utilities. Node 22.12+ and Chrome support frontend tests. A GPU is optional. See [WSL installation](https://learn.microsoft.com/windows/wsl/install) and [Docker Engine for Ubuntu](https://docs.docker.com/engine/install/ubuntu/).

### New checkout

Run commands from the project root. A checkout excludes credentials, database contents, generated text and model files. **Full search requires a verified corpus and model cache.** The [browser tests](#tests-and-evaluation) run without a database or credentials.

| Goal | What to use |
|---|---|
| Review the interface and behavior | Open the [walkthrough](#walkthrough) or run the browser tests with simulated services. |
| Check the backend without live services | Use the isolated development image commands under [tests](#tests-and-evaluation). |
| Initialize a blank local preview | Obtain an authorized corpus-only bundle with matching models and independently verified checksums. Follow [the new checkout procedure](docs/production-deployment.md#1-local-preview-in-wsl). |
| Recover a private installation | Follow [the recovery guide](docs/database-backup.md) with your own verified backup, original configuration and pinned images. |

The preview runs SQL migrations, seeds 47 model files and imports the corpus and vectors into fresh storage. It uses synthetic provider settings and cannot generate live Gemini answers. The default development override expects existing external volumes. Running `docker compose up` on a fresh checkout cannot reconstruct the indexed corpus.

### Development configuration

Only configure real providers for an authorized development installation. The isolated tests and local preview need no personal API keys.

1. For a new installation only, use `cp -n .env.example .env`. In the private copy set the Gemini key, Supabase URL and browser publishable key. Configure asymmetric JWT signing, email and optional Google callbacks for the local origin. Never pass an administrative key to Vite.
2. Follow [.env.example](.env.example) for matching PostgreSQL credentials and database names in all three URLs, URL-safe random values, internal Qdrant URL and Linux UID/GID. Private recovery requires the original matching environment.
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
python3 -B scripts/check_integrity.py && docker start fastapi_backend lexrag_frontend
docker compose ps
```

Keep Ubuntu open. Allow time for model warmup, then visit [LexRAG](http://localhost:5173), [health](http://localhost:9000/health) or [interactive API docs](http://localhost:9000/docs). Development publishes 5173 and 9000 on the Docker host. Use a trusted local environment and avoid forwarding them.

To stop, finish active requests and run:

```bash
docker stop lexrag_frontend fastapi_backend
docker stop postgres qdrant
```

Repeat the start sequence to restart. Back up before rebuilding.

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

## Tests and evaluation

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
python3 -B scripts/check_integrity.py
docker compose exec -T backend python -Bu - full_v1 --verify-only < scripts/index_corpus.py
```

| Local checks | Outcome |
|---|---|
| Chrome and WebKit with simulated providers | 24/24 each, including portrait and landscape |
| Backend | 13/13 isolated unit and graph tests |
| Build | ESLint, configured Vite build and Compose validation passed |
| Private integration | Real SQL, vectors, HTTP streaming, ownership, quotas and checkpoint operations with mock identity and AI |
| Direct retrieval on 46 supported questions | 91.30% Recall@5, 95.65% Recall@10, 18.26% single-label Precision@5 |
| Ten selected missing-statute questions | All ten triggered explicit coverage feedback |

[Evaluation method, dataset and limitations](docs/evaluation.md) · [Historical benchmark](docs/benchmarks/runtime.json). In a prior paired local test, serving targets reduced idle memory from 1,146.9 to 950.4 MiB. The first benchmark run with distinct sections had a median retrieval time of 15.25 ms. End-to-end Gemini latency remains unmeasured.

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
scripts/               Integrity, backup, migration and rehearsal
deploy/                Caddy, initialization and release manifest
tests/production/      Isolated provider substitutes and HTTP checks
docs/                  Architecture, evidence and operations
```

Optional [CPU and CUDA diagnostics](scripts/diagnostics/cuda_check.py) use [separate dependencies](scripts/diagnostics/requirements-cuda-check.txt) and inspect only the interpreter running the script.

## Backup and troubleshooting

Run `python3 -B scripts/backup.py` in Ubuntu with databases running and writes paused. Keep the whole dated folder private and encrypted off-device. See [backup and isolated recovery](docs/database-backup.md) and the [private deployment guide](docs/production-deployment.md). The script does not encrypt archives or back up hosted accounts.

| Symptom | Check |
|---|---|
| Missing volume | Confirm Ubuntu distribution, engine and override before starting anything. |
| Login redirects incorrectly | Check Supabase callbacks and exact browser origin. |
| Model errors | Check cache, 384 dimensions, named dense vector, BM25 and both full_v1 collections together. |
| API unavailable | Allow for migrations and model warmup. Check Docker health and free space. |
| Gemini unavailable | Check provider quota privately. A fallback title can work even during an outage. |

## Limitations and next steps

Questions and context can leave the computer through Gemini. Keep confidential case details out of the application. The corpus is a snapshot. Selected missing Acts are recognized by name. Other unsupported requests can still receive incorrect responses. Priorities include independent legal annotation, citation checking, live provider tests and encrypted recovery drills. Browser emulation does not establish physical device support. Native ARM64 validation and public hosting with HTTPS remain future work.

## Attribution and license

[MIT license](LICENSE) · Copyright © 2026 Saquib Akhtar. Credit to Satyam Kumar for the [original LexRag reference project](https://github.com/satkr22/LexRag) and its [MIT notice](https://github.com/satkr22/LexRag/blob/main/LICENSE). The reference project also uses LangGraph and hybrid retrieval for statutory research. Subsequent work here includes recovery and validation of a 42-Act index, responsive navigation, CPU inference optimizations, private deployment tooling and an offline evaluation suite. The repository excludes the index itself. See [notices](NOTICE.md).

## Legal disclaimer

LexRAG is a research aid. It does not provide legal advice. Verify the full current provision and consult a qualified professional before acting.
