# Step 5 — Ground TravelBuddy in your own data with Foundry IQ (through your toolbox)

> **Goal:** add **retrieval-augmented generation (RAG)** so TravelBuddy answers destination questions from **your own** curated Azure AI Search index, through a **Foundry IQ knowledge base** that joins your Step 4 **Foundry Toolbox** as one more tool — keeping the function tools and the rest of the toolbox intact.

## What you'll learn

- What **RAG** is, and why grounding beats relying on the model's training data for facts you own
- What **Foundry IQ** adds on top of a search index: a **knowledge source** that points at your index and a **knowledge base** that exposes retrieval as an MCP tool
- Why TravelBuddy retrieves through a **tool it chooses to call** rather than a **context provider** that runs before every turn — and what that changes in a multi-turn conversation
- How to make the agent write a **standalone query** for each question, retrieve **fresh** evidence when the topic changes, and **cite** what it used
- How to add a tool to an existing toolbox as a **new toolbox version**, keep the Step 4 version as your rollback, and check whether the new tool **requires approval**
- Which identity does what: **you** build the index and knowledge base, the deployed agent's **instance identity** reads them through an **agentic-identity** connection — no keys anywhere

## What's already in the repo

- `travel_assistant/main.py`, `travel_assistant/tools.py`, `travel_assistant/requirements.txt`, and the repo-root `azure.yaml` — carried over from Step 4 (TravelBuddy with the three function tools **and** the Foundry Toolbox). Nothing was deleted when you advanced.
- `travel_assistant/data/itinerary.csv` — the Step 4 sample itinerary for Code Interpreter.
- `travel_indexer/` — a **new sibling folder** (delivered when you advanced) that holds the out-of-band setup, *outside* the agent's packaged folder:
  - `travel_indexer/data/destinations.json` — a small seed of curated destination records (city, country, summary, highlights). This is the corpus you index.
  - `travel_indexer/provision_index.py` — creates **your** Search index (with a semantic configuration) and uploads the destinations.
  - `travel_indexer/provision_kb.py` — creates **your** knowledge source and knowledge base on top of that index and prints the knowledge base's MCP endpoint as a `KNOWLEDGE_BASE_MCP_ENDPOINT` line for `.env`.

  Both scripts are complete — you read and run them, you don't write them. They need no extra install: `azure-search-documents`, `azure-identity`, and `python-dotenv` are already in the environment you built from `travel_assistant/requirements.txt`.
- `travel_toolbox/toolbox.yaml` — the toolbox definition from Step 4. **Unchanged**: you add the knowledge base to the **live** toolbox with `azd ai toolbox connection add`, not by editing this file.

**Why the scripts live in `travel_indexer/`, not in `travel_assistant/`.** `azd` uploads **only** `travel_assistant/` (the `project:` of the `travel-buddy` service in `azure.yaml`) as the deployed agent's source package. The index and knowledge base are built once, offline — the scripts and their source JSON are *tooling*, not part of the running agent — so they live in a sibling folder that is never uploaded. This is the same reason `travel_toolbox/` sits outside `travel_assistant/`. At runtime the agent reaches the knowledge base through the toolbox; it never needs these files on disk, and it has no Search client or Search settings of its own.

In this step you make **delta-only** edits: build your index and knowledge base once with the two scripts, add the knowledge base to your toolbox as a **new toolbox version**, append retrieval rules to the instructions in `main.py`, refresh the description and tags in `azure.yaml`, and point the azd env's `TOOLBOX_ENDPOINT` at the new version. The new `.env` values are read only by the scripts and `azd` commands, never by the agent. No new Python package, no new azd-managed resource, no `azd provision`.

## Prerequisites

Foundry IQ runs on an **Azure AI Search** service. In this workshop **everyone shares one Search service** (your facilitator provides it, or you bring your own); each participant creates their **own** index, knowledge source, and knowledge base in it, named with your `WORKSHOP_RESOURCE_PREFIX`. The service is *not* declared in `azure.yaml` and *not* created by `azd provision`. Before you start, check:

