> ⚠️ This is a reference solution. Workshop participants should follow the steps in the root README and only consult this if stuck.

# Solution 05 — TravelBuddy grounded by Foundry IQ through the toolbox

Builds on Step 4: keeps the function tools (`get_weather`, `get_local_time`, `convert_currency`) and the **Foundry Toolbox** (web search, Code Interpreter, OctoTrip flights), and adds a **Foundry IQ knowledge base** over a curated destinations index in Azure AI Search. The knowledge base joins the toolbox as one more tool (`knowledge_base_retrieve`), so TravelBuddy decides when to retrieve, writes a standalone query for the current question, and cites what it gets back. There is no context provider and no Search client in the agent code.

## Layout

This solution mirrors the repo layout after advancing to Step 5 — three sibling folders plus a shared `.env`:

- `azure.yaml` — the azd project file (copy it to your repo root). Its `travel-buddy` service still passes only `TOOLBOX_ENDPOINT` for tools: the agent reaches Search through the toolbox, so it needs no `AZURE_AI_SEARCH_*` values.
- `travel_assistant/` — the agent (`main.py`, `tools.py`, `requirements.txt`, `data/itinerary.csv`). This is what `azd deploy` uploads as source for the managed Python runtime.
- `travel_indexer/` — the out-of-band setup scripts: `provision_index.py` (your destinations index, with a semantic configuration), `provision_kb.py` (your knowledge source and knowledge base), and `data/destinations.json`. A sibling of `travel_assistant/`, so it is never included in the agent source package.
- `travel_toolbox/` — the Step 4 toolbox definition (`toolbox.yaml`). The knowledge base is added to the live toolbox with `azd ai toolbox connection add`, not listed in this file.
- `.env.example` — shared configuration, a sibling of all three folders.

## Run it

Run every command from the repo root after loading `.env` into your shell (see the Step 5 doc for the PowerShell equivalents).

1. Copy `.env.example` to `.env` and fill in values (Foundry, your Step 4 `TOOLBOX_ENDPOINT`, and the two `AZURE_AI_SEARCH_*` values). `KNOWLEDGE_BASE_MCP_ENDPOINT` comes from `provision_kb.py` and `TOOLBOX_ENDPOINT_V2` from `azd ai toolbox connection add`, both in step 4 below.
2. Sign in with Entra ID: `az login`.
3. Install the dependencies: `uv pip install -r travel_assistant/requirements.txt` (or `pip install -r travel_assistant/requirements.txt`).
4. Build your index, then your knowledge base:

   ```bash
   python travel_indexer/provision_index.py
   python travel_indexer/provision_kb.py
   ```

   `provision_index.py` rebuilds the index (`RECREATE = True`), so it first deletes your knowledge base and knowledge source — Search won't delete an index a knowledge source still uses. Always run `provision_kb.py` again after it; the names don't change, so the toolbox connection keeps working. `provision_kb.py` ends by printing a `KNOWLEDGE_BASE_MCP_ENDPOINT=...` line: add it to `.env`.

