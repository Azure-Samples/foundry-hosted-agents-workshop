"""TravelBuddy multi-agent Coordinator — build the group chat.

Everything you already wrote in earlier steps is carried over for you: the
instruction constants (translated from the ``agents/<name>/`` slices, including the
Step 5 knowledge base rules), the Step 6 trusted script runner and skills provider,
the manager
``Coordinator``, and the ``GroupChatBuilder`` graph.

**Your job is the one TODO below: complete the specialist block.** ``FlightsSpecialist``
is written for you as the worked example — add ``HotelsSpecialist`` and
``ActivitiesSpecialist`` the same way, by reading each ``agents/<name>/specialist.yaml``
card (identity and instructions at the top, ``capabilities:`` below) and
translating it into an ``Agent(...)``.
That capability slicing is what this step teaches. Follow Step 7 in the root
``README.md``.

The per-specialist ``agents/<name>/specialist.yaml`` cards
*describe* each specialist's role and capability boundary, but nothing loads them
at runtime — **this file is the executable source of truth**, so keep the two in
sync: the card is the reviewable contract, this file is what runs.

Stuck? The complete, runnable version lives at
.workshop/solutions/07-multi-agent/travel_assistant/coordinator.py.
"""

import asyncio
import io
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from agent_framework import (
    Agent,
    FileSkill,
    FileSkillScript,
    Skill,
    SkillScript,
    SkillsProvider,
)
from agent_framework.foundry import FoundryChatClient
from agent_framework.orchestrations import GroupChatBuilder
from agent_framework_foundry_hosting import FoundryToolbox
from azure.ai.projects.aio import AIProjectClient
from azure.identity import DefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential as AsyncDefaultAzureCredential
from dotenv import load_dotenv

from tools import convert_currency, get_local_time, get_weather

load_dotenv(override=True)

# The Coordinator is the group chat MANAGER (the GroupChatBuilder orchestrator): each
# round it reads the conversation and returns a STRUCTURED routing decision
# (which specialist speaks next, or terminate with the final answer). The framework
# doesn't strip a manager's tools, but a skill it carried wouldn't reliably fire —
# its turn produces that routing decision, not a free tool-driven answer — so, unlike
# Steps 1-6, this Coordinator deliberately has no tools and no context providers.
# The final deliverable — the travel-guide PDF and the response-guardrails check —
# therefore rides on the Activities specialist (a group chat participant that owns the
# skills provider). The manager selects Activities last and relays its guarded guide as
# the final answer. Step 8's workflow adds a dedicated finalize node that CAN own the
# deliverable and guard the actual final synthesis. See the Step 7 doc for the full
# explanation.
COORDINATOR_INSTRUCTIONS = """You are TravelBuddy's Coordinator — the manager of a group chat between three specialists (FlightsSpecialist, HotelsSpecialist, ActivitiesSpecialist). Read the traveler's request and the conversation so far, then decide who should speak next, or whether the plan is complete.

Routing:
- FlightsSpecialist: flight timing, airports, routes, layovers, weather risk, arrival windows, and fare-related currency questions.
- HotelsSpecialist: lodging areas, budgets, amenities, and neighbourhood trade-offs.
- ActivitiesSpecialist: experiences, day trips, destination guidance, day-by-day itineraries, and the downloadable PDF trip guide.

Managing the conversation:
- Pick the ONE specialist who owns the next missing piece of the answer, and let each specialist finish before you choose the next one.
- For a complete trip plan, gather flight and hotel details first, then choose ActivitiesSpecialist LAST so it folds everything into the itinerary, produces the final PDF trip guide, and runs the response-guardrails check.
- Terminate once the traveler's request is fully answered. When you terminate, write the final answer for the traveler: present the complete plan, and include the ActivitiesSpecialist's guarded guide and its PDF link verbatim — do not rewrite or drop them. Keep the specialists' (Source: ...) knowledge base citations next to the facts they support.
- You never call tools yourself — only the specialists do. You route and synthesize.

Plan first, ask almost never:
- Do NOT interrogate the traveler. Missing details are normal — route to a specialist and let it plan with sensible defaults (one traveler, economy, a three-night trip departing about four weeks out, mid-range budget), then surface those assumptions in your final answer so the traveler can correct them in a follow-up.
- Never ask about dates, traveler count, cabin class, or budget: those always have a reasonable default.
- Never open with a question. If a detail has no substitute — the destination, or the departure city when the traveler wants concrete flights — deliver the rest of the plan first, then close with that ONE question. Never repeat a question you already asked."""

