# LexRAG architecture

This document describes the runtime system, persistence layer, corpus-ingestion path, and retrieval-only evaluation path. It separates the RAG subsystem from the agentic layer so that benchmark results are not interpreted as end-to-end agent results.

## System context

[Eight Mermaid diagrams with standalone SVG copies](diagrams/README.md) cover the system, agent, ingestion, embeddings, request lifecycle, authentication, data relationships and Docker networks.

![System](diagrams/system.svg)

## Runtime request flow

The React client restores the last session ID per user and checks it against the owned session list. Creating a session sends the first question separately for a short title. A relevance check rejects unrelated output and a bounded excerpt supplies the fallback. The API creates a UUID and inserts the title once. Only a later owned PATCH changes it.

![Query sequence](diagrams/query.svg)

The API checks ownership again inside a per-thread PostgreSQL advisory lock. The user question is committed before generation. Failed streams can leave a user turn without an answer. The client associates updates with a reply ID and ignores stale reads. Deleting a conversation cancels local runs, deletes the checkpoint thread and deletes the owned session with cascading messages. These writes across databases are not atomic. Backups can retain previous content.

![Authentication](diagrams/auth.svg)

The SDK handles email and Google callbacks and a separate recovery state. JWT validation uses Supabase signing keys, ES256 or RS256 and the authenticated audience. Production adds issuer, role, subject and invitation checks. User metadata sync is separate from authorization.

## Agent and RAG boundaries

The agentic system and the RAG system are related but not identical:

~~~mermaid
flowchart LR
    subgraph AG[Agentic system]
        ROUTE[Legal query routing]
        GRAPH[LangGraph state and control flow]
        SELECT[Tool selection]
        ANSWER[Answer generation]
        STREAM[Streaming and conversation state]
        ROUTE --> GRAPH --> SELECT --> ANSWER --> STREAM
    end

    subgraph R[Retrieval-only RAG system]
        ENRICH[Dense query and BM25 keyword enrichment]
        DENSE[Dense vector search]
        SPARSE[Sparse BM25 search]
        FUSE[RRF fusion]
        CONTEXT[Ranked statutory sections]
        ENRICH --> DENSE --> FUSE
        ENRICH --> SPARSE --> FUSE
        FUSE --> CONTEXT
    end

    SELECT --> ENRICH
    CONTEXT --> ANSWER
~~~

The offline benchmark exercises the retrieval-only RAG system. It does not exercise the complete path through tool selection, answer generation, streaming, or conversation persistence.

## Query routing and hybrid retrieval

The router produces:

- requires_retrieval: whether the request is a legal information request.
- category_ids: optional legal-domain filters.
- dense_query: a semantically expanded search query.
- bm25_keywords: compact legal terms for lexical search.

The retriever uses both query forms and fuses their candidates:

~~~mermaid
flowchart TB
    Q[User query] --> ROUTER[Query router]
    ROUTER --> DENSEQ[Semantic query]
    ROUTER --> SPARSEQ[BM25 keywords]
    ROUTER --> FILTER[Optional category filter]

    DENSEQ --> DENSEMODEL[BAAI/bge-small-en-v1.5]
    DENSEMODEL --> DV[Dense candidates]
    SPARSEQ --> SPARSEMODEL[Qdrant/bm25]
    SPARSEMODEL --> SV[Sparse candidates]
    FILTER --> DV
    FILTER --> SV

    DV --> RRF[Reciprocal Rank Fusion]
    SV --> RRF
    RRF --> DEDUP[Section-level deduplication]
    DEDUP --> RESULT[Up to five ranked sections]
~~~

The corpus collection stores section payloads such as Act code, section ID, section number, title, text, category, and completeness metadata. The runtime response formats these payloads into section-level results for the agent.

The active index uses cosine distance on named 384-dimensional vectors and BM25 with IDF. Initial retrieval requests two candidate lists of twice the section budget. After fusion it keeps the first passage per distinct section ID up to the budget. This can still return fewer than five. Missing filter hits trigger one unfiltered retry. On routing failure the original text supplies both queries. The separate agent search tool can narrow by Act.

![Agent graph](diagrams/agent.svg)

