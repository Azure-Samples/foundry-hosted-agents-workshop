# travel_assistant/coordinator.py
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
from agent_framework.foundry import FoundryChatClient, FoundryMemoryProvider
from agent_framework_foundry_hosting import FoundryToolbox
from azure.ai.projects.aio import AIProjectClient
from azure.identity import DefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential as AsyncDefaultAzureCredential
from dotenv import load_dotenv

from tools import convert_currency, get_local_time, get_weather

load_dotenv(override=True)

# In Steps 8-9 the workflow (workflow.py) is the runtime — main.py hosts it, and it
# builds its agent nodes from the specialist factories below. The finalize_itinerary
# node owns the final deliverable (travel-guide PDF + response-guardrails); see
# FINALIZE_INSTRUCTIONS in workflow.py.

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
- Cover only the flight part, then stop — do not assemble the complete trip plan and don't address the traveler directly. Your findings are passed to downstream steps that consolidate the plan and write the traveler-facing answer."""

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
- Cover only the lodging part, then stop — do not assemble the complete trip plan and don't address the traveler directly. Your findings are passed to downstream steps that consolidate the plan and write the traveler-facing answer."""

ACTIVITIES_INSTRUCTIONS = """You are the Activities specialist for TravelBuddy.

Scope:
- Suggest experiences, day trips, food areas, museum days, outdoor options, and rainy-day alternatives.

Tools (always use these rather than answering from memory):
- The knowledge base tool (its name ends in knowledge_base_retrieve) for destination facts before making specific recommendations. Write each query as a standalone request for the current question (resolve a follow-up such as 'And Reykjavik?' into 'Reykjavik winter highlights'), call it again whenever the destination or constraints change, and never reuse earlier results for a different destination. Cite the title of every result you use, for example (Source: TravelBuddy destinations: Tokyo). If the results are empty or off-topic, retry once with a refined query, then say the knowledge base does not cover it instead of guessing; if the tool fails, say the knowledge base is unavailable and label web search results as web results.
- The toolbox's web search for current events, advisories, and source-backed guidance.

Boundaries:
- Do not choose flights or hotels.
- Never stop to ask the traveler for details. If something wasn't given, assume the obvious default — a moderate pace, a mix of food, culture, and outdoor options, and the requested trip length (three nights if unstated, so schedule the arrival day, the full days between, and the departure day) — and label it as an assumption.
- Cover only the activities part, then stop — do not assemble the complete trip plan and don't address the traveler directly. Your findings are passed to downstream steps that consolidate the plan and write the traveler-facing answer."""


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


def _build_memory_provider(client: FoundryChatClient) -> FoundryMemoryProvider:
    """Give each specialist durable, per-user memory backed by a Foundry Memory Store.

    We reuse the ``AIProjectClient`` the FoundryChatClient already created (via
    ``client.project_client``) so the memory provider shares the same auth context.
    ``scope="{{$userId}}"`` is a hosting placeholder the runtime replaces with the
    caller's user id, so each traveler gets their own isolated memories.
    """
    memory_store_name = os.environ["MEMORY_STORE_NAME"]
    return FoundryMemoryProvider(
        project_client=client.project_client,
        memory_store_name=memory_store_name,
        scope="{{$userId}}",
        # Extract and store memories immediately so the workshop's teach-then-recall
        # flow works in one session. The default is 300s (5 min); in production keep
        # the delay to batch updates and reduce cost.
        update_delay=0,
    )


def make_client(credential=None) -> FoundryChatClient:
    """Create the shared Foundry chat client used by every specialist."""
    return FoundryChatClient(
        project_endpoint=os.environ["AZURE_AI_PROJECT_ENDPOINT"],
        model=os.environ["AZURE_AI_MODEL_DEPLOYMENT_NAME"],
        credential=credential or DefaultAzureCredential(),
        # Required so client.project_client can call the preview beta.memory_stores
        # API that FoundryMemoryProvider depends on.
        allow_preview=True,
    )


# --- Specialist factories -------------------------------------------------
# One source of truth: the durable workflow (workflow.py) builds its agent nodes
# from these factories.


def create_flights_agent(client: FoundryChatClient, credential=None) -> Agent:
    """Flights: weather + local time + currency, plus the toolbox (OctoTrip MCP is flight search)."""
    credential = credential or DefaultAzureCredential()
    toolbox = FoundryToolbox(credential)
    memory = _build_memory_provider(client)
    return Agent(
        client=client,
        name="FlightsSpecialist",
        instructions=FLIGHTS_INSTRUCTIONS,
        tools=[get_weather, get_local_time, convert_currency, toolbox],
        context_providers=[memory],
        default_options={"store": False},
    )


def create_hotels_agent(client: FoundryChatClient, credential=None) -> Agent:
    """Hotels: currency + the toolbox (web search and the Foundry IQ knowledge base)."""
    credential = credential or DefaultAzureCredential()
    toolbox = FoundryToolbox(credential)
    memory = _build_memory_provider(client)
    return Agent(
        client=client,
        name="HotelsSpecialist",
        instructions=HOTELS_INSTRUCTIONS,
        tools=[convert_currency, toolbox],
        context_providers=[memory],
        default_options={"store": False},
    )


def create_activities_agent(client: FoundryChatClient, credential=None) -> Agent:
    """Activities: the toolbox (web search and the Foundry IQ knowledge base)."""
    credential = credential or DefaultAzureCredential()
    toolbox = FoundryToolbox(credential)
    memory = _build_memory_provider(client)
    return Agent(
        client=client,
        name="ActivitiesSpecialist",
        instructions=ACTIVITIES_INSTRUCTIONS,
        tools=[toolbox],
        context_providers=[memory],
        default_options={"store": False},
    )