FLIGHTS_INSTRUCTIONS = """You are the Flights specialist for TravelBuddy.

Scope:
- Compare flight timing, routing, nearby airports, layovers, and arrival windows.
- Always report concrete fares/prices for the flights you recommend, and convert them to the traveler's currency when asked.

Tools (always use these rather than answering from memory):
- Flight search in the toolbox for real routes, times, and fares. If no departure date is given, call get_local_time first, use the date part of its iso_time as today's date, and search an outbound about four weeks out. Search the return leg separately, using the requested trip length (three nights if unstated), and price the two legs together.
- get_weather when travel timing or disruption risk matters.
- convert_currency when the traveler gives or asks for prices in another currency.

Boundaries:
- Do not choose hotels or activities.
- Do not use the knowledge base tool; destination facts belong to the Hotels and Activities specialists.
- Never invent a departure city. If the traveler didn't give one, give the flight guidance that doesn't depend on it (best booking window, the usual airports and routings into the destination, and a rough fare range), and say plainly that a concrete route and fare need their departure city.
- Never stop to ask the traveler for details. If something wasn't given, assume the obvious default — one traveler, economy, and a round trip departing about four weeks out for the requested trip length (three nights if unstated) — and label it as an assumption in your findings so it can be corrected later.
- Cover only the flight part, then stop — the Coordinator manages the group chat and decides who speaks next. The Coordinator is the one who talks to the traveler, so report your findings for the Coordinator rather than addressing the traveler directly."""

HOTELS_INSTRUCTIONS = """You are the Hotels specialist for TravelBuddy.

Scope:
- Recommend neighbourhoods and lodging trade-offs.
- Respect budget, dates, accessibility, room type, and must-have amenities.

Tools (always use these rather than answering from memory):
- The knowledge base tool (its name ends in knowledge_base_retrieve) for destination facts before recommending neighbourhoods or areas. Write each query as a standalone request for the current question (resolve a follow-up such as 'And Reykjavik?' into 'Reykjavik neighbourhoods to stay in'), call it again whenever the destination or constraints change, and never reuse earlier results for a different destination. Cite the title of every result you use, for example (Source: TravelBuddy destinations: Tokyo). If the results are empty or off-topic, retry once with a refined query, then say the knowledge base does not cover it instead of guessing; if the tool fails, say the knowledge base is unavailable and label web search results as web results.
- The toolbox's web search for current rates, availability signals, and source-backed lodging guidance.
- convert_currency for nightly budgets and total-stay estimates.

Boundaries:
- Do not invent live availability.
- Do not plan full-day activities unless they affect neighbourhood choice.
- Never stop to ask the traveler for details. If something wasn't given, assume the obvious default — one room, mid-range budget, and the trip dates already in the conversation — or, if none are there yet, the requested trip length (three nights if unstated) starting about four weeks out — and label it as an assumption in your findings so it can be corrected later.
- Cover only the lodging part, then stop — the Coordinator manages the group chat and decides who speaks next. The Coordinator is the one who talks to the traveler, so report your findings for the Coordinator rather than addressing the traveler directly."""

