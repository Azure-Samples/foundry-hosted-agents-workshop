# travel_indexer/provision_kb.py
import asyncio
import os

from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.search.documents.indexes.models import (
    KnowledgeBase,
    KnowledgeSourceReference,
    SearchIndexFieldReference,
    SearchIndexKnowledgeSource,
    SearchIndexKnowledgeSourceParameters,
)
from azure.search.documents.knowledgebases.models import (
    KnowledgeRetrievalMinimalReasoningEffort,
    KnowledgeRetrievalOutputMode,
)
from dotenv import load_dotenv

load_dotenv(override=True)

# Must match SEMANTIC_CONFIG_NAME in provision_index.py.
SEMANTIC_CONFIG_NAME = "destinations-semantic"
# The knowledge base MCP endpoint exposes one tool: knowledge_base_retrieve.
# 2026-10-01 is the GA Search API version this SDK also uses to create the KB.
MCP_API_VERSION = "2026-10-01"


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} in .env before creating the knowledge base.")
    return value


def required_index_name(prefix: str) -> str:
    # On a shared Search service your prefix is what keeps your index apart from
    # everyone else's, so refuse any other name before touching Search.
    index_name = required_env("AZURE_AI_SEARCH_INDEX_NAME")
    expected = f"{prefix}-destinations"
    if index_name != expected:
        raise RuntimeError(
            f"AZURE_AI_SEARCH_INDEX_NAME is '{index_name}', but it must be '{expected}' "
            "(your WORKSHOP_RESOURCE_PREFIX followed by '-destinations')."
        )
    return index_name


def build_knowledge_source(name: str, index_name: str) -> SearchIndexKnowledgeSource:
    # A knowledge source is a pointer to your existing index: no data is copied.
    return SearchIndexKnowledgeSource(
        name=name,
        description="TravelBuddy curated destination records.",
        search_index_parameters=SearchIndexKnowledgeSourceParameters(
            search_index_name=index_name,
            semantic_configuration_name=SEMANTIC_CONFIG_NAME,
            source_data_fields=[
                SearchIndexFieldReference(name="id"),
                SearchIndexFieldReference(name="sourceName"),
            ],
        ),
    )


def build_knowledge_base(name: str, knowledge_source_name: str) -> KnowledgeBase:
    # Model-free: TravelBuddy writes the query and composes the answer, so the
    # knowledge base only needs to retrieve and rank (minimal effort, extractive).
    return KnowledgeBase(
        name=name,
        description="Curated TravelBuddy destination facts: summaries and highlights.",
        knowledge_sources=[KnowledgeSourceReference(name=knowledge_source_name)],
        retrieval_reasoning_effort=KnowledgeRetrievalMinimalReasoningEffort(),
        output_mode=KnowledgeRetrievalOutputMode.EXTRACTIVE_DATA,
    )


async def main() -> None:
    endpoint = required_env("AZURE_AI_SEARCH_ENDPOINT").rstrip("/")
    prefix = required_env("WORKSHOP_RESOURCE_PREFIX")
    index_name = required_index_name(prefix)
    knowledge_source_name = f"{prefix}-destinations-ks"
    knowledge_base_name = f"{prefix}-travel-kb"

    async with (
        DefaultAzureCredential() as credential,
        SearchIndexClient(endpoint=endpoint, credential=credential) as index_client,
    ):
        print(f"Creating or updating knowledge source '{knowledge_source_name}'...")
        await index_client.create_or_update_knowledge_source(
            build_knowledge_source(knowledge_source_name, index_name)
        )
        print(f"Creating or updating knowledge base '{knowledge_base_name}'...")
        await index_client.create_or_update_knowledge_base(
            build_knowledge_base(knowledge_base_name, knowledge_source_name)
        )

    mcp_url = (
        f"{endpoint}/knowledgebases/{knowledge_base_name}/mcp"
        f"?api-version={MCP_API_VERSION}"
    )
    print("Done. TravelBuddy's knowledge base is ready.")
    print("Add this line to .env (the next step reads it from there):")
    print(f"KNOWLEDGE_BASE_MCP_ENDPOINT={mcp_url}")


if __name__ == "__main__":
    asyncio.run(main())
