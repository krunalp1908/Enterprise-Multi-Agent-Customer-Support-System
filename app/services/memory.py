from functools import lru_cache
from typing import Any

from langchain_aws import BedrockEmbeddings
from pinecone import Pinecone, ServerlessSpec
from pinecone.exceptions import PineconeApiException

from app import db
from app.config import settings
from app.services.aws_client import get_bedrock_client


POLICY_NAMESPACE = "policies"


@lru_cache(maxsize=1)
def _get_index(dimension: int) -> Any:
    api_key = settings.pinecone_api_key.strip()
    index_name = settings.pinecone_index.strip()
    if not api_key:
        raise ValueError("PINECONE_API_KEY is required")
    if not index_name:
        raise ValueError("PINECONE_INDEX must not be empty")

    pinecone = Pinecone(api_key=api_key)
    if pinecone.has_index(index_name):
        index_info = pinecone.describe_index(index_name)
    else:
        try:
            index_info = pinecone.create_index(
                name=index_name,
                dimension=dimension,
                metric="cosine",
                spec=ServerlessSpec(
                    cloud=settings.pinecone_cloud,
                    region=settings.pinecone_region,
                ),
                timeout=120,
            )
        except PineconeApiException as error:
            if error.status != 409:
                raise
            index_info = pinecone.describe_index(index_name)

    if index_info.dimension != dimension:
        raise ValueError(
            f"Pinecone index dimension is {index_info.dimension}; expected {dimension}"
        )

    return pinecone.Index(index_name)


@lru_cache(maxsize=1)
def _get_embeddings() -> BedrockEmbeddings:
    model_id = settings.bedrock_embed_model.strip()
    if not model_id:
        raise ValueError("BEDROCK_EMBED_MODEL must not be empty")

    return BedrockEmbeddings(
        client=get_bedrock_client(),
        model_id=model_id,
    )


def index_policies() -> int:
    """Embed and upsert the PostgreSQL policy records into Pinecone."""
    policies = db.policies()
    if not policies:
        return 0

    texts = [f"{policy['title']}\n{policy['text']}" for policy in policies]
    embeddings = _get_embeddings().embed_documents(texts)
    if len(embeddings) != len(policies):
        raise RuntimeError("Embedding count does not match the policy count")
    if any(len(embedding) != len(embeddings[0]) for embedding in embeddings):
        raise RuntimeError("Policy embeddings have inconsistent dimensions")

    vectors = [
        {
            "id": str(policy["id"]),
            "values": embedding,
            "metadata": {
                "title": policy["title"],
                "text": policy["text"],
            },
        }
        for policy, embedding in zip(policies, embeddings)
    ]
    _get_index(len(embeddings[0])).upsert(
        vectors=vectors,
        namespace=POLICY_NAMESPACE,
    )
    return len(vectors)


def retrieve_policies(query: str, top_k: int = 3) -> list[dict[str, Any]]:
    if not query.strip():
        raise ValueError("Policy search query must not be empty")
    if top_k < 1:
        raise ValueError("top_k must be at least 1")

    vector = _get_embeddings().embed_query(query)
    response = _get_index(len(vector)).query(
        vector=vector,
        top_k=top_k,
        namespace=POLICY_NAMESPACE,
        include_metadata=True,
    )
    policies_by_id = {policy["id"]: policy for policy in db.policies()}
    results = []
    for match in response.matches:
        policy = policies_by_id.get(match.id)
        if policy is not None:
            results.append(
                {
                    "id": policy["id"],
                    "title": policy["title"],
                    "text": policy["text"],
                    "score": match.score,
                }
            )
    return results


def save_memory(thread_id: str, key: str, value: str) -> None:
    if not thread_id.strip() or not key.strip() or not value.strip():
        raise ValueError("thread_id, key, and value must not be empty")

    db.save_fact(thread_id, key, value)
    vector = _get_embeddings().embed_query(f"{key}: {value}")
    _get_index(len(vector)).upsert(
        vectors=[
            {
                "id": key,
                "values": vector,
                "metadata": {"key": key},
            }
        ],
        namespace=thread_id,
    )


def retrieve_memories(
    thread_id: str, query: str, top_k: int = 5
) -> list[dict[str, Any]]:
    if not thread_id.strip():
        raise ValueError("thread_id must not be empty")
    if not query.strip():
        raise ValueError("Memory search query must not be empty")
    if top_k < 1:
        raise ValueError("top_k must be at least 1")

    vector = _get_embeddings().embed_query(query)
    response = _get_index(len(vector)).query(
        vector=vector,
        top_k=top_k,
        namespace=thread_id,
        include_metadata=True,
    )
    current_facts = db.facts(thread_id)
    results = []
    for match in response.matches:
        metadata = match.metadata or {}
        key = metadata.get("key", match.id)
        value = current_facts.get(key)
        if value is not None:
            results.append(
                {
                    "key": key,
                    "value": value,
                    "score": match.score,
                }
            )
    return results