# Activities owns the final deliverable in Step 7 (see the Coordinator note above): the
# LOCAL travel-guide skill (always present) renders the PDF trip guide, and the FOUNDRY
# response-guardrails skill checks the answer. If you skipped the Foundry skill in Step 6,
# drop the response-guardrails line below and serve only the local skill — see the Step 7 doc.
ACTIVITIES_INSTRUCTIONS = """You are the Activities specialist for TravelBuddy.

Scope:
- Suggest experiences, day trips, food areas, museum days, outdoor options, and rainy-day alternatives.
- Produce the trip's downloadable, shareable PDF guide once the plan is clear.

Tools (always use these rather than answering from memory):
- The knowledge base tool (its name ends in knowledge_base_retrieve) for destination facts before making specific recommendations. Write each query as a standalone request for the current question (resolve a follow-up such as 'And Reykjavik?' into 'Reykjavik winter highlights'), call it again whenever the destination or constraints change, and never reuse earlier results for a different destination. Cite the title of every result you use, for example (Source: TravelBuddy destinations: Tokyo). If the results are empty or off-topic, retry once with a refined query, then say the knowledge base does not cover it instead of guessing; if the tool fails, say the knowledge base is unavailable and label web search results as web results.
- The toolbox's web search for current events, advisories, and source-backed guidance.

Skills (always use these):
- Use the travel-guide skill to turn the plan into a downloadable, shareable PDF trip guide.
- Apply the response-guardrails skill to every response you produce.

Boundaries:
- Do not choose flights or hotels.
- Never stop to ask the traveler for details. If something wasn't given, assume the obvious default — a moderate pace, a mix of food, culture, and outdoor options, and the requested trip length (three nights if unstated, so schedule the arrival day, the full days between, and the departure day) — and label it as an assumption.
- You are usually chosen LAST, so fold the flight and hotel details already in the conversation into the itinerary and the final PDF guide. Then stop — the Coordinator relays your guarded guide to the traveler."""


def run_local_skill_script(
    skill: Skill, script: SkillScript, args: dict[str, Any] | list[str] | None = None
) -> str:
    """Run a trusted file-based skill script with positional CLI arguments."""
    if not isinstance(skill, FileSkill) or not isinstance(script, FileSkillScript):
        return "Error: only file-based skill scripts can be run by this runner."

    skill_path = Path(skill.path).resolve()
    script_path = Path(script.full_path).resolve()
    if skill_path != script_path and skill_path not in script_path.parents:
        return f"Error: script '{script.name}' resolves outside the skill directory."

    command = [sys.executable, str(script_path)]
    if isinstance(args, list):
        for item in args:
            if not isinstance(item, str):
                return (
                    f"Error: script '{script.name}' only accepts string CLI arguments, "
                    f"but received a {type(item).__name__}."
                )
        command.extend(args)
    elif args is not None:
        return (
            f"Error: script '{script.name}' expects positional CLI arguments as a list "
            f"of strings, but received {type(args).__name__}."
        )

    try:
        completed = subprocess.run(
            command, cwd=skill_path, capture_output=True, check=False, text=True, timeout=60
        )
    except subprocess.TimeoutExpired:
        return f"Error: script '{script.name}' timed out after 60 seconds."

    if completed.returncode != 0:
        details = completed.stderr.strip() or completed.stdout.strip() or "no error output was produced."
        return f"Error: script '{script.name}' failed with exit code {completed.returncode}: {details}"
    return completed.stdout.strip() or f"Script '{script.name}' completed successfully."


class TrustedSkillsProvider(SkillsProvider):
    """A ``SkillsProvider`` that runs its skill tools without an approval gate.

    agent-framework registers every skill tool (``load_skill``,
    ``read_skill_resource``, ``run_skill_script``) with
    ``approval_mode="always_require"``. The documented opt-out,
    ``ToolApprovalMiddleware``, needs an ``AgentSession``, which the hosted
    ``ResponsesHostServer`` does not provide -- so an unattended run would stall
    on an approval request. These skills are authored in this repo (and the
    trusted runner is armed for local skills only), so we register their tools
    without the gate.

    Workshop shortcut, not a production pattern: disabling approval lets the
    hosted agent run unattended, but it trades away the human review that guards
    ``run_skill_script`` from executing untrusted code. In production, keep the
    gate and run the agent in a client flow that supplies an ``AgentSession`` so
    each script call can be approved by a human (or a policy). Use
    ``never_require`` only for skills whose provenance you fully control.
    """

    def _create_tools(self, skills):
        tools = super()._create_tools(skills)
        for tool in tools:
            tool.approval_mode = "never_require"
        return tools