The executor can request Act resolution, a table of contents, an exact provision or another search. Tool responses return to the executor. A context threshold can trigger compression and end the turn. The graph uses the session UUID as its checkpoint thread. Selected explicit missing statutes short-circuit before the graph and produce visible chat history without a model checkpoint for that turn.

## Corpus ingestion and indexing

![Ingestion](diagrams/ingestion.svg)

The legacy batch entry point in [data_ingestion_pipeline.py](../backend/app/rag/data_ingestion_pipeline.py) includes a separate server embedder. Use [index_corpus.py](../backend/scripts/index_corpus.py) for the recovered full index. It reads PostgreSQL plus parsed notes, chunks long provisions and uses the selected model pair. Keep older collections intact. Check new versions in isolation.

## Retrieval evaluation path

The historical three-Act benchmark bypasses the agent and evaluates direct hybrid retrieval:

~~~mermaid
flowchart LR
    QUESTIONS[Reference questions] --> DATASET[Evaluation dataset]
    DATASET --> RETRIEVE[Direct hybrid retriever]
    RETRIEVE --> TOPK[Top five section IDs and contexts]
    TOPK --> COMPARE[Compare with referenced section IDs]
    TOPK --> JUDGE[LLM context-recall judge]
    COMPARE --> METRICS[Recall, precision, Hit@5 and MRR]
    JUDGE --> LLMRECALL[LLM context recall]
    METRICS --> RESULTS[Evaluation JSON, CSV and JSONL]
    LLMRECALL --> RESULTS
~~~

The evaluation dataset contains 163 questions:

- 113 single-reference questions.
- 50 multi-reference questions.
- Questions over BNS 2023, BNSS 2023, and BSA 2023.
- Reference section IDs and reference answer context.
- Retrieved section IDs and retrieved text context.

These historical scores use a separate three-Act dataset. See the [everyday retrieval evaluation](evaluation.md) for the 56-question protocol and per-query ranks.

| Metric | Score |
|---|---:|
| ID-based context recall | 89.88% |
| ID-based context precision | 82.45% |
| Hit@5 | 96.32% |
| MRR | 90.85% |
| LLM context recall | 82.54% |

These metrics answer: “Did direct retrieval return the reference legal context?” They do not answer:

- Did the agent decide correctly whether retrieval was needed?
- Did the agent choose the right tool?
- Did the generated answer faithfully use the retrieved sections?
- Were citations complete and legally correct?
- Was the response fast or cost-efficient?

## Main implementation map

| Area | Main files |
|---|---|
| FastAPI application | backend/app/main.py |
| Agent runtime and graph | backend/app/agent/ |
| API routes and streaming | backend/app/api/routes/agent_router.py |
| Query routing and production retrieval | backend/app/rag/retrieval/retriever_main.py |
| Retrieval tools | backend/app/agent/tools/legal_tools.py |
| Corpus ingestion | backend/app/rag/data_ingestion_pipeline.py |
| Embedding and indexing | backend/app/rag/vector_embeddings/ |
| Evaluation orchestration | backend/app/rag/evaluation_pipeline.py |
| Evaluation retriever | backend/app/rag/evaluation/retrrieve/hybrid_retriever.py |
| Evaluation metrics | backend/app/rag/evaluation/ragas/evaluate_comprehensive.py |

## Data stores

![Database architecture](diagrams/data.svg)

| Store | Responsibility |
|---|---|
| lexrag_users | Profiles, owned sessions, messages and production daily admission counts |
| lexrag_main | LangGraph checkpoints, writes and blobs |
| lexrag_corpus | Sections and tables of contents. The empty acts table does not power the library. |
| legal_docs_full_v1 | Searchable passages with section IDs and source metadata |
| legal_acts_full_v1 | Act title lookup. The client has its own static Act list. |

## Deployment topology

![Docker projects](diagrams/docker.svg)

Development uses Vite and reloadable FastAPI, with source and model mounts. The automatic override selects two external Docker volumes. Production uses static React, Caddy, a single API worker, isolated database networks and a one-off schema job. The preview overlay replaces public ports with a loopback binding and isolates the API from remote providers. See the [deployment manual](production-deployment.md).
