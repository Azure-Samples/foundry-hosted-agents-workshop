> ⚠️ This is a reference solution. Workshop participants should follow the steps in the root README and only consult this if stuck.

# Solution 07 — TravelBuddy as a manager-led group chat

Builds on Step 6: keeps every carried capability (function tools, the Foundry Toolbox with its Step 5 knowledge base tool, the local travel-guide Skill, and the required Foundry response-guardrails Skill) and splits TravelBuddy into a **Coordinator** (the group chat *manager*) plus **Flights / Hotels / Activities** specialists wired with `GroupChatBuilder`. Each round the Coordinator picks which specialist speaks next; when the plan is complete it terminates and writes the final answer. The whole graph is exposed as one agent via `workflow.as_agent()`, so hosting is unchanged.

## Layout

- `travel_assistant/` — the agent code. `coordinator.py` builds the group chat and each specialist gets a sliced capability set; the Activities specialist downloads the Foundry skill at runtime into a writable temp dir (`<tempdir>/foundry_downloaded_skills/`) and serves it plus the local skill via one `SkillsProvider` (the group chat manager returns structured output, so a skill it carried wouldn't reliably fire — the skills ride on the Activities specialist). `agents/{flights,hotels,activities}/specialist.yaml` cards document each role's instructions and tool/RAG/skill boundary (reference only — not azd files). Uploaded as source by `azd deploy`.
- `travel_indexer/` — the out-of-band Search setup (`provision_index.py`, `provision_kb.py`, `data/destinations.json`), a sibling of `travel_assistant/` (from Step 5).
- `foundry_skills/` — the out-of-band Foundry-skill authoring + upload (`provision_skills.py`, `skills/response-guardrails/SKILL.md`), a sibling of `travel_assistant/` (from Step 6). Never deployed — `azd deploy` uploads only `travel_assistant/`.
- `travel_toolbox/` — the Step 4 toolbox definition (`toolbox.yaml`). The Step 5 knowledge base was added to the live toolbox with `azd ai toolbox connection add`, not listed in this file.
- `azure.yaml` — the azd project file (copy it to your repo root); its `env` map passes `SKILL_NAMES`.
- `.env.example` — shared configuration, including `SKILL_NAMES`.

## Capability slices

| Specialist | Tools | Knowledge base (Step 5) | Skill |
| --- | --- | --- | --- |
| Coordinator | — | — | — (manager) |
| Flights | `get_weather`, `get_local_time`, `convert_currency`, toolbox (flight fares) | — (shares the toolbox, but its instructions say not to use the knowledge base) | — |
| Hotels | `convert_currency`, toolbox (web) | toolbox knowledge base tool, with citations | — |
| Activities | toolbox (web/reference) | toolbox knowledge base tool, with citations | travel-guide, response-guardrails |

## Run it

1. Copy `.env.example` to `.env` and fill in values (including `SKILL_NAMES`).
2. Sign in with Entra ID: `az login`. Uploading and downloading Foundry skills needs **Foundry User** (formerly Azure AI User) on the Foundry project, and the account must allow **public network access** (the Skills API does not support private networking).
3. Install dependencies: `pip install -r travel_assistant/requirements.txt`.
4. Provision the destinations index and knowledge base once (from Step 5): `python travel_indexer/provision_index.py`, then `python travel_indexer/provision_kb.py`. Local runs use your Step 4 `TOOLBOX_ENDPOINT` from `.env` (no knowledge base tool); the deployed agent uses the toolbox version with the knowledge base, set with `azd env set TOOLBOX_ENDPOINT` in Step 5.
5. Upload the Foundry skill once (re-run after editing its `SKILL.md`): `python foundry_skills/provision_skills.py`.
6. Start the hosted Responses server: `cd travel_assistant && python main.py`.

Try: `Help me plan a 5-day Tokyo trip: flights from Lisbon, a hotel near Shibuya under €200/night, and a day-trip suggestion.` — expect the manager to consult all three specialists.

Back to workshop: [../../README.md](../../README.md)

## TODOs

None.

## Upstream attribution

No single upstream sample; the group chat pattern follows the Agent Framework multi-agent [group chat orchestration](https://learn.microsoft.com/agent-framework/user-guide/agent-orchestration/group-chat) docs.
