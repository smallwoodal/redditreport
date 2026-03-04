from core.llm.client import (
    extract_anthropic_tool_input,
    resolve_anthropic_model_env,
    select_preferred_anthropic_model,
)


def test_select_preferred_anthropic_model_prefers_opus_family() -> None:
    model_ids = [
        "claude-sonnet-4-6",
        "claude-opus-4-5-20251101",
        "claude-haiku-4-5-20251001",
    ]

    selected = select_preferred_anthropic_model(model_ids)

    assert selected == "claude-opus-4-5-20251101"


def test_select_preferred_anthropic_model_respects_exclusions() -> None:
    model_ids = [
        "claude-opus-4-6",
        "claude-sonnet-4-6",
    ]

    selected = select_preferred_anthropic_model(
        model_ids,
        excluded_models={"claude-opus-4-6"},
    )

    assert selected == "claude-sonnet-4-6"


def test_resolve_anthropic_model_env_maps_deprecated_to_default() -> None:
    resolved = resolve_anthropic_model_env("claude-3-5-sonnet-latest")
    assert resolved == "claude-opus-4-5-20251101"


def test_resolve_anthropic_model_env_maps_alias_to_opus_45() -> None:
    resolved = resolve_anthropic_model_env("opus 4.5")
    assert resolved == "claude-opus-4-5-20251101"


def test_extract_anthropic_tool_input_reads_tool_payload() -> None:
    payload = {
        "content": [
            {"type": "text", "text": "working"},
            {
                "type": "tool_use",
                "name": "submit_themes",
                "input": {"themes": [{"theme": "Pricing", "support": []}]},
            },
        ]
    }

    parsed = extract_anthropic_tool_input(payload, "submit_themes")

    assert parsed == {"themes": [{"theme": "Pricing", "support": []}]}


def test_extract_anthropic_tool_input_returns_none_without_tool_use() -> None:
    payload = {"content": [{"type": "text", "text": "plain markdown output"}]}

    parsed = extract_anthropic_tool_input(payload, "submit_themes")

    assert parsed is None
