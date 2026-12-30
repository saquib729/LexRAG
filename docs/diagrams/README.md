# LexRAG technical diagrams

The [architecture notes](../architecture.md) map these flows to code. The SVG copies are rendered from the Mermaid blocks below. Dotted relationships across stores are application conventions.

## System architecture

[Open standalone SVG](system.svg)

```mermaid
flowchart TB
    Web["React UI · Vite"] -->|sign in| Auth["Supabase Auth"]
    Web -->|bearer token| API["FastAPI"]
    API -. signing keys .-> Auth
    API -->|profiles and chats| PG[("PostgreSQL")]
    API --> Agent["LangGraph + search"]
    Agent <-->|routing and generation| AI["Gemini"]
    Agent -->|corpus and memory| PG
    Agent --> Local["FastEmbed · ONNX CPU"]
    Local --> Q[("Qdrant")]
    API -->|SSE| Web
```

## Agentic RAG and LangGraph

[Open standalone SVG](agent.svg)

```mermaid
flowchart TD
    Q["First or follow-up question"] --> Scope{"Known missing Act?"}
    Scope -->|yes| Gap["Explain coverage gap"]
    Scope -->|no| Route["Structured query routing"]
    Route -->|legal or fallback| R["Hybrid retrieval"]
    R -->|index failure| Retry["Request retry"]
    R -->|context or empty| Seed["Seed turn with search result"]
    Route -->|conversational| Seed
    Seed --> E["Executor"]
    E --> D{"Route executor state"}
    D -->|tool calls| Tools["get_act · view_toc · get_section · search_sections"]
    Tools --> E
    D -->|context threshold| Compress["Summarize memory"]
    Compress --> Done["End graph turn"]
    D -->|answer or iteration cap| Done
```

## Legal document ingestion

[Open standalone SVG](ingestion.svg)

```mermaid
flowchart TD
    HTML["Statutory HTML"] --> Parse["Scrape · parse · merge"]
    Parse --> PG[("Sections + TOCs")]
    Parse --> Notes["Parsed source notes"]
    PG --> Index["scripts/index_corpus.py"]
    Notes --> Index
    Index --> Split["Section chunks and metadata"]
    Split --> Model["BGE-small + BM25"]
    Model --> Docs[("Passage index")]
    Index --> Acts[("Act title index")]
    Parse -. legacy pipeline .-> Old["Separate chunker and server embedder"]
```

## Embeddings and hybrid search

[Open standalone SVG](search.svg)

```mermaid
flowchart TD
    Query["Routed terms or original question"] --> Dense["BGE-small · 384 dimensions"]
    Query --> Sparse["BM25 · sparse terms"]
    Filter["Optional category filter"] --> Cos["Cosine candidates"]
    Filter --> Lex["BM25 with IDF"]
    Dense --> Cos
    Sparse --> Lex
    Cos --> RRF["Reciprocal rank fusion"]
    Lex --> RRF
    RRF --> U["Keep first hit per section ID"]
    U --> Top["Up to five sections for initial context"]
    Top -->|incomplete text| Tool["Executor may request full section"]
```

## User query lifecycle

[Open standalone SVG](query.svg)

```mermaid
sequenceDiagram
    participant UI as Browser
    participant API as FastAPI
    participant DB as PostgreSQL
    participant A as Agent service
    opt First turn only
        UI->>API: POST /sessions with question
        API->>DB: Save new UUID and checked title
        API-->>UI: Session ID and title
    end
    UI->>API: POST /agent/chat with thread ID
    API->>DB: Check owner, lock thread and save question
    API->>A: Run query in this thread
    loop Streaming
        A-->>API: Phase, tool or message
        API-->>UI: Server-sent event
    end
    alt Complete answer
        API->>DB: Save assistant text
    else Failed stream
        API-->>UI: Error event
    end
```

## Authentication and ownership

[Open standalone SVG](auth.svg)

```mermaid
sequenceDiagram
    participant B as React
    participant S as Supabase
    participant A as FastAPI
    participant P as PostgreSQL
    B->>S: Email sign-in or Google OAuth
    S-->>B: Session after authentication
    B->>A: Bearer token and profile sync
    A->>S: Obtain signing keys when needed
    A->>A: Validate JWT and production invitation
    A->>P: Create missing profile
    B->>A: Authenticated session request
    A->>P: Restrict query to token subject
    P-->>A: Owned records
    A-->>B: Response
    opt Password recovery
        B->>S: Send reset link to allowed origin
        S-->>B: Recovery session
        B->>S: Update password and sign out
    end
```

## Database relationships

[Open standalone SVG](data.svg)

```mermaid
flowchart TD
    ID["Supabase subject"] --> Profile["users_meta"]
    ID -->|user_id| Session["chat_sessions"]
    Session -->|session_id · cascade| Msg["chat_messages"]
    Session -. session_id as thread_id .-> Memory["LangGraph checkpoints"]
    Memory --> Blob["Checkpoint blobs and writes"]
    Sections["sections"] ---|section_id| Contents["tocs"]
    Sections -. section_id .-> Vector["legal_docs_full_v1"]
    Registry["Act code registry"] --> Sections
    Registry -. Act code .-> Titles["legal_acts_full_v1"]
```

## Docker topology

[Open standalone SVG](docker.svg)

```mermaid
flowchart TB
    subgraph Dev["Development · recovered installation"]
    V["Vite · 5173"] --> F["FastAPI · 9000"]
    F --> P[("PostgreSQL · recovered volume")]
    F --> Q[("Qdrant · recovered volume")]
    F --> M["Host model cache"]
    end
    subgraph Preview["Separate preview · loopback only"]
    C["Caddy · static React"] --> A["Single API worker"]
    A --> SQL[("pgdata")]
    A --> Vec[("vectors")]
    A --> Cache["Read-only models"]
    Job["Schema and seed job"] --> SQL
    Job --> Cache
    end
```
