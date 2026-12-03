# travel_indexer/provision_index.py
import asyncio
import json
import os
from pathlib import Path

from azure.core.exceptions import ResourceNotFoundError
from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchableField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
)
from dotenv import load_dotenv

load_dotenv(override=True)

RECREATE = True
DATA_FILE = Path(__file__).parent / "data" / "destinations.json"
SEMANTIC_CONFIG_NAME = "destinations-semantic"


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} in .env before provisioning the Search index.")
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


async def delete_knowledge_layer(index_client: SearchIndexClient, prefix: str) -> None:
    # Search refuses to delete an index while a knowledge source points at it,
    # so remove your knowledge base, then its knowledge source. provision_kb.py
    # recreates both under the same names, so your toolbox keeps working.
    knowledge_base_name = f"{prefix}-travel-kb"
    knowledge_source_name = f"{prefix}-destinations-ks"
    print(
        f"Removing knowledge base '{knowledge_base_name}' and knowledge source "
        f"'{knowledge_source_name}' if present; rerun provision_kb.py afterwards."
    )
    for delete, name in (
        (index_client.delete_knowledge_base, knowledge_base_name),
        (index_client.delete_knowledge_source, knowledge_source_name),
    ):
        try:
            await delete(name)
        except ResourceNotFoundError:
            pass


def build_index(name: str) -> SearchIndex:
    return SearchIndex(
        name=name,
        fields=[
            SimpleField(
                name="id", type=SearchFieldDataType.String, key=True, filterable=True
            ),
            SearchableField(
                name="content",
                type=SearchFieldDataType.String,
                analyzer_name="standard.lucene",
            ),
            SimpleField(
                name="city",
                type=SearchFieldDataType.String,
                filterable=True,
                retrievable=True,
            ),
            SimpleField(
                name="country",
                type=SearchFieldDataType.String,
                filterable=True,
                retrievable=True,
            ),
            SearchableField(
                name="sourceName",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
        ],
        # Foundry IQ ranks results with the semantic ranker, which needs a
        # semantic configuration. The title becomes the citation the agent sees.
        semantic_search=SemanticSearch(
            default_configuration_name=SEMANTIC_CONFIG_NAME,
            configurations=[
                SemanticConfiguration(
                    name=SEMANTIC_CONFIG_NAME,
                    prioritized_fields=SemanticPrioritizedFields(
                        title_field=SemanticField(field_name="sourceName"),
                        content_fields=[SemanticField(field_name="content")],
                    ),
                )
            ],
        ),
    )


def load_destinations() -> list[dict[str, str]]:
    documents = []
    for record in json.loads(DATA_FILE.read_text(encoding="utf-8")):
        highlights = "; ".join(record["highlights"])
        documents.append(
            {
                "id": record["id"],
                "city": record["city"],
                "country": record["country"],
                "content": (
                    f"City: {record['city']}. Country: {record['country']}. "
                    f"Summary: {record['summary']} Highlights: {highlights}."
                ),
                "sourceName": f"TravelBuddy destinations: {record['city']}",
            }
        )
    return documents


async def main() -> None:
    endpoint = required_env("AZURE_AI_SEARCH_ENDPOINT")
    prefix = required_env("WORKSHOP_RESOURCE_PREFIX")
    index_name = required_index_name(prefix)
    documents = load_destinations()

    async with (
        DefaultAzureCredential() as credential,
        SearchIndexClient(endpoint=endpoint, credential=credential) as index_client,
        SearchClient(
            endpoint=endpoint, index_name=index_name, credential=credential
        ) as search_client,
    ):
        try:
            await index_client.get_index(index_name)
            if RECREATE:
                await delete_knowledge_layer(index_client, prefix)
                print(f"Deleting existing index '{index_name}'...")
                await index_client.delete_index(index_name)
                print(f"Creating index '{index_name}'...")
                await index_client.create_index(build_index(index_name))
            else:
                print(f"Index '{index_name}' already exists; keeping existing schema.")
        except ResourceNotFoundError:
            print(f"Creating index '{index_name}'...")
            await index_client.create_index(build_index(index_name))

        print(f"Uploading {len(documents)} destination document(s)...")
        results = await search_client.merge_or_upload_documents(documents=documents)
        failed = [
            (result.key, result.error_message)
            for result in results
            if not result.succeeded
        ]
        if failed:
            raise RuntimeError(f"Failed to upload documents: {failed}")

    print("Done. TravelBuddy's destination index is ready.")


if __name__ == "__main__":
    asyncio.run(main())