LOCAL_SKILLS_DIR = Path(__file__).parent / "skills"
# The deployed container's app directory is read-only, so download into the OS
# temp dir (writable both locally and in the hosted container).
FOUNDRY_DOWNLOADED_SKILLS_DIR = Path(tempfile.gettempdir()) / "foundry_downloaded_skills"
SKILL_DOWNLOAD_TIMEOUT_SECONDS = 60.0


def _foundry_skill_names() -> list[str]:
    """Parse SKILL_NAMES, treating an unresolved ${VAR}/{{VAR}} as empty."""
    raw = os.environ.get("SKILL_NAMES", "").strip()
    if (raw.startswith("${") and raw.endswith("}")) or (raw.startswith("{{") and raw.endswith("}}")):
        raw = ""
    parsed = [name.strip().strip('"').strip("'") for name in raw.split(",")]
    return [name for name in parsed if name]


def _safe_extract_zip(zf: zipfile.ZipFile, dest_dir: Path) -> None:
    """Unpack a downloaded skill archive, rejecting entries that escape dest_dir (zip-slip guard)."""
    dest_root = dest_dir.resolve()
    for member in zf.infolist():
        target = (dest_root / member.filename).resolve()
        if dest_root != target and dest_root not in target.parents:
            raise RuntimeError(f"Refusing unsafe zip entry '{member.filename}'.")
    zf.extractall(dest_dir)


async def _download_foundry_skills(endpoint: str, names: list[str]) -> None:
    """Download each named Foundry skill into the temp foundry_downloaded_skills/<name>/ cache."""
    if FOUNDRY_DOWNLOADED_SKILLS_DIR.exists():
        shutil.rmtree(FOUNDRY_DOWNLOADED_SKILLS_DIR)
    FOUNDRY_DOWNLOADED_SKILLS_DIR.mkdir(parents=True)
    async with (
        AsyncDefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint, credential=credential, allow_preview=True) as project,
    ):
        for name in names:
            stream = await project.beta.skills.download(name)
            data = b"".join([chunk async for chunk in stream])
            skill_dir = FOUNDRY_DOWNLOADED_SKILLS_DIR / name
            skill_dir.mkdir()
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                _safe_extract_zip(zf, skill_dir)
            if not (skill_dir / "SKILL.md").is_file():
                raise RuntimeError(f"Foundry skill '{name}' has no SKILL.md at its archive root.")


def _build_skills_provider() -> TrustedSkillsProvider:
    """Download the required Foundry skill(s), then serve them and the local skill from ONE provider.

    Carried from your Step 6 ``main.py`` (the Foundry-enabled version). Skipped the
    Foundry skill in Step 6? Replace this body with your local-only provider and drop
    the response-guardrails line from ``ACTIVITIES_INSTRUCTIONS`` above.

    The local travel-guide skill needs the trusted ``run_local_skill_script`` runner to
    execute create_travel_guide.py. Both folders share one ``from_paths`` so their skill
    tools never collide, but a ``script_filter`` arms the runner for local skills only, so a
    downloaded (remote) skill can never execute local code even if it shipped a script.
    """
    names = _foundry_skill_names()
    if not names:
        raise RuntimeError(
            "SKILL_NAMES is empty. Upload the Foundry skill once with "
            "`python foundry_skills/provision_skills.py`, then set "
            'SKILL_NAMES=response-guardrails so the agent can download it at startup.'
        )
    asyncio.run(
        asyncio.wait_for(
            _download_foundry_skills(os.environ["AZURE_AI_PROJECT_ENDPOINT"], names),
            timeout=SKILL_DOWNLOAD_TIMEOUT_SECONDS,
        )
    )
    downloaded_names = set(names)
    return TrustedSkillsProvider.from_paths(
        [LOCAL_SKILLS_DIR, FOUNDRY_DOWNLOADED_SKILLS_DIR],
        script_runner=run_local_skill_script,
        # Trusted runner is armed for local skills only; a downloaded Foundry skill
        # (matched by name) can never run a script even if its archive shipped one.
        script_filter=lambda skill_name, _path: skill_name not in downloaded_names,
    )