- **The Search service** is **Basic tier or higher** and you have its endpoint (`https://<search-name>.search.windows.net`).
- **API access control** on the service (Azure portal → your Search service → **Settings → Keys**) is **Role-based access control** or **Both**. With **API keys** only, every keyless call in this step fails with `403`. See [Search RBAC](https://learn.microsoft.com/azure/search/search-security-rbac).
- **Semantic ranker** is enabled on the service (the **Free** plan is enough). Foundry IQ ranks results with it, and the service must be in a [region that supports agentic retrieval](https://learn.microsoft.com/azure/search/search-region-support).
- **Room for one more knowledge base.** A Search service holds a limited number of knowledge sources and knowledge bases, and each participant adds one of each ([limits](https://learn.microsoft.com/azure/search/search-limits-quotas-capacity#agentic-retrieval-limits)):

  | Search tier | Knowledge sources / knowledge bases per service |
  |---|---|
  | Free | 3 |
  | Basic | 15 (5 for Basic services created before April 3, 2024) |
  | S1 | 50 |
  | S2 / S3 | 200 |

  A larger class needs S1 or higher. Retrieval is also metered: on the default **Free** agentic retrieval plan the service gets a monthly allowance, and once it's used, retrieval answers `HTTP 402` until the next month or until someone switches the service to the **Standard** (pay-as-you-go) plan — see [enable or disable agentic retrieval](https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-enable-disable).
- **Your roles.** The two scripts create the index, knowledge source, and knowledge base (service management) **and** upload documents (data) — two different permissions on the Search service:
  - **`Search Service Contributor`** — create and delete the index, knowledge source, and knowledge base definitions.
  - **`Search Index Data Contributor`** — upload the destination documents.

  You also add a **project connection** in Foundry, which needs the **`Foundry Project Manager`** role on your project that you already hold from [Step 0](.workshop/docs/steps/00-intro.md) (`Foundry User` can use connections but not [add them](https://learn.microsoft.com/azure/foundry/how-to/connections-add#prerequisites)).

  These roles are for **you** (your `az login` user). The **deployed** agent reads the knowledge base under its **own** identity; you grant it read-only access (`Search Index Data Reader`) in [Run and deploy](#run-and-deploy-travelbuddy), not here.

  <!-- terminal -->
  ```bash
  # bash / zsh
  SCOPE="/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.Search/searchServices/<search-name>"
  USER_ID="$(az ad signed-in-user show --query id -o tsv)"
  az role assignment create --assignee "$USER_ID" --role "Search Service Contributor" --scope "$SCOPE"
  az role assignment create --assignee "$USER_ID" --role "Search Index Data Contributor" --scope "$SCOPE"
  ```

  <!-- terminal -->
  ```powershell
  # PowerShell
  $SCOPE = "/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.Search/searchServices/<search-name>"
  $USER_ID = az ad signed-in-user show --query id -o tsv
  az role assignment create --assignee $USER_ID --role "Search Service Contributor" --scope $SCOPE
  az role assignment create --assignee $USER_ID --role "Search Index Data Contributor" --scope $SCOPE
  ```

  > **Can't assign roles yourself?** `az role assignment create` needs permission to assign roles on the Search service (`Microsoft.Authorization/roleAssignments/write`). **Owner**, **User Access Administrator**, and **Role Based Access Control Administrator** have it; the Search roles above don't. In a class you usually don't have it, so send your facilitator your object ID (`az ad signed-in-user show --query id -o tsv`) and ask them to run these two assignments for you — and later the agent's grant in [Run and deploy](#run-and-deploy-travelbuddy). A facilitator can [delegate this narrowly](https://learn.microsoft.com/azure/role-based-access-control/delegate-role-assignments-overview): **Role Based Access Control Administrator** on the Search service only, with a condition that allows assigning just `Search Service Contributor`, `Search Index Data Contributor`, and `Search Index Data Reader`.
  >
  > **Your prefix is a naming rule, not a security boundary.** Search has no per-object role for knowledge sources or knowledge bases, so `Search Service Contributor` lets every participant create, change, and delete **any** index, knowledge source, or knowledge base on the shared service — and read its admin keys ([Search roles](https://learn.microsoft.com/azure/search/search-security-rbac)). Only touch objects whose names start with your `WORKSHOP_RESOURCE_PREFIX`; `.workshop/scripts/cleanup.py` deletes nothing else. Use a shared service only for a class of people you trust, and give each participant their own service when the data matters.

- **Up-to-date Foundry extensions for azd.** This step uses `azd ai connection` and `azd ai toolbox connection add`, which ship in the `microsoft.foundry` extension bundle you installed in [Step 0](.workshop/docs/steps/00-intro.md). Upgrade it first: `azd ext upgrade microsoft.foundry` (this also upgrades the extensions it bundles). Then run `azd ext list --installed` and check that `azure.ai.connections` is **1.0.1 or newer** and `azure.ai.toolboxes` is **1.1.0 or newer** — the versions this step was tested with (on azd 1.40.0).

## Concept (5-min read)

Large language models are confident but stale: they only know what was in their training data, and they'll happily invent details about a destination they've never seen your notes on. **Retrieval-augmented generation (RAG)** fixes this by splitting the problem into two halves:

1. **Index once (offline).** You load the data you own — here, a JSON file of destination records — into a search index, one searchable document per record. Foundry IQ then wraps the index in a **knowledge source** (a pointer to the index; no data is copied) and a **knowledge base** (the retrieval endpoint agents call). You run both scripts once, out-of-band, exactly like you created the toolbox in Step 4.
2. **Retrieve on demand (online).** When TravelBuddy needs destination facts, it calls the knowledge base's one MCP tool, `knowledge_base_retrieve`, with a query it wrote for the current question. The knowledge base searches your index, reranks with the semantic ranker, and returns the best passages, each with a **title** the agent cites.

> **What's a "turn"?** One user message plus the agent's reply to it — one call to the agent's `/responses` endpoint. A **session** is the sequence of turns that make up one conversation. A turn can contain *several* model round-trips when the model calls tools, so the agent can retrieve, read the results, and retrieve again — all in one turn.

### Why not a context provider?

The Agent Framework also ships a ready-made way to ground an agent in Azure AI Search: the `AzureAISearchContextProvider`. A **context provider** runs *automatically, before* the model sees each turn, searches, and injects what it finds. That guarantees a search every turn — but **what it searches with** matters. In semantic mode, the provider joins every user and assistant message the host hands it into **one** query string, and the hosted runtime hands it the whole conversation so far:

```python
# AzureAISearchContextProvider.before_run (agent-framework)
filtered_messages = [m for m in context.input_messages
                     if m.text.strip() and m.role in ["user", "assistant"]]
if self.mode == "semantic":
    query = "\n".join(msg.text for msg in filtered_messages)   # the whole history
```

Ground TravelBuddy with that provider (plus a small debug provider that logs each query), ask about Tokyo, then follow up with `And about Paris?`, and the second query carries the first question, the agent's **entire** Tokyo answer, and only then the three new words:

```text
[RAG] query='What can I do in Tokyo from the index?'
[RAG] hits=['[Source: marrakech] ...', '[Source: tokyo] ...', '[Source: vancouver] ...']

[RAG] query='What can I do in Tokyo from the index?\nFrom the Tokyo index, you can
             focus on:\n- Quiet gardens\n- Neon crossings\n- Tiny restaurants\n ...
             \nAnd about Paris?'
[RAG] hits=['[Source: tokyo] ...', '[Source: marrakech] ...', '[Source: vancouver] ...']
```

![TravelBuddy grounded with AzureAISearchContextProvider instead of Foundry IQ: Foundry Toolkit Hosted Agent Playground showing a two-turn TravelBuddy session — a Tokyo question answered from the index, then a Paris follow-up — beside the Session Details Logs pane, where a debug provider prints the RAG query and hits for each turn: the first query is just the question, while the second contains that question, the agent's entire Tokyo answer, and the new Paris one](.workshop/docs/assets/05-rag-query-accumulation.png)

That trace shows the two risks of automatic retrieval in a long conversation:

- **Retrieval contamination** — earlier turns shape the new query, so results drift toward what you already discussed (Tokyo is rank 1 for a Paris question).
- **Generation contamination** — earlier retrieved facts stay in the conversation and can colour the next answer, even when the new retrieval is correct.

Neither is an inherent flaw of context providers — a provider *can* be written to search with only the latest question — but you would have to build, test, and maintain that yourself. This step puts retrieval in a **tool** instead:

| | Context provider (`AzureAISearchContextProvider`) | Foundry IQ through the toolbox (this step) |
|---|---|---|
| When retrieval runs | Automatically, before every turn | When the agent decides it needs facts |
| Query | Built by the provider (here: the whole conversation) | Written by the agent for the current question |
| How results arrive | Injected ahead of the conversation | As a tool result the agent asked for |
| Retrieval pipeline | Your code (`top_k`, mode, filters) | Managed by Foundry IQ (search, semantic rerank, titles for citations) |
| Visibility | Invisible unless you log it | Every call is a tool span in **Traces**, with its query and results |
| Reuse | One provider per agent | One knowledge base any agent or toolbox can use |
| Cost | A search every turn | A search only when called |

Two honest trade-offs come with the tool:

- **Retrieval is optional.** A tool is called when the *model* decides to. TravelBuddy's instructions tell it exactly when to retrieve, which is enough for a travel assistant — but if your application must **guarantee** retrieval on every request, use a deterministic step (or a context provider) instead.
- **Tool results stay in the session.** The hosted runtime keeps each tool call **and its result** in the conversation history, so old results are still visible to the model on later turns. Using a tool makes retrieval explicit; it does not erase history. That's why the instructions you add tell TravelBuddy to retrieve again whenever the destination changes and never to reuse earlier results for a different destination — and why each test below starts a new session.

### Where everything lives, and who calls what

```mermaid
flowchart LR
  subgraph offline["Once, from your laptop (signed in as you)"]
    J["destinations.json"] -->|"provision_index.py"| I[("Search index<br/>your-prefix-destinations")]
    I -->|"provision_kb.py"| KS["Knowledge source<br/>your-prefix-destinations-ks"]
    KS --> KB["Knowledge base<br/>your-prefix-travel-kb"]
  end
  subgraph online["On demand, deployed (as the agent's instance identity)"]
    U["Traveler"] --> A["TravelBuddy<br/>hosted agent"]
    A -->|"MCP tool call"| T["Foundry Toolbox<br/>new version"]
    T -->|"agentic-identity connection"| M["Knowledge base MCP endpoint<br/>knowledge_base_retrieve"]
  end
  M --> KB
```

- **You** run the two scripts with your own Entra ID sign-in (`DefaultAzureCredential`), using the roles from [Prerequisites](#prerequisites).
- **The deployed agent** never talks to Search directly. It calls the toolbox; the toolbox calls the knowledge base's MCP endpoint through a **project connection** whose auth type is **agentic identity** — a token for the agent's **instance identity**, with audience `https://search.azure.com`. That identity gets `Search Index Data Reader`, nothing broader. No key, secret, or connection string is involved anywhere.
- **The traveler's identity is not passed to Search.** Search sees the agent, so every TravelBuddy user can retrieve every document in your index, and a service-scope reader can read **every** index on the shared service. Keep workshop data non-sensitive; permission-aware retrieval per user is a different setup, out of scope here.
- The knowledge base is **model-free**: minimal reasoning effort and extractive output. TravelBuddy already writes the query and composes the answer, so the knowledge base only retrieves and ranks — it needs no model deployment and no role on your Foundry resource.

Helpful references:

- [What is Foundry IQ?](https://learn.microsoft.com/azure/foundry/agents/concepts/what-is-foundry-iq)
- [Agentic retrieval overview](https://learn.microsoft.com/azure/search/agentic-retrieval-overview) and [RAG in Azure AI Search](https://learn.microsoft.com/azure/search/retrieval-augmented-generation-overview)
- [Create a search index knowledge source](https://learn.microsoft.com/azure/search/agentic-knowledge-source-how-to-search-index) and [create a knowledge base](https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-create-knowledge-base)
- [Call the knowledge base MCP endpoint](https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-retrieve#call-the-mcp-endpoint)
- [Foundry Toolbox](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/toolbox) and [tool authentication](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/tool-authentication#configure-a-connection-for-each-authentication-type)
- [Agent identity](https://learn.microsoft.com/azure/foundry/agents/concepts/agent-identity)

## Steps

### 1. Look at the corpus

Open `travel_indexer/data/destinations.json`. Each record is a destination with a short summary and a few highlights — ten cities, from Lisbon to Auckland. For example:

```json
{
  "id": "reykjavik",
  "city": "Reykjavik",
  "country": "Iceland",
  "summary": "A compact northern capital that works well as a base for winter lights, geothermal pools, coastal walks, and Golden Circle day trips.",
  "highlights": [
    "Book northern lights tours with a free re-try policy",
    "Pack windproof layers even for short city walks",
    "Use public pools for an affordable local geothermal experience"
  ]
}
```

This is the data you own. Add or edit records freely — anything you index here becomes answerable, and re-running the two scripts picks up your edits.

The Lisbon record also carries a deliberately synthetic fact — `TravelBuddy's internal concierge desk code for Lisbon is LIS-CANARY-4718`. It's a **canary token**: an invented string the model has no ordinary reason to know, so if the agent returns it, that's a strong signal the answer came from retrieval. You'll use it under [Try it](#try-it). (For proof rather than a strong signal, invent your own token, index it, and never publish it — this one lives in a public template repository, so it can't be guaranteed absent from a future model's training data.)

### 2. Build your index

Open `travel_indexer/provision_index.py` and read it — you're expected to understand it, not just run it. The parts that matter:

- **`content`** is the searchable text. `load_destinations()` flattens each record's city, country, summary, and highlights into one string, so search matches on all of it.
- **`sourceName`** holds a readable title per record, `TravelBuddy destinations: <City>`. The **semantic configuration** (`destinations-semantic`) makes it the **title** field and `content` the content field. Foundry IQ needs that configuration to rank results, and the title is what the knowledge base returns with each result — the citation TravelBuddy shows.
- **`RECREATE = True`** deletes and rebuilds the index each run, which is convenient while you experiment. Search refuses to delete an index that a knowledge source still points at, so on a rebuild the script first removes **your** knowledge base and knowledge source (`delete_knowledge_layer`). **After every rerun of `provision_index.py`, run `provision_kb.py` again** — it recreates both under the same names, so your toolbox keeps working.
- Documents are uploaded with `merge_or_upload_documents`, so re-running is idempotent.

Open `.env` at the repo root and fill in the two Search variables of the Step 5 block. Leave `KNOWLEDGE_BASE_MCP_ENDPOINT` and `TOOLBOX_ENDPOINT_V2` empty for now — `provision_kb.py` prints the first in the next section, and `azd ai toolbox connection add` prints the second in [step 4](#4-add-the-knowledge-base-to-your-toolbox). Only the scripts and the `azd` commands in this step read these values — the agent reaches Search through the toolbox:

```dotenv
# Step 5: Azure AI Search endpoint and index name for the Foundry IQ knowledge
# base scripts in travel_indexer/, the knowledge base MCP endpoint that
# provision_kb.py prints, and the toolbox version that adds the knowledge base.
AZURE_AI_SEARCH_ENDPOINT=https://<search-name>.search.windows.net
AZURE_AI_SEARCH_INDEX_NAME=<your-prefix>-destinations
KNOWLEDGE_BASE_MCP_ENDPOINT=
TOOLBOX_ENDPOINT_V2=
```

Two things to get right:

- The endpoint **must** start with `https://` (a plain `http://` or scheme-less value fails with `Bearer token authentication is not permitted for non-TLS protected (non-https) URLs`).
- `.env` does **not** expand `${WORKSHOP_RESOURCE_PREFIX}`, so write the literal index name with your actual prefix, e.g. `foundry-workshop-destinations`. On a shared Search service, the prefix is what keeps your index apart from everyone else's, so both scripts stop before touching Search unless the name is exactly `<your-prefix>-destinations`.

Then run the script from the repo root — with `uv` (uses your `.venv` without activating it):

<!-- terminal -->
```bash
uv run python travel_indexer/provision_index.py
```

…or with `python` in your activated virtual environment:

<!-- terminal -->
```bash
python travel_indexer/provision_index.py
```

The first run prints:

```text
Creating index 'foundry-workshop-destinations'...
Uploading 10 destination document(s)...
Done. TravelBuddy's destination index is ready.
```

A rerun first prints `Removing knowledge base '…-travel-kb' and knowledge source '…-destinations-ks' if present; rerun provision_kb.py afterwards.` and `Deleting existing index '…'...` before recreating it.

> The scripts load `.env` with `override=True`, so the value in `.env` wins even if you previously ran `export AZURE_AI_SEARCH_ENDPOINT=...` in this shell — just correct `.env` and rerun the script.

### 3. Create your knowledge base

Open `travel_indexer/provision_kb.py`. It is short, and every line is a Foundry IQ concept:

- **`build_knowledge_source()`** creates a **search index knowledge source** named `<your-prefix>-destinations-ks`. It is a pointer to your index — no data is copied — that names the semantic configuration to rank with and the fields to return with each result (`id`, `sourceName`).
- **`build_knowledge_base()`** creates the **knowledge base** `<your-prefix>-travel-kb` over that knowledge source, with **minimal** retrieval reasoning effort and **extractive** output. That's the model-free setup from the [Concept](#concept-5-min-read): the knowledge base searches and ranks your passages but doesn't plan queries or write answers with a model — TravelBuddy does both.
- Both calls are `create_or_update_*`, so rerunning is safe.
- At the end it prints the knowledge base's **MCP endpoint** — the URL your toolbox will call — as a ready-to-paste `KNOWLEDGE_BASE_MCP_ENDPOINT=` line. The `api-version` is pinned to `2026-10-01`; keep it exactly as printed.

Run it from the repo root:

<!-- terminal -->
```bash
uv run python travel_indexer/provision_kb.py
```

…or `python travel_indexer/provision_kb.py`. You should see:

```text
Creating or updating knowledge source 'foundry-workshop-destinations-ks'...
Creating or updating knowledge base 'foundry-workshop-travel-kb'...
Done. TravelBuddy's knowledge base is ready.
Add this line to .env (the next step reads it from there):
KNOWLEDGE_BASE_MCP_ENDPOINT=https://<search-name>.search.windows.net/knowledgebases/foundry-workshop-travel-kb/mcp?api-version=2026-10-01
```

**Copy the last line into `.env`**, replacing the empty `KNOWLEDGE_BASE_MCP_ENDPOINT=` — the next step reads it from there. You can also see your index, knowledge source, and knowledge base in the Azure portal under your Search service.

### 4. Add the knowledge base to your toolbox

Your toolbox already exists from Step 4, and its versions are **immutable**: you don't edit version 1, you create **version 2** with one more tool. That keeps the Step 4 version untouched as your rollback. (Re-running `azd ai toolbox create` from an edited `toolbox.yaml` doesn't work here — the toolbox already exists.) Two commands do it:

1. **`azd ai connection create`** adds a **project connection** that stores *where* the knowledge base is (`--target`) and *how* to authenticate (`--auth-type agentic-identity` for the token audience `https://search.azure.com`). It holds no secret — the token is issued at call time for the calling agent's identity.
2. **`azd ai toolbox connection add`** creates a new toolbox version from the latest one plus that connection. The toolbox then lists the knowledge base's MCP tool next to web search, Code Interpreter, and flights.

Run them **from the repo root** (like `azd ai toolbox create` in Step 4, they need the current azd environment). They load `.env` first and take the knowledge base endpoint from `KNOWLEDGE_BASE_MCP_ENDPOINT`, so make sure you added the line `provision_kb.py` printed:

<!-- terminal -->
```bash
# bash / zsh — run from the repo root
set -a; source .env; set +a

azd ai connection create "${WORKSHOP_RESOURCE_PREFIX}-travel-kb-mcp" \
  --kind remote-tool \
  --target "$KNOWLEDGE_BASE_MCP_ENDPOINT" \
  --auth-type agentic-identity \
  --audience https://search.azure.com \
  --metadata "ApiType=Azure"

azd ai toolbox connection add "${WORKSHOP_RESOURCE_PREFIX}-travel-toolbox" \
  "${WORKSHOP_RESOURCE_PREFIX}-travel-kb-mcp"
```

<!-- terminal -->
```powershell
# PowerShell — run from the repo root
Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
  $name, $value = $_ -split '=', 2
  Set-Item "Env:$($name.Trim())" $value.Trim().Trim('"').Trim("'")
}

azd ai connection create "$($env:WORKSHOP_RESOURCE_PREFIX)-travel-kb-mcp" `
  --kind remote-tool `
  --target $env:KNOWLEDGE_BASE_MCP_ENDPOINT `
  --auth-type agentic-identity `
  --audience https://search.azure.com `
  --metadata "ApiType=Azure"

azd ai toolbox connection add "$($env:WORKSHOP_RESOURCE_PREFIX)-travel-toolbox" `
  "$($env:WORKSHOP_RESOURCE_PREFIX)-travel-kb-mcp"
```

The first command prints `Connection "<your-prefix>-travel-kb-mcp" created in project "<project>".` The second prints the new version and its endpoint:

```text
Created toolbox <your-prefix>-travel-toolbox version 2.
Connections: <your-prefix>-travel-kb-mcp
Endpoint: https://<account>.services.ai.azure.com/api/projects/<project>/toolboxes/<your-prefix>-travel-toolbox/versions/2/mcp?api-version=v1
The default version is unchanged; run `azd ai toolbox publish "<your-prefix>-travel-toolbox" "2"` to promote.
```

**Copy that `Endpoint:` into `.env` as `TOOLBOX_ENDPOINT_V2`** — the deployed agent switches to it in [Run and deploy](#run-and-deploy-travelbuddy). Leave `TOOLBOX_ENDPOINT` alone: it stays on the Step 4 version, which local runs use (see [Run it locally](#run-it-locally-optional)). Lost it? `azd ai toolbox versions list "<your-prefix>-travel-toolbox"` lists the versions, and `azd ai toolbox show "<your-prefix>-travel-toolbox" --version 2 --output json` shows one with its endpoint.

> **Not version 2?** Every `connection add` creates a new version, so your number is higher if the toolbox already had more than the Step 4 version (for example, you ran this step twice). Use the number your command printed wherever this page says `2` — `TOOLBOX_ENDPOINT_V2` is only a key name and holds whichever version you got.

At runtime the new tool appears as `<your-prefix>-travel-kb-mcp___knowledge_base_retrieve` — the connection name, then the knowledge base's one tool. It takes `queries`, a list of one to four search strings, so the agent can look up two destinations in one call.

#### Does the knowledge base tool require approval?

No — and it's worth knowing why. In Step 4 each tool in `toolbox.yaml` says `require_approval: "never"` explicitly ([Step 4](.workshop/docs/steps/04-toolbox.md)). `azd ai toolbox connection add` writes **no** `require_approval` for the knowledge base tool, and `FoundryToolbox` in `main.py` maps each tool's setting to an Agent Framework approval mode:

| `require_approval` on the toolbox tool | What TravelBuddy does |
|---|---|
| missing (the knowledge base tool) | Calls it automatically, like `"never"` |
| `"never"` (the Step 4 tools) | Calls it automatically |
| `"always"` | Stops before the call and returns an **approval request** that your client must approve before the tool runs |
| any other value | Fails when it loads the toolbox |

Check it yourself — the Step 4 tools show `"require_approval": "never"`, and the knowledge base tool shows no `require_approval` at all:

<!-- terminal -->
```bash
azd ai toolbox show "${WORKSHOP_RESOURCE_PREFIX}-travel-toolbox" --version 2 --output json
```

Automatic calls fit a **read-only** lookup into non-sensitive data, made with a read-only role. If you ever add a tool that changes something (books, pays, deletes), set it to `"always"` — and then your client needs an approval loop, which `azd ai agent invoke` and this workshop don't build. See [Tool approval](https://learn.microsoft.com/agent-framework/agents/tools/tool-approval) in the Agent Framework docs.

### 5. Teach TravelBuddy when and how to retrieve in `travel_assistant/main.py`

`FoundryToolbox(credential)` already loads **every** tool in the toolbox version `TOOLBOX_ENDPOINT` points at, so the code needs no new import, client, or context provider. What it needs is **rules**: when to call the knowledge base, what to search for, and what to do with the results. Append them to the end of the `instructions` string, right after the Step 4 sentence about `itinerary.csv`:

```python
# travel_assistant/main.py — inside Agent(...)
        instructions=(
            # ... the Step 4 instructions stay as they are, ending with:
            "uploaded itinerary.csv (budget totals, currency conversion, charts). "
            # Foundry IQ retrieval rules: explicit, fresh, standalone, cited.
            "For destination facts (summaries, highlights, and local tips), "
            "call the knowledge base tool whose name ends in knowledge_base_retrieve. "
            "Write each query as a standalone request for the current question: "
            "resolve follow-ups such as 'And Reykjavik?' into 'Reykjavik winter "
            "highlights', keep constraints that still apply, drop those that no "
            "longer do, and ask which destination is meant when it is unclear. "
            "Call the tool again whenever the destination or constraints change; "
            "never reuse knowledge base results from an earlier turn for a "
            "different destination. "
            "Cite the title of every result you use, for example "
            "(Source: TravelBuddy destinations: Tokyo). "
            "If the results are empty or off-topic, retry once with a refined query, "
            "then say the knowledge base does not cover it instead of guessing. "
            "If the tool fails, say the knowledge base is unavailable, and label any "
            "web search results as web results, not knowledge base facts. "
            "Do not use the knowledge base for weather, local time, currency, or flights."
        ),
```

Each rule targets one multi-turn failure from the [Concept](#concept-5-min-read):

- **Standalone queries** — the agent rewrites `And Reykjavik?` into a complete search, keeping "winter" if it still applies and dropping "Tokyo". That is the query rewriting the context provider above does not do.
- **Fresh retrieval** — a new destination means a new tool call; earlier results in the session are not evidence for it.
- **Citations** — every fact names the title it came from, so you (and the traveler) can check it.
- **Honest failure** — empty results get one refined retry, then a plain "not covered"; a failing tool is reported as such, and web results are labelled as web results.
- **Scope** — the knowledge base is for destination facts only; the Step 2 tools and the toolbox keep their jobs.

Keep `default_options={"store": False}` and everything else from Step 4 as it is.

### 6. Update `azure.yaml`

The agent still reaches every toolbox tool through the **one** `TOOLBOX_ENDPOINT` it already has, and it never calls Search itself, so `azure.yaml` needs **no new `env` entry** — the `AZURE_AI_SEARCH_*` and `KNOWLEDGE_BASE_MCP_ENDPOINT` values stay in `.env` for the scripts and the connection command. Two things change. First, declare the minimum versions of the two `azd` extensions this step relies on, next to the ones already under `requiredVersions` at the top of the file:

```yaml
requiredVersions:
  azd: ">=1.37.0"
  extensions:
    azure.ai.agents: ">=1.0.0-beta.20"
    azure.ai.connections: ">=1.0.1"   # new: azd ai connection
    azure.ai.projects: ">=1.0.0-beta.14"
    azure.ai.toolboxes: ">=1.1.0"     # new: azd ai toolbox connection add
```

`azd` checks these on `azd deploy`, `azd up`, and `azd provision` — not when you run an `azd ai ...` command — which is why the [Prerequisites](#prerequisites) ask you to check the versions yourself first.

Second, update the service's description and tags, so the deployed agent describes what it now does:

```yaml
    description: TravelBuddy with function tools, a Foundry Toolbox, and a Foundry IQ knowledge base over a destinations index in Azure AI Search, reached through the toolbox.
    metadata:
      tags:
        # ... the Step 4 tags stay, then add:
        - RAG
        - Foundry IQ
```

Leave the rest of the file (`name`, `env`, `container`, …) exactly as it was in Step 4.

## Run and deploy TravelBuddy

**No `azd provision`** — the Search service is participant-provided, and the index, knowledge base, connection, and toolbox version were all created out-of-band above. The only new deployment setting is the **new toolbox version** in the azd env. Run every command from the **repo root**.

1. **Point the deployed agent at the new toolbox version.** azd keeps its own environment store (`.azure/<env-name>/.env`), separate from the repo `.env`, and `azure.yaml` resolves `TOOLBOX_ENDPOINT` from it. Copy the `TOOLBOX_ENDPOINT_V2` you saved in step 4 into the **azd env** as `TOOLBOX_ENDPOINT`:

   <!-- terminal -->
   ```bash
   # bash / zsh — run from the repo root
   set -a; source .env; set +a
   : "${TOOLBOX_ENDPOINT_V2:?Copy the endpoint printed by azd ai toolbox connection add into .env first}"
   azd env set TOOLBOX_ENDPOINT "$TOOLBOX_ENDPOINT_V2"
   ```

   <!-- terminal -->
   ```powershell
   # PowerShell — run from the repo root
   Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
     $name, $value = $_ -split '=', 2
     Set-Item "Env:$($name.Trim())" $value.Trim().Trim('"').Trim("'")
   }
   if ([string]::IsNullOrWhiteSpace($env:TOOLBOX_ENDPOINT_V2)) {
     throw "Copy the endpoint printed by azd ai toolbox connection add into .env first."
   }
   azd env set TOOLBOX_ENDPOINT $env:TOOLBOX_ENDPOINT_V2
   ```

   > **Why a separate key, and not `TOOLBOX_ENDPOINT` in `.env`?** `main.py` calls `load_dotenv(override=True)`, so on your machine the repo `.env` wins over the azd env — even under `azd ai agent run`. `.env` keeps the **Step 4 version** so local runs keep working: a local run signs in as **you**, and an agentic-identity connection [intentionally rejects a user token](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/tool-authentication#configure-a-connection-for-each-authentication-type). That one rejection fails the toolbox's **whole** tool list — web search, Code Interpreter, and flights included — not just the knowledge base tool. The deployed agent runs as its own identity, so the knowledge base is tested there. To try retrieval on your machine too, see [Run it locally](#run-it-locally-optional).

2. **(Optional) Check locally that nothing else broke.** Run `azd ai agent run`, then from a second terminal `azd ai agent invoke --local "Convert 180 EUR to USD."`. TravelBuddy still has its function tools and the Step 4 toolbox. Don't judge retrieval here: version 1 has no knowledge base tool, so destination answers can't be grounded locally unless you set up [Run it locally](#run-it-locally-optional). Stop the local server when you're done.

3. **Deploy to Foundry**:

   <!-- terminal -->
   ```bash
   azd deploy
   ```

   `azd` uploads `travel_assistant/` as source — now with the retrieval rules — and Foundry installs dependencies from `requirements.txt` using `remote_build` before rolling out a new hosted agent version with `TOOLBOX_ENDPOINT` set to toolbox version 2. No container registry or `azd provision` is needed.

4. **Grant the agent's instance identity read access to Search.** The knowledge base connection calls Search as the agent's **instance identity** (a per-agent Microsoft Entra service principal). It has no Search role by default, so grant it the least-privilege **`Search Index Data Reader`** — and nothing broader. Retrieve the principal ID from the **agent** (not a version), then assign the role. `SCOPE` is the same Search-service scope as in [Prerequisites](#prerequisites), and the assignment needs the same right to assign roles — if you don't have it, give your facilitator the principal ID from command 1.

   <!-- terminal -->
   ```bash
   # bash / zsh — AZURE_AI_PROJECT_ENDPOINT is already in your .env from earlier steps.
   set -a; source .env; set +a
   AGENT_NAME="${WORKSHOP_RESOURCE_PREFIX}-travel-buddy"

   # 1. Resolve the agent's instance identity principal ID.
   AGENT_IDENTITY="$(az rest --method GET \
     --url "${AZURE_AI_PROJECT_ENDPOINT}/agents/${AGENT_NAME}?api-version=v1" \
     --resource "https://ai.azure.com" \
     --query "instance_identity.principal_id" -o tsv)"

   # 2. Grant it read-only access to the Search service.
   SCOPE="/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.Search/searchServices/<search-name>"   # same as Prerequisites
   az role assignment create \
     --assignee-object-id "$AGENT_IDENTITY" \
     --assignee-principal-type ServicePrincipal \
     --role "Search Index Data Reader" \
     --scope "$SCOPE"
   ```

   <!-- terminal -->
   ```powershell
   # PowerShell — AZURE_AI_PROJECT_ENDPOINT is already in your .env from earlier steps.
   Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
     $name, $value = $_ -split '=', 2
     Set-Item "Env:$($name.Trim())" $value.Trim().Trim('"').Trim("'")
   }
   $AGENT_NAME = "${env:WORKSHOP_RESOURCE_PREFIX}-travel-buddy"

   # 1. Resolve the agent's instance identity principal ID.
   $AGENT_IDENTITY = az rest --method GET `
     --url "${env:AZURE_AI_PROJECT_ENDPOINT}/agents/${AGENT_NAME}?api-version=v1" `
     --resource "https://ai.azure.com" `
     --query "instance_identity.principal_id" -o tsv

   # 2. Grant it read-only access to the Search service.
   $SCOPE = "/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.Search/searchServices/<search-name>"   # same as Prerequisites
   az role assignment create `
     --assignee-object-id $AGENT_IDENTITY `
     --assignee-principal-type ServicePrincipal `
     --role "Search Index Data Reader" `
     --scope $SCOPE
   ```

   RBAC changes take a minute or two to propagate; retry afterward if the first call is refused.

   > **Do you re-grant this on every redeploy? No.** The instance identity belongs to the **agent**, not to an agent *version*. `azd deploy` publishes a new version of the same agent, so the identity — and this role assignment — **carry over**. Repeat the grant only if you **delete and recreate** the agent (a new agent gets a new instance identity) or **publish** it to an agent application, which creates a *distinct* identity that prior role assignments don't transfer to. See [Retrieve the agent identity for role assignments](https://learn.microsoft.com/azure/foundry/agents/how-to/manage-hosted-agent#retrieve-the-agent-identity-for-role-assignments) and [hosted agent permissions](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agent-permissions).
   >
   > **Why the agent identity and not the project managed identity?** The connection's auth type is **agentic identity**, so the token the toolbox sends to Search is issued for the agent that made the call. Granting per agent gives real least-privilege isolation: another agent in the same project gets nothing from your grant.

5. **Test a two-turn conversation on the deployed agent.** `azd ai agent invoke` keeps a session per agent, so two invokes in a row are two turns of **one** conversation. Start clean with `--new-session`, then follow up:

   <!-- terminal -->
   ```bash
   azd ai agent invoke --new-session "What does our destinations knowledge base say about winter in Tokyo?"
   azd ai agent invoke "And Reykjavik?"
   ```

   Expected: the first answer cites `TravelBuddy destinations: Tokyo` (and says if the record has nothing winter-specific); the second cites `TravelBuddy destinations: Reykjavik` — winter lights, geothermal pools, windproof layers — and nothing about Tokyo.

   Prefer a UI? Open the **Hosted Agent Playground** from the Foundry Toolkit (**Developer Tools** → **Build** → **Hosted Agent Playground**), pick your deployed agent and version, and use **New Session** to start each scenario clean.

6. **Read the trace.** If you connected Application Insights in [Step 2](.workshop/docs/steps/02-tools.md#optional-observe-travelbuddys-tool-calls-with-application-insights), open your agent in the Foundry portal and go to **Traces**. Each turn is an `invoke_agent` span with `chat` and `execute_tool` children. Open the knowledge base `execute_tool` span of the **second** turn: its arguments are the query TravelBuddy wrote (expect something like `Reykjavik winter highlights` — Reykjavik only, no Tokyo), and its result lists the passages with their titles. That's the whole observability story — query, tool call, results, and sources — with no logging code of your own.

7. **Make version 2 the toolbox default** once the deployed test passes:

   <!-- terminal -->
   ```bash
   azd ai toolbox publish "${WORKSHOP_RESOURCE_PREFIX}-travel-toolbox" 2
   ```

   Your agent doesn't depend on this — `TOOLBOX_ENDPOINT` names version 2 explicitly — but the default version is what the toolbox presents to anyone who doesn't pin one, so promote a version only after it works.

> **Rolling back** is one command plus a redeploy: `azd env set TOOLBOX_ENDPOINT "<your Step 4 version 1 endpoint>"`, then `azd deploy`. Version 1 was never modified.

### Run it locally (optional)

`azd ai agent run` reads `TOOLBOX_ENDPOINT` from `.env`, which still holds your Step 4 version 1. So locally TravelBuddy keeps its function tools, web search, Code Interpreter, and flights — but has **no knowledge base tool**. That's by design: the knowledge base connection uses the deployed agent's own identity, which doesn't exist on your machine (see the note under step 1).

To test retrieval on your machine anyway, give a **separate, local-only** toolbox a second knowledge base connection that uses **your** sign-in instead (`--auth-type user-entra-token`). The deployed agent and its toolbox are untouched. Run it from the repo root:

If you already created the local toolbox in an earlier attempt, delete that local toolbox first with `azd ai toolbox delete "${WORKSHOP_RESOURCE_PREFIX}-local-toolbox" --force` (or its PowerShell equivalent below). The connection command uses `--force` so it can update the existing local connection.

<!-- terminal -->
```bash
# bash / zsh — run from the repo root
set -a; source .env; set +a

azd ai connection create "${WORKSHOP_RESOURCE_PREFIX}-travel-kb-mcp-local" \
  --kind remote-tool \
  --target "$KNOWLEDGE_BASE_MCP_ENDPOINT" \
  --auth-type user-entra-token \
  --audience https://search.azure.com \
  --metadata "ApiType=Azure" \
  --force

azd ai toolbox create "${WORKSHOP_RESOURCE_PREFIX}-local-toolbox" \
  --from-file travel_toolbox/toolbox.yaml

azd ai toolbox connection add "${WORKSHOP_RESOURCE_PREFIX}-local-toolbox" \
  "${WORKSHOP_RESOURCE_PREFIX}-travel-kb-mcp-local"
```

<!-- terminal -->
```powershell
# PowerShell — run from the repo root
Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
  $name, $value = $_ -split '=', 2
  Set-Item "Env:$($name.Trim())" $value.Trim().Trim('"').Trim("'")
}

azd ai connection create "$($env:WORKSHOP_RESOURCE_PREFIX)-travel-kb-mcp-local" `
  --kind remote-tool `
  --target $env:KNOWLEDGE_BASE_MCP_ENDPOINT `
  --auth-type user-entra-token `
  --audience https://search.azure.com `
  --metadata "ApiType=Azure" `
  --force

azd ai toolbox create "$($env:WORKSHOP_RESOURCE_PREFIX)-local-toolbox" `
  --from-file travel_toolbox/toolbox.yaml

azd ai toolbox connection add "$($env:WORKSHOP_RESOURCE_PREFIX)-local-toolbox" `
  "$($env:WORKSHOP_RESOURCE_PREFIX)-travel-kb-mcp-local"
```

The last command prints version 2 of the local toolbox and its `Endpoint:`. Then:

1. In `.env`, **note your current `TOOLBOX_ENDPOINT`** (the Step 4 version 1), then replace it with that local `Endpoint:`.
2. If you previously created the knowledge source before correcting the index name in `.env`, run `uv run python travel_indexer/provision_kb.py` from the repo root now. It updates the knowledge source and knowledge base to match the configured index.
3. Run `azd ai agent run`, and from a second terminal `azd ai agent invoke --local "What does our destinations knowledge base say about Lisbon?"`. Expect a knowledge base tool call and, when the index contains the sample document, an answer citing `TravelBuddy destinations: Lisbon`. Retrieval uses **your** Entra identity. Step 5 requires `Search Index Data Contributor` for uploading documents; that role includes document read, but this local retrieval recipe has not been verified with only that role.
4. Before leaving this section or moving to Step 6, **restore the exact Step 4 endpoint in `.env`** and confirm `TOOLBOX_ENDPOINT` no longer points at the local toolbox. Then delete the local objects:

   <!-- terminal -->
   ```bash
   azd ai toolbox delete "${WORKSHOP_RESOURCE_PREFIX}-local-toolbox" --force
   azd ai connection delete "${WORKSHOP_RESOURCE_PREFIX}-travel-kb-mcp-local" --force
   ```

   <!-- terminal -->
   ```powershell
   azd ai toolbox delete "$($env:WORKSHOP_RESOURCE_PREFIX)-local-toolbox" --force
   azd ai connection delete "$($env:WORKSHOP_RESOURCE_PREFIX)-travel-kb-mcp-local" --force
   ```

Never point the **deployed** agent at the local toolbox: its connection signs in as the caller, not as the agent. If the OctoTrip flights server refuses calls (`403`), the local toolbox's whole tool list fails too — see [Step 4's troubleshooting](.workshop/docs/steps/04-toolbox.md#octotrip-refuses-calls-and-every-toolbox-tool-fails).

## Try it

Run each scenario on the **deployed** agent and start each one with `--new-session` (or **New Session** in the Playground), so earlier answers can't leak into it. Follow-ups stay in the same session on purpose — they are the multi-turn tests.

- **Follow-up rewriting** — `What does our destinations knowledge base say about winter in Tokyo?`, then `And Reykjavik?`. The second turn must retrieve again with a Reykjavik-only query and cite Reykjavik (see step 6 of Run and deploy for the trace).
- **Canary, then a switch** — `What is TravelBuddy's internal concierge desk code for Lisbon?` should return `LIS-CANARY-4718` with `(Source: TravelBuddy destinations: Lisbon)` — the **signal that retrieval ran**. Then ask `What about Tokyo?` in the same session: TravelBuddy must retrieve for Tokyo and say the knowledge base has no concierge code for it. Reusing Lisbon's code here would be exactly the generation contamination this step removes.
- **Not in the knowledge base** — `What does our destinations knowledge base say about Paris?`. There is no Paris record, so after at most one refined retry TravelBuddy should say the knowledge base doesn't cover Paris. If it offers web results instead, it must label them as web results.
- **Two destinations in one question** — `Compare Lisbon and Reykjavik from our knowledge base.` The tool takes up to four queries, so expect one call with a query per city, and citations for both.
- **Knowledge base plus flights** — `Plan a spring day in Lisbon from our knowledge base, then find flights from Seattle (SEA) to Lisbon (LIS).` Grounds on the Lisbon record **and** calls the flights MCP — two tools from the same toolbox.
- **No retrieval needed** — `Convert the average hotel price of €180/night to USD.` Uses the Step 2 currency tool and, per the scope rule, **no** knowledge base call. Check the trace: no knowledge base `execute_tool` span.

## Troubleshooting

### The deployed agent says the knowledge base is unavailable, or the tool returns `Forbidden`

The agent's instance identity can't read Search. Check, in order:

- You granted **`Search Index Data Reader`** to the **agent's** instance identity (step 4 of [Run and deploy](#run-and-deploy-travelbuddy)), at the Search **service** scope, and waited a minute or two for RBAC to propagate.
- The Search service's **API access control** is **Role-based access control** or **Both** — not API keys only.
- You didn't delete/recreate or publish the agent since the grant (either one creates a new identity — grant again).

### The deployed agent never calls the knowledge base

Look for a knowledge base `execute_tool` span in **Traces**. If there's none:

- **The agent runs an older toolbox version.** `azd env get-value TOOLBOX_ENDPOINT` must show `/versions/2/` (or your new version), and you must `azd deploy` after `azd env set` — environment values are baked into the agent version at deploy time.
- **The new instructions weren't deployed.** Check that `main.py` has the retrieval rules, then `azd deploy` from the repo root.
- **The model chose not to.** Tool calls are model-driven. Make the question explicit (`...from our destinations knowledge base`) and keep the instruction sentence that names `knowledge_base_retrieve`.

### Locally, the whole toolbox fails — no web search, no flights either

Two known causes:

- **`.env` points at the new toolbox version, or at a toolbox with the agentic-identity connection.** Locally you're signed in as yourself, and the knowledge base's agentic-identity connection rejects a user token. The toolbox then fails its **entire** tool list with error `-32007` (`AgenticIdentityToken auth type ... requires AgentInstanceClientId and AgentBlueprintClientId, or an ApplicationName`). `TOOLBOX_ENDPOINT` in `.env` must stay on the Step 4 version 1 (the new version belongs in `TOOLBOX_ENDPOINT_V2`), or point at the [local toolbox](#run-it-locally-optional) whose connection uses your sign-in. Test the agentic knowledge base on the deployed agent.
- **The OctoTrip flights server is refusing calls** (for example `403`). One failing MCP server fails the whole tool list too. Swap in the mock as described in [Step 4's troubleshooting](.workshop/docs/steps/04-toolbox.md#octotrip-refuses-calls-and-every-toolbox-tool-fails), then add the knowledge base to the recreated toolbox again with only the `azd ai toolbox connection add` command from [4. Add the knowledge base to your toolbox](#4-add-the-knowledge-base-to-your-toolbox) (the project connection still exists), and put the version it prints in `.env` as `TOOLBOX_ENDPOINT_V2` and copy it to the azd env again (step 1 of [Run and deploy](#run-and-deploy-travelbuddy)).

### `403` or `Forbidden` when running `provision_index.py` or `provision_kb.py`

Your user is missing a role or the service only accepts keys. Check the two roles from [Prerequisites](#prerequisites) on the right Search service, that **API access control** allows RBAC, and that `az login` uses the right tenant. RBAC changes take a minute or two to propagate.

### `RuntimeError: Set AZURE_AI_SEARCH_ENDPOINT in .env ...`

A script can't find a required value. Both scripts read `AZURE_AI_SEARCH_ENDPOINT`, `AZURE_AI_SEARCH_INDEX_NAME`, and `WORKSHOP_RESOURCE_PREFIX` from the repo-root `.env`. Fill them in (literal values, no `${...}`) and rerun.

### `RuntimeError: AZURE_AI_SEARCH_INDEX_NAME is '…', but it must be '…-destinations'`

The index name in `.env` doesn't match your `WORKSHOP_RESOURCE_PREFIX`. The scripts refuse to run so a typo can't delete or overwrite someone else's index on the shared Search service. Set `AZURE_AI_SEARCH_INDEX_NAME` to exactly the name the message prints, then rerun.

### `Bearer token authentication is not permitted for non-TLS protected (non-https) URLs`

`AZURE_AI_SEARCH_ENDPOINT` doesn't start with `https://`. Fix it in `.env` and rerun.

### The knowledge base or knowledge source is "not found" after rebuilding the index

Expected: with `RECREATE = True`, `provision_index.py` deletes your knowledge base and knowledge source before it can delete the index. Run `provision_kb.py` again — same names, so the toolbox connection keeps working without changes.

### `CannotDeleteIndex` when rerunning `provision_index.py`

Search won't delete an index that any knowledge source still points at. The script removes **your** `<your-prefix>-destinations-ks`, so another knowledge source must reference your index — for example one you created in the Azure portal by hand. Delete that knowledge source (Azure portal → your Search service), then rerun.

### `azd ai connection create` fails because the connection already exists

You ran it before. Add `--force` to overwrite the existing connection with the values you pass this time, then continue with `azd ai toolbox connection add` if you haven't run it yet.

### The knowledge base call returns `400`

Usually the MCP endpoint's `api-version`. The connection's `--target` must be the `KNOWLEDGE_BASE_MCP_ENDPOINT` value `provision_kb.py` printed, with `api-version=2026-10-01`; other versions (such as `2026-04-01`) are rejected. Fix the line in `.env` so it matches the printed one exactly, then rerun `azd ai connection create` from step 4, adding `--force` to overwrite the connection.

### Creating the knowledge source fails with a semantic ranker or region error

Foundry IQ needs the semantic ranker. Enable it on the Search service (Free plan is enough) and check the service is in a [region that supports agentic retrieval](https://learn.microsoft.com/azure/search/search-region-support). Ask your facilitator if it's the shared service.

### Retrieval returns `402`

The Search service used up its monthly **Free** agentic retrieval allowance. The service owner can switch it to the **Standard** plan (Basic tier and above), or wait for the monthly reset — see [enable or disable agentic retrieval](https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-enable-disable).

### Creating the knowledge base fails because the service is at its limit

The shared service already holds its maximum number of knowledge sources or knowledge bases (see the table in [Prerequisites](#prerequisites)). Ask your facilitator to clean up unused ones or move the class to a higher tier.

### `ModuleNotFoundError: No module named 'azure.search.documents'` or `ImportError: cannot import name 'KnowledgeBase'`

The scripts need `azure-search-documents` 12.1.0 or later, which `travel_assistant/requirements.txt` already lists. Install or upgrade it in the environment you run the scripts from: `uv pip install -U -r travel_assistant/requirements.txt` (or `pip install -U -r travel_assistant/requirements.txt`).

### The agent says the knowledge base has no entry for a city that is in `destinations.json`

Rule out the index first. In the Azure portal, open your Search service → **Indexes** → `<your-prefix>-destinations`: the **Documents** count should be **10** (or however many records you have). Run the city's name in **Search explorer**. If it's missing, fix `destinations.json` and rerun `provision_index.py`, then `provision_kb.py`. If it's there, check the trace: the query TravelBuddy wrote should name the city.

## Solution

> If you get stuck: [`.workshop/solutions/05-rag/`](.workshop/solutions/05-rag/)

## Upstream sample

> Based on the upstream [`17-foundry-iq-toolbox`](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents/agent-framework/responses/17-foundry-iq-toolbox) sample.
