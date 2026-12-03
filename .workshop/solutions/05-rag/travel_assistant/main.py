# travel_assistant/main.py
import os

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import FoundryToolbox, ResponsesHostServer
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

from tools import convert_currency, get_local_time, get_weather

load_dotenv(override=True)


def main() -> None:
    credential = DefaultAzureCredential()

    client = FoundryChatClient(
        project_endpoint=os.environ["AZURE_AI_PROJECT_ENDPOINT"],
        model=os.environ["AZURE_AI_MODEL_DEPLOYMENT_NAME"],
        credential=credential,
    )

    # FoundryToolbox resolves the toolbox endpoint from the environment
    # (TOOLBOX_ENDPOINT, or FOUNDRY_PROJECT_ENDPOINT + TOOLBOX_NAME), authenticates
    # every request with the credential, and transparently forwards the platform
    # per-request call-id to the toolbox. The hosting server enters the agent, which
    # connects the toolbox on first use and closes it at shutdown.
    toolbox = FoundryToolbox(credential)

    tools = [
        get_weather,
        get_local_time,
        convert_currency,
        toolbox,
    ]

    agent = Agent(
        client=client,
        name="travel-buddy",
        instructions=(
            "You are TravelBuddy, a friendly travel assistant. "
            "Give practical, concise advice for trip planning, including local context, "
            "budget awareness, and safety-minded tips. "
            "Use your tools for weather, local time, and currency conversion "
            "when the traveler asks time-sensitive questions. Keep answers brief. "
            "Use the Foundry Toolbox for flight search (when the traveler gives no "
            "departure date, call get_local_time and use the date part of its "
            "iso_time as today's date), for web search of current "
            "travel advisories and events, and for Code Interpreter to analyze an "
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
        tools=tools,
        default_options={"store": False},
    )

    ResponsesHostServer(agent).run()


if __name__ == "__main__":
    main()
