import io
import sys

from scripts import cleanup


class FakeRestClient:
    """Records calls; every object exists, so each one becomes a delete candidate."""

    def __init__(self, endpoint, credential, scopes):
        self.gets = []
        self.deletes = []
        FakeRestClient.instance = self

    def get(self, path):
        self.gets.append(path)
        return {}

    def delete(self, path):
        self.deletes.append(path)
        return cleanup.DeleteOutcome("deleted")


def test_collect_search_deletes_knowledge_base_then_source_then_index(monkeypatch):
    monkeypatch.setenv("AZURE_AI_SEARCH_ENDPOINT", "https://search.example")
    monkeypatch.setenv("AZURE_AI_SEARCH_INDEX_NAME", "ws-destinations")
    monkeypatch.setattr(cleanup, "get_credential", lambda: (object(), None))
    monkeypatch.setattr(cleanup, "RestClient", FakeRestClient)

    section = cleanup.collect_search("ws")
    for candidate in section.candidates:
        candidate.delete()

    assert [path.split("?")[0] for path in FakeRestClient.instance.deletes] == [
        "/knowledgebases/ws-travel-kb",
        "/knowledgesources/ws-destinations-ks",
        "/indexes/ws-destinations",
    ]


def test_collect_search_skips_index_without_prefix(monkeypatch):
    monkeypatch.setenv("AZURE_AI_SEARCH_ENDPOINT", "https://search.example")
    monkeypatch.setenv("AZURE_AI_SEARCH_INDEX_NAME", "someone-elses-index")
    monkeypatch.setattr(cleanup, "get_credential", lambda: (object(), None))
    monkeypatch.setattr(cleanup, "RestClient", FakeRestClient)

    section = cleanup.collect_search("ws")

    assert [candidate.should_delete for candidate in section.candidates] == [True, True, False]
    assert section.candidates[2].skip_reason == "index name has no prefix match"


CONNECTION_ID = (
    "/subscriptions/sub/resourceGroups/rg/providers/Microsoft.CognitiveServices"
    "/accounts/account/projects/project/connections/ws-travel-kb-mcp"
)


def collect_toolbox_and_delete(monkeypatch, responses):
    """Run collect_toolbox against fake REST clients; return the section and the deleted URLs in order."""
    deleted_urls = []

    class RecordingRestClient:
        def __init__(self, endpoint, credential=None, scopes=()):
            self.endpoint = endpoint

        def get(self, path):
            response = responses.get(path.split("?")[0], {})
            if isinstance(response, Exception):
                raise response
            return response

        def delete(self, path):
            deleted_urls.append(self.endpoint + path.split("?")[0])
            return cleanup.DeleteOutcome("deleted")

    project_rest = RecordingRestClient("https://project")
    monkeypatch.setattr(cleanup, "RestClient", RecordingRestClient)
    monkeypatch.setattr(cleanup, "project_context", lambda section: ("https://project", object(), None, project_rest))

    section = cleanup.collect_toolbox("ws")
    for candidate in section.candidates:
        if candidate.should_delete:
            candidate.delete()
    return section, deleted_urls


def test_collect_toolbox_deletes_toolbox_then_connection_through_arm(monkeypatch):
    _, deleted_urls = collect_toolbox_and_delete(
        monkeypatch, {"/connections/ws-travel-kb-mcp": {"id": CONNECTION_ID}}
    )

    assert deleted_urls == [
        "https://project/toolboxes/ws-travel-toolbox",
        f"https://management.azure.com{CONNECTION_ID}",
    ]


def test_collect_toolbox_skips_objects_that_do_not_exist(monkeypatch):
    not_found = cleanup.RestError(404, "not found")
    section, deleted_urls = collect_toolbox_and_delete(
        monkeypatch,
        {"/toolboxes/ws-travel-toolbox": not_found, "/connections/ws-travel-kb-mcp": not_found},
    )

    assert deleted_urls == []
    assert [candidate.skip_reason for candidate in section.candidates] == ["not found", "not found"]


def test_collect_toolbox_refuses_a_connection_id_for_another_name(monkeypatch):
    other_id = CONNECTION_ID.replace("ws-travel-kb-mcp", "someone-elses-connection")
    section, deleted_urls = collect_toolbox_and_delete(
        monkeypatch, {"/connections/ws-travel-kb-mcp": {"id": other_id}}
    )

    assert deleted_urls == ["https://project/toolboxes/ws-travel-toolbox"]
    assert section.candidates[1].skip_reason == "unexpected connection resource ID"


def test_main_survives_a_console_that_cannot_print_arrows(monkeypatch):
    section = cleanup.Section("Example")
    section.candidates.append(cleanup.Candidate(name="index ws-destinations", should_delete=True))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    monkeypatch.setattr(cleanup, "load_env", lambda: None)
    monkeypatch.setattr(cleanup, "collect_sections", lambda kinds, prefix: [section])

    assert cleanup.main(["--only", "search"]) == 0
