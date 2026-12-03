"""Tests for the index-name guard in the Step 5 ``travel_indexer`` scripts.

On a shared Search service ``provision_index.py`` deletes and recreates the
index named in ``.env``, so both scripts must refuse any name that isn't
``<prefix>-destinations`` before they create a single Azure client.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from unittest import mock

import pytest

INDEXER_DIR = Path(__file__).resolve().parents[2] / "step_files" / "05" / "_root" / "travel_indexer"
SCRIPTS = ("provision_index.py", "provision_kb.py")
STUBBED_MODULES = (
    "azure",
    "azure.core",
    "azure.core.exceptions",
    "azure.identity",
    "azure.identity.aio",
    "azure.search",
    "azure.search.documents",
    "azure.search.documents.aio",
    "azure.search.documents.indexes",
    "azure.search.documents.indexes.aio",
    "azure.search.documents.indexes.models",
    "azure.search.documents.knowledgebases",
    "azure.search.documents.knowledgebases.models",
    "dotenv",
)


def load_script(monkeypatch: pytest.MonkeyPatch, name: str):
    # The test environment doesn't install azure-search-documents, and the real
    # load_dotenv would read the repo's .env, so every such import is a mock.
    for module_name in STUBBED_MODULES:
        monkeypatch.setitem(sys.modules, module_name, mock.MagicMock())
    spec = importlib.util.spec_from_file_location(f"indexer_{Path(name).stem}", INDEXER_DIR / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", SCRIPTS)
def test_rejects_index_outside_prefix_before_any_azure_call(monkeypatch, name):
    monkeypatch.setenv("AZURE_AI_SEARCH_ENDPOINT", "https://search.example")
    monkeypatch.setenv("WORKSHOP_RESOURCE_PREFIX", "alice")
    monkeypatch.setenv("AZURE_AI_SEARCH_INDEX_NAME", "bob-destinations")
    script = load_script(monkeypatch, name)

    with pytest.raises(RuntimeError, match="must be 'alice-destinations'"):
        asyncio.run(script.main())

    script.DefaultAzureCredential.assert_not_called()
    script.SearchIndexClient.assert_not_called()


@pytest.mark.parametrize("name", SCRIPTS)
def test_accepts_index_named_after_prefix(monkeypatch, name):
    monkeypatch.setenv("AZURE_AI_SEARCH_INDEX_NAME", "alice-destinations")
    script = load_script(monkeypatch, name)

    assert script.required_index_name("alice") == "alice-destinations"
