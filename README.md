# LexRAG

LexRAG is an AI-powered research assistant for Indian legislation. It uses agentic retrieval-augmented generation (RAG) to find relevant statutory provisions, look up full sections and stream answers with legal references. The application runs locally through Docker.

> **Legal disclaimer** — LexRAG is a research aid. Verify the current statutory text and consult a qualified professional before acting on an answer.

## Application demo

**“Can traffic police take away my bike keys?”** Follow this question from the first search to a cited response. The workflow recording shows LexRAG looking up sections 206 and 207 of the Motor Vehicles Act, then opening the conversation controls and Acts library.

| [Login and account controls · 32 seconds](assets/videos/login-demo.mp4) | [Complete research workflow · 1 minute 8 seconds](assets/videos/workflow-demo.mp4) |
|---|---|
| [![LexRAG sign-in screen](assets/screenshots/login.png)](assets/videos/login-demo.mp4) | [![Section lookups and the beginning of the generated answer](assets/screenshots/response.png)](assets/videos/workflow-demo.mp4) |

Select either preview to open the silent MP4. If GitHub offers no preview, use **Download raw file**. Both recordings show the running application with personal details hidden. [Recording timeline and additional examples](docs/demonstrations.md)

## Screenshots

![Dashboard with the Acts library, conversation controls and question composer](assets/screenshots/dashboard.png)

The dashboard capture shows an earlier build with 41 Acts. The verified local corpus contains **42 Acts**. The mobile views below use a test account and simulated responses in an emulated browser.

| Research conversation | Navigation drawer |
|---|---|
| <img src="assets/examples/mobile.png" width="255" alt="Mobile research conversation"> | <img src="assets/examples/drawer.png" width="255" alt="Mobile conversation history drawer"> |

## Key features

- **Statutory research** — Browse Acts by subject, ask a question in everyday language and inspect the provisions behind the answer.
- **Streaming answers** — Follow search progress, read section references and ask follow-up questions in the same thread.
- **Conversation history** — Resume, rename or permanently delete conversations. LexRAG suggests a title from the first question.
- **Account management** — Register, verify email, sign in with Google, recover access and change passwords.
- **Responsive interface** — Use the navigation drawer, expanding question box and return-to-bottom control on narrow screens.

## Technology stack

| Layer | Technologies |
|---|---|
| Interface | React 19, Vite, Supabase Auth, server-sent events |
| API and agent | Python, FastAPI, LangGraph, Gemini |
| Retrieval | BGE-small-en-v1.5, ONNX Runtime, BM25, Qdrant |
| Storage and runtime | PostgreSQL 17, Docker Compose, Caddy for private previews |

## System architecture

![React connects to Supabase and FastAPI. LangGraph uses Gemini, Qdrant and PostgreSQL.](docs/diagrams/system.svg)

[Architecture and data flow](docs/architecture.md) · [Eight diagrams](docs/diagrams/README.md) · [API reference](docs/local-development.md#api-reference)

### Agentic RAG workflow

1. A router identifies the legal subject and prepares semantic and keyword searches.
2. Qdrant combines dense and sparse rankings. The agent receives the highest-ranked distinct sections and the conversation history.
3. The agent can inspect an Act, read its table of contents, request a complete provision or search again before answering.

[View the agent workflow](docs/diagrams/agent.svg) · [Explore hybrid retrieval](docs/diagrams/search.svg)

## Retrieval and evaluation

The indexed snapshot spans **42 Acts**, **10 categories**, **7,958 legal records** and **10,932 passages**. On 46 questions with a known target provision, direct retrieval found the target in the first five results for 42 questions and in the first ten for 44.

| Recall@5 | Recall@10 | Single-label precision@5 |
|---:|---:|---:|
| 91.30% | 95.65% | 18.26% |

These scores measure retrieval. The legal accuracy of generated answers remains unmeasured. [Evaluation protocol, dataset and results](docs/evaluation.md)

## Local installation

Use Docker Engine and Compose on Linux or Ubuntu under WSL2. A fresh checkout supports [isolated tests](docs/local-development.md#testing). Full search requires a separately supplied corpus and compatible model cache.

For an existing installation with verified volumes, model cache and private configuration, run these commands from the repository root.

```bash
docker compose up -d
docker compose ps
```

Open [LexRAG locally](http://localhost:5173) after the services are ready. See [startup and recovery checks](docs/local-development.md#existing-recovered-installation) or [prepare a clean local preview](docs/production-deployment.md#1-local-preview-in-wsl).

### Environment configuration

Use [.env.example](.env.example) for development. Keep the real `.env` private and preserve the credentials associated with existing databases. The [configuration guide](docs/local-development.md#development-configuration) covers Gemini, Supabase and PostgreSQL.

### Testing

The browser suite uses simulated providers. The backend suite runs in an isolated container. [Build and test commands](docs/local-development.md#testing) · [Backup and recovery](docs/database-backup.md) · [Deployment guide](docs/production-deployment.md)

## Limitations

The corpus is a snapshot and may omit relevant law. Generated citations and answers can be incorrect. Questions and context may be sent to Gemini, so keep confidential case details out of the application. Physical phone testing, native ARM64 validation and public hosting remain pending.

## License and acknowledgements

[MIT license](LICENSE) · Copyright © 2026 Saquib Akhtar. Credit to Satyam Kumar for the [original LexRag reference project](https://github.com/satkr22/LexRag) and its [MIT notice](https://github.com/satkr22/LexRag/blob/main/LICENSE). The reference project also uses LangGraph and hybrid retrieval for statutory research. Subsequent work here includes recovery and validation of a 42-Act index, responsive navigation, CPU inference optimizations, private deployment tooling and an offline evaluation suite. The repository excludes the index itself. See [notices](NOTICE.md).
