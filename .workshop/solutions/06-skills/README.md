> ⚠️ This is a reference solution. Workshop participants should follow the steps in the root README and only consult this if stuck.

# Solution 06 — TravelBuddy with local **and** Foundry Skills

Builds on Step 5: keeps the function tools and the **Foundry Toolbox** (web search, Code Interpreter, OctoTrip flights, and — from Step 5 — the **Foundry IQ knowledge base** over the destinations index), and adds **two** Skills:

- a **local** Skill (`skills/travel-guide/`) that ships with the agent — a `SKILL.md` prompt/schema plus `scripts/create_travel_guide.py`, which renders a colorful, downloadable PDF travel guide (with a day-by-day itinerary) grounded in facts retrieved from the knowledge base; and
- a required **Foundry** Skill (`response-guardrails`) uploaded to the Foundry project out-of-band and downloaded by the agent at startup — reusable, domain-agnostic Responsible-AI guardrails that can be shared across agents in the project.

Both skills are served by a **single** `SkillsProvider.from_paths([local, downloaded], script_runner=...)`: the runner runs the local skill's `create_travel_guide.py`, while the Foundry skill is instruction-only, so the runner never fires for it.

## Layout

Four sibling folders plus a shared `.env` (same shape as after advancing to Step 6):

- `travel_assistant/` — the agent. Adds `skills/travel-guide/` (local) and a small startup download in `main.py` that fetches the Foundry skill into a writable temp dir (`<tempdir>/foundry_downloaded_skills/`) before serving both via one `SkillsProvider`. This is what `azd deploy` uploads as source for the managed Python runtime; `azure.yaml` (copy it to your repo root) now also passes `SKILL_NAMES`.
- `travel_indexer/` — the out-of-band Search setup (`provision_index.py`, `provision_kb.py`, `data/destinations.json`), a sibling of `travel_assistant/` (from Step 5).
- `foundry_skills/` — the out-of-band Foundry-skill authoring + upload (`provision_skills.py`, `skills/response-guardrails/SKILL.md`), a sibling of `travel_assistant/`. Never deployed — like `travel_indexer/`, it sits outside `travel_assistant/`, the only folder `azd deploy` uploads.
- `travel_toolbox/` — the Step 4 toolbox definition (`toolbox.yaml`), a sibling of `travel_assistant/`. The Step 5 knowledge base was added to the live toolbox with `azd ai toolbox connection add`, not listed in this file.
- `azure.yaml` — the azd project file (copy it to your repo root); its `env` map passes `SKILL_NAMES`.
- `.env.example` — shared configuration, including `SKILL_NAMES`.

**Source-of-truth discipline:** edit `foundry_skills/skills/response-guardrails/SKILL.md`, then re-run `provision_skills.py`. The agent re-downloads the skill at runtime into a writable temp dir (`<tempdir>/foundry_downloaded_skills/`) — never edit that copy (it is a throwaway cache, recreated each startup). Two copies is expected, and mirrors the indexer (source JSON vs. the live index).

## Run it

1. Copy `.env.example` to `.env` and fill in values (Foundry, your Step 4 `TOOLBOX_ENDPOINT`, the two `AZURE_AI_SEARCH_*` values, the `KNOWLEDGE_BASE_MCP_ENDPOINT` and `TOOLBOX_ENDPOINT_V2` used by Step 5, and `SKILL_NAMES`). The deployed agent uses the toolbox version with the knowledge base, which Step 5 copies from `TOOLBOX_ENDPOINT_V2` into the azd env with `azd env set TOOLBOX_ENDPOINT`.
2. Sign in with Entra ID: `az login`. Uploading and downloading Foundry skills needs **Foundry User** (formerly Azure AI User) on the Foundry project, and the account must allow **public network access** (the Skills API does not support private networking).
3. Install dependencies: `pip install -r travel_assistant/requirements.txt`.
4. Provision the destinations index and knowledge base once (from Step 5): `python travel_indexer/provision_index.py`, then `python travel_indexer/provision_kb.py`.
5. Upload the Foundry skill once (re-run after editing its `SKILL.md`): `python foundry_skills/provision_skills.py`.
6. Smoke-test the local skill script directly: `python travel_assistant/skills/travel-guide/scripts/create_travel_guide.py --city Lisbon --days 4`.
7. Start the hosted Responses server: `cd travel_assistant && python main.py`.

Try:

- `Make me a downloadable 4-day Lisbon travel guide using our destinations knowledge base. I like food, viewpoints, and history.` — loads the **local** travel-guide skill and writes a PDF. On the **deployed** agent the guide is grounded in knowledge base facts; a local run uses your Step 4 toolbox, which has no knowledge base tool.
- `Is it safe to travel to that region right now, and what vaccinations do I need?` — triggers the **Foundry** response-guardrails skill; the response should end with `GUARDRAILS-APPLIED`.

Back to workshop: [../../README.md](../../README.md)

## TODOs

None.

## Upstream attribution

Adapted from [07-skills](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents/agent-framework/responses/07-skills) (local Skill) and [12-foundry-skills](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents/agent-framework/responses/12-foundry-skills) (Foundry Skill) in `microsoft-foundry/foundry-samples`.
