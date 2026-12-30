import json
import re
from app.common.act_code_mapping import ACT_CODE_TO_NAME
import logging
from typing import Any
from qdrant_client import AsyncQdrantClient, models
from fastembed import TextEmbedding, SparseTextEmbedding

from langchain_core.runnables import Runnable
from langchain_core.messages import SystemMessage, HumanMessage

from app.common.config import settings
from app.rag.retrieval.section_results import format_sections
from app.rag.retrieval.query_llm.data_models import QueryResponse, EnrichedQuery


COLLECTION_NAME = settings.QDRANT_CORPUS_COLLECTION_NAME
TOP_K = 5
logger = logging.getLogger(__name__)


CATEGORY = {
    "CAT_001": {
        "label": "Constitutional, Governance & Access to Justice",
        "description": (
            "Constitutional law, fundamental rights, constitutional institutions, "
            "government accountability, transparency, access to justice, legal aid, "
            "and the protection and enforcement of human rights. Includes laws governing "
            "the powers and functions of government bodies, citizens' constitutional "
            "protections, access to public information, and legal assistance."
        ),
    },

    "CAT_002": {
        "label": "Criminal Law, Procedure & Evidence",
        "description": (
            "Substantive criminal law defining offences, criminal liability, punishments, "
            "and defences; criminal investigation, police powers, arrest, bail, prosecution, "
            "criminal trials, and sentencing; and the admissibility, relevance, and proof "
            "of evidence in judicial proceedings. Also includes laws addressing specific "
            "criminal offences, corruption, atrocities, and special criminal enforcement "
            "procedures."
        ),
    },

    "CAT_003": {
        "label": "Civil Procedure, Remedies & Dispute Resolution",
        "description": (
            "Civil litigation, jurisdiction of civil courts, institution and conduct of "
            "civil suits, pleadings, interim relief, execution of decrees, limitation periods, "
            "civil remedies, consumer disputes, arbitration, mediation-related legal "
            "frameworks, and other mechanisms for resolving non-criminal disputes. "
            "Includes laws governing civil claims, enforcement of rights, and remedies "
            "available to individuals, consumers, and businesses."
        ),
    },

    "CAT_004": {
        "label": "Contracts, Commerce & Corporate Law",
        "description": (
            "Formation, interpretation, performance, breach, and enforcement of contracts; "
            "commercial transactions, sale of goods, negotiable instruments, partnerships, "
            "limited liability partnerships, companies, corporate governance, business "
            "obligations, insolvency, bankruptcy, restructuring, and creditor-debtor "
            "relationships. Includes laws governing commercial rights, business entities, "
            "financial obligations, and corporate disputes."
        ),
    },

    "CAT_005": {
        "label": "Family, Marriage & Succession",
        "description": (
            "Marriage, marital validity, divorce, judicial separation, matrimonial rights, "
            "family relationships, maintenance within family-law frameworks, adoption or "
            "related family matters where applicable, inheritance, succession, wills, "
            "testamentary dispositions, and distribution of estates. Includes laws governing "
            "personal status, family disputes, and the transfer of property following death."
        ),
    },

    "CAT_006": {
        "label": "Property, Registration & Easements",
        "description": (
            "Ownership, transfer, sale, mortgage, lease, gift, and other transactions "
            "involving immovable property; registration of documents and instruments; "
            "property interests, rights of way, easements, and related rights and "
            "obligations. Includes laws governing legally recognized interests in property "
            "and the formalities required to create, transfer, or record those interests."
        ),
    },

    "CAT_007": {
        "label": "Taxation",
        "description": (
            "Direct and indirect taxation, tax liability, assessment, computation of taxable "
            "income, deductions, exemptions, tax collection, filing and compliance, goods "
            "and services tax, input tax credit, tax refunds, tax authorities, appeals, "
            "penalties, and tax-related offences. Includes laws governing the imposition, "
            "administration, recovery, and dispute resolution of taxes."
        ),
    },

    "CAT_008": {
        "label": "Digital, Cyber & Data Protection",
        "description": (
            "Electronic records, electronic signatures, digital transactions, cybercrime, "
            "unauthorized access to computer systems, cybersecurity-related legal "
            "obligations, intermediary liability, digital communications, personal data "
            "processing, consent, data principal rights, data fiduciary obligations, "
            "and personal data protection. Includes laws regulating activities, rights, "
            "duties, and offences arising from the use of information technology and "
            "digital systems."
        ),
    },

    "CAT_009": {
        "label": "Social Protection, Child Rights & Education",
        "description": (
            "Legal protections and welfare measures for children, women, persons with "
            "disabilities, senior citizens, and other protected or vulnerable groups. "
            "Includes child sexual abuse prevention, juvenile justice, domestic violence, "
            "dowry-related protections, disability rights, maintenance and welfare of "
            "senior citizens, children's right to education, and related safeguarding, "
            "welfare, rehabilitation, and institutional obligations."
        ),
    },

    "CAT_010": {
        "label": "Transport & Road Safety",
        "description": (
            "Motor vehicles, vehicle registration, driving licences, traffic regulation, "
            "road safety, driver and vehicle-owner obligations, road accidents, motor "
            "vehicle insurance, compensation for accident victims, traffic offences, "
            "penalties, and regulatory responsibilities relating to road transport."
        ),
    },
}