5. Add the knowledge base to your toolbox (reload `.env` first so `KNOWLEDGE_BASE_MCP_ENDPOINT` is set):

   ```bash
   azd ai connection create "${WORKSHOP_RESOURCE_PREFIX}-travel-kb-mcp" \
     --kind remote-tool --target "$KNOWLEDGE_BASE_MCP_ENDPOINT" \
     --auth-type agentic-identity --audience https://search.azure.com \
     --metadata "ApiType=Azure"
   azd ai toolbox connection add "${WORKSHOP_RESOURCE_PREFIX}-travel-toolbox" \
     "${WORKSHOP_RESOURCE_PREFIX}-travel-kb-mcp"
   ```

   This creates a new toolbox version and prints its versioned `Endpoint:`. Put it in `.env` as `TOOLBOX_ENDPOINT_V2`, then copy it into the azd env for the deployed agent: `azd env set TOOLBOX_ENDPOINT "$TOOLBOX_ENDPOINT_V2"` (after loading `.env`). Keep the Step 4 version in `TOOLBOX_ENDPOINT` in `.env`: local runs sign in as you, the toolbox rejects your user token for the agent-identity connection, and that failure makes the whole toolbox tool list fail, not just the knowledge base tool. To test retrieval locally, point `.env`'s `TOOLBOX_ENDPOINT` at a separate local toolbox whose connection uses `--auth-type user-entra-token`, as the step doc's *Run it locally* section explains.

   The new tool has no `require_approval` setting (`connection add` doesn't write one), and `FoundryToolbox` treats a missing setting as "no approval", so TravelBuddy calls the knowledge base without pausing — like the Step 4 tools, which say `require_approval: "never"` explicitly.
6. Deploy: `azd deploy`.
7. Grant the agent's instance identity read access to Search (below), then test the **deployed** agent.

Try, in one conversation: `What does our destinations index say about winter in Tokyo?` then `And Reykjavik?` — the second answer should cite `TravelBuddy destinations: Reykjavik`, and the second tool call in **Traces** should ask about Reykjavik only.

To prove retrieval actually ran, ask `What is TravelBuddy's internal concierge desk code for Lisbon?` — it should return `LIS-CANARY-4718` with a citation, a canary token that lives only in your index and can't be recalled from training data.

Once it passes, make the new version the toolbox default: `azd ai toolbox publish "${WORKSHOP_RESOURCE_PREFIX}-travel-toolbox" <new-version>`.

## Identity and roles

- **You** (to run the two scripts): **`Search Service Contributor`** (create the index, knowledge source, and knowledge base) and **`Search Index Data Contributor`** (upload documents) on the Search service, plus the **`Foundry Project Manager`** role on the project you already hold from Step 1 — [adding a project connection](https://learn.microsoft.com/azure/foundry/how-to/connections-add#prerequisites) needs it (`Foundry User` can use connections but not add them).
- **The deployed agent** (to retrieve): the knowledge base connection uses **agentic identity**, so the toolbox calls Search as the agent's **instance identity**, never as your user. Grant that identity the least-privilege **`Search Index Data Reader`** role on the Search service, or the knowledge base tool returns `Forbidden`. The knowledge base is model-free (minimal reasoning, extractive output), so the Search service needs no role on your Foundry model.

```bash
AGENT_NAME="${WORKSHOP_RESOURCE_PREFIX}-travel-buddy"   # AZURE_AI_PROJECT_ENDPOINT is already in your .env
AGENT_IDENTITY="$(az rest --method GET --url "${AZURE_AI_PROJECT_ENDPOINT}/agents/${AGENT_NAME}?api-version=v1" \
  --resource "https://ai.azure.com" --query "instance_identity.principal_id" -o tsv)"
az role assignment create --assignee-object-id "$AGENT_IDENTITY" \
  --assignee-principal-type ServicePrincipal --role "Search Index Data Reader" \
  --scope "/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.Search/searchServices/<search-name>"
```

This grant is **one-time per agent** and survives `azd deploy` redeploys (the instance identity belongs to the agent, not the version). Re-grant only if you delete/recreate or **publish** the agent (publishing creates a distinct identity — prior roles don't carry over). An agentic-identity connection [intentionally rejects a user token](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/tool-authentication#configure-a-connection-for-each-authentication-type), so test the knowledge base on the **deployed** agent: a local run signed in as you can't prove knowledge base access. See [manage-hosted-agent](https://learn.microsoft.com/azure/foundry/agents/how-to/manage-hosted-agent#retrieve-the-agent-identity-for-role-assignments), [agent-identity](https://learn.microsoft.com/azure/foundry/agents/concepts/agent-identity), and [Toolbox](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/toolbox).

To roll back, point `TOOLBOX_ENDPOINT` at your Step 4 toolbox version again and redeploy.

Back to workshop: [../../README.md](../../README.md)

## TODOs

None.

## Upstream attribution

Adapted from [17-foundry-iq-toolbox](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents/agent-framework/responses/17-foundry-iq-toolbox) in `microsoft-foundry/foundry-samples`.
