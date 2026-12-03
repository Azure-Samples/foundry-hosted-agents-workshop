from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
STEP_5_ENV_KEYS = {
    "AZURE_AI_SEARCH_ENDPOINT",
    "AZURE_AI_SEARCH_INDEX_NAME",
    "KNOWLEDGE_BASE_MCP_ENDPOINT",
    "TOOLBOX_ENDPOINT_V2",
}
ENV_EXAMPLES = [ROOT / ".env.example"] + [
    ROOT / ".workshop" / "solutions" / solution / ".env.example"
    for solution in (
        "05-rag",
        "06-skills",
        "07-multi-agent",
        "08-workflow",
        "09-memory",
    )
]


def test_step_5_env_examples_define_all_step_5_keys():
    for path in ENV_EXAMPLES:
        keys = {
            line.partition("=")[0].strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#") and "=" in line
        }
        missing = STEP_5_ENV_KEYS - keys
        assert not missing, f"{path.relative_to(ROOT)} is missing Step 5 keys: {sorted(missing)}"