# Conservative scope check for explicit requests about unindexed statutes.
# Never infer absence from a low score. Keep mixed and generic questions searchable.
_MISSING_ACT = re.compile(
    r"\b(?:child(?: and adolescent)? labou?r(?: \(prohibition and regulation\))?"
    r"|payment of (?:bonus|gratuity|wages)|maternity benefit|minimum wages"
    r"|(?:delhi|maharashtra) rent control|trade ?marks|copyright|patents|factories"
    r"|industrial disputes|employees.? compensation|environment \(protection\)) act\b", re.I
)


def unavailable_statute(question):
    match = _MISSING_ACT.search(question)
    if not match or len(re.findall(r"\bact\b", question, re.I)) != 1:
        return False
    if re.search(r"\b(compare|versus|vs|also|bns|bnss|bsa|constitution|dpdp)\b", question, re.I):
        return False
    return not any(match.group().casefold() in name.casefold() for name in ACT_CODE_TO_NAME.values())


def _build_system_prompt() -> str:
    return f"""

You are an expert legal query routing agent. Your objective is to classify a user's legal query and optimize it for a hybrid search engine (Vector + BM25).

<taxonomy>
{json.dumps(CATEGORY, indent=2)}
</taxonomy>

### INSTRUCTIONS

1. Evaluate if the query is a genuine legal question, statutory lookup, or legal problem. If it is gibberish, a basic greeting (e.g., 'hi', 'hello'), or completely unrelated to law, set "requires_retrieval" to false.
2. If "requires_retrieval" is true, Select relevant category IDs only. You must only use IDs that explicitly exist in the <taxonomy> provided above. 
3. If "requires_retrieval" is true, Generate the dense_query: Rewrite the user's query into a clear, full-sentence semantic search string. Expand on implied legal context, concepts, or synonyms to improve vector embedding similarity. NOT too verbose.
4. If "requires_retrieval" is true, Generate the bm25_keywords: Extract the core legal terms, entities, and actions. Output as a space-separated string, stripping all stop-words and filler words.
5. If "requires_retrieval" is false, leave category_ids as an empty list, and set dense_query and bm25_keywords to empty strings.


### OUTPUT REQUIREMENTS

Return a JSON object matching this exact structure:
    {{
        "requires_retrieval": true/false,
        "category_ids": [..],
        "enriched_query": {{
            "dense_query": "Semantic query or empty",
            "bm25_keywords": "keywords or empty"
        }}
    }}
"""