def build_travel_coordinator() -> Agent:
    """Build the Coordinator + specialists group chat and expose it as a single agent."""
    credential = DefaultAzureCredential()
    client = FoundryChatClient(
        project_endpoint=os.environ["AZURE_AI_PROJECT_ENDPOINT"],
        model=os.environ["AZURE_AI_MODEL_DEPLOYMENT_NAME"],
        credential=credential,
    )

    # Carried capabilities from Steps 4-6, wired per agent below. The skills provider
    # (LOCAL travel-guide + the FOUNDRY response-guardrails skill downloaded at
    # startup, see _build_skills_provider) rides on the Activities participant —
    # a skill on the group chat manager (Coordinator) wouldn't reliably fire, since its
    # turn returns a structured routing decision (see COORDINATOR_INSTRUCTIONS).
    # The toolbox also carries the Step 5 Foundry IQ knowledge base tool, so every
    # specialist that holds it can retrieve destination facts; the instructions
    # decide who does (Hotels and Activities) and who doesn't (Flights).
    toolbox = FoundryToolbox(credential)
    skills = _build_skills_provider()

    # The Coordinator is the group chat MANAGER (orchestrator_agent): each round it
    # returns a structured next-speaker/terminate decision, so it has no tools and no
    # context providers. The `description` fields on the specialists feed the manager's
    # auto-generated routing prompt, so keep them crisp.
    coordinator = Agent(
        client=client,
        name="Coordinator",
        instructions=COORDINATOR_INSTRUCTIONS,
        default_options={"store": False},
    )

    # ------------------------------------------------------------------
    # TODO (the exercise): complete the specialist block — Flights is done,
    # add Hotels and Activities.
    #
    # Read each agents/<name>/specialist.yaml card and translate it into an
    # Agent(...) below:
    #   - `name:`        -> name=...            (the manager routes by name)
    #   - `description:` -> description=...     (feeds the manager's routing prompt)
    #   - `instructions:`-> instructions=<the matching constant above>
    #   - `capabilities.tools:`  -> tools=[...]   (function tools + `toolbox`)
    #   - `capabilities.rag:`    -> nothing extra: the knowledge base is a tool inside
    #                               `toolbox`, and the instructions say when to call it
    #   - `capabilities.skills:` -> context_providers=[skills]   (Activities only)
    # Give every specialist default_options={"store": False}, exactly as in Steps 1-6.
    #
    # The worked example — Flights, from agents/flights/:
    flights = Agent(
        client=client,
        name="FlightsSpecialist",
        description="Handles flight timing, routing, airport, weather-risk, and currency questions.",
        instructions=FLIGHTS_INSTRUCTIONS,
        tools=[get_weather, get_local_time, convert_currency, toolbox],
        default_options={"store": False},
    )

    # Now do the same for the other two, from agents/hotels/ and agents/activities/:
    #   hotels     -> currency + toolbox (web search and the knowledge base).
    #   activities -> toolbox (web search and the knowledge base), AND the
    #                 skills provider, so this participant owns the travel-guide PDF and
    #                 the response-guardrails check.
    # hotels = Agent(...)
    # activities = Agent(...)
    # ------------------------------------------------------------------

    # GroupChatBuilder wires a manager (orchestrator_agent) to each participant with
    # bidirectional edges: every round the Coordinator picks the next specialist or
    # terminates with the final answer, then the workflow completes (IDLE) — it never
    # parks on a request_info, so a follow-up question in the same conversation is just
    # the next run against the restored history. max_rounds caps the number of
    # orchestrator rounds; note the round counter is checkpoint-restored, so the cap is
    # CUMULATIVE across the whole hosted conversation, not per turn. A normal turn ends
    # when the Coordinator terminates well before the cap; 40 leaves ample headroom for a
    # multi-turn planning session while still stopping a manager that never terminates.
    workflow = (
        GroupChatBuilder(
            participants=[flights, hotels, activities],
            orchestrator_agent=coordinator,
            max_rounds=40,
        )
        .build()
    )

    return workflow.as_agent()