async def _hybrid_search(
    client: AsyncQdrantClient, 
    dense_model: TextEmbedding,
    sparse_model: SparseTextEmbedding,
    query_text: EnrichedQuery, 
    category_ids: list,
    limit: int = TOP_K,
    *, distinct: bool = True
):
    """Executes a hybrid search filtered by category IDs(if provided) using Reciprocal Rank Fusion."""
    
    # client-side(python application server) vector embeddings generation
    
    dense_vector = next(dense_model.embed([query_text.dense_query])).tolist() # type: ignore
    
    raw_sparse = next(sparse_model.embed([query_text.bm25_keywords])) # type: ignore
    
    sparse_vector = models.SparseVector(
        indices=raw_sparse.indices.tolist(),
        values=raw_sparse.values.tolist()
    )
    
    category_filter = None
    if category_ids:
        category_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="category_id", 
                    match=models.MatchAny(any=category_ids) 
                )
            ]
        )
    response = await client.query_points(
        collection_name=COLLECTION_NAME,
        prefetch=[
            models.Prefetch(
                query=dense_vector,
                using=settings.QDRANT_CORPUS_DENSE_VECTOR,
                limit=limit * 2,
                filter=category_filter,
            ),
            models.Prefetch(
                query=sparse_vector,
                using="bm25",
                limit=limit * 2,
                filter=category_filter,
            ),
        ],
       
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=limit * 2 if distinct else limit,
        with_payload=True
    )
    if not distinct:
        return response.points
    # A long provision can consume multiple ranks. Fill the budget with unique sections.
    seen = set()
    chosen = []
    for point in response.points:
        key = point.payload["section_id"]
        if key not in seen:
            seen.add(key)
            chosen.append(point)
            if len(chosen) == limit:
                break
    return chosen


def _format_hits(hits: list, query: str) -> dict[str, Any]:
    formatted_results = format_sections(hits)
    return {
        "query": query,
        "count": len(formatted_results),
        "results": formatted_results,
        "hint": "If 'is_complete' is False, call get_section using the result's 'act_code', 'section_number' and 'section_id'.",
    }


async def route_query(query: str, llm_runnable: Runnable) -> QueryResponse | None:
    """Return None when the original question needs to be used for search."""
    messages = [
        SystemMessage(content=_build_system_prompt()),
        HumanMessage(content=query)
    ]
    try:
        result = QueryResponse.model_validate(await llm_runnable.ainvoke(messages))
        if result.requires_retrieval:
            enriched = result.enriched_query
            if not enriched.dense_query.strip() or not enriched.bm25_keywords.strip():
                raise ValueError("The router returned empty search terms")
        return result
    except Exception as exc:
        logger.warning("Using the original query after router failure (%s)", type(exc).__name__)
        return None


async def retrieve(
    query: str,
    client: AsyncQdrantClient,
    dense_model: TextEmbedding,
    sparse_model: SparseTextEmbedding,
    llm_runnable: Runnable,
) -> dict[str, Any]:
    route = await route_query(query, llm_runnable)
    return await retrieve_routed(query, client, dense_model, sparse_model, route)


async def retrieve_routed(
    query: str,
    client: AsyncQdrantClient,
    dense_model: TextEmbedding,
    sparse_model: SparseTextEmbedding,
    result: QueryResponse | None,
) -> dict[str, Any]:
    if result is None:
        result = QueryResponse(
            requires_retrieval=True,
            category_ids=[],
            enriched_query=EnrichedQuery(
                dense_query=query,
                bm25_keywords=query
            )
        )
        
    if not result.requires_retrieval:
        return {
            "query": query,
            "count": 0,
            "results": [],
            "requires_retrieval": False,
            "hint": "Query bypassed RAG retrieval because it was classified as non-legal or conversational."
        }
    
    try:
        categories = [c for c in result.category_ids if c in CATEGORY]
        hits = await _hybrid_search(client, dense_model, sparse_model, result.enriched_query, categories, TOP_K)
        if not hits and categories:
            hits = await _hybrid_search(client, dense_model, sparse_model, result.enriched_query, [], TOP_K)
        formatted_result = _format_hits(hits, query)
        formatted_result["requires_retrieval"] = True
        return formatted_result
    except Exception as exc:
        logger.error("Section search failed in %s (%s)", COLLECTION_NAME, type(exc).__name__)
        return {
            "query": query,
            "requires_retrieval": True,
            "retrieval_failed": True,
            "results": [],
            "count": 0,
        }
