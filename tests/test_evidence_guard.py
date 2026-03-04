from core.analysis.themes import (
    collect_themes_in_batches,
    enforce_theme_evidence,
    run_evidence_first_theme_workflow,
)
from core.models import Comment


def make_comment(comment_id: str) -> Comment:
    return Comment(
        id=comment_id,
        author="u",
        created_utc=1700000000,
        score=1,
        body="text",
        depth=0,
        parent_id=None,
        permalink=f"https://www.reddit.com/comments/{comment_id}",
        is_deleted=False,
        is_removed=False,
    )


def test_evidence_guard_marks_unsupported_when_under_two_refs() -> None:
    comments_by_id = {
        "c1": make_comment("c1"),
        "c2": make_comment("c2"),
    }

    raw_themes = [
        {
            "theme": "Supported Theme",
            "support": [
                {
                    "comment_id": "c1",
                    "permalink": "https://www.reddit.com/comments/c1",
                },
                {
                    "comment_id": "c2",
                    "permalink": "https://www.reddit.com/comments/c2",
                },
            ],
        },
        {
            "theme": "Unsupported Theme",
            "support": [
                {
                    "comment_id": "c1",
                    "permalink": "https://www.reddit.com/comments/c1",
                }
            ],
        },
    ]

    validated = enforce_theme_evidence(raw_themes, comments_by_id)
    by_theme = {item["theme"]: item for item in validated}

    assert by_theme["Supported Theme"]["status"] == "SUPPORTED"
    assert by_theme["Supported Theme"]["support_count"] == 2

    assert by_theme["Unsupported Theme"]["status"] == "UNSUPPORTED"
    assert by_theme["Unsupported Theme"]["support_count"] == 1


class _RawOnlyClient:
    provider = "anthropic"
    model = "test-model"

    def generate_structured_themes(self, comments_payload):  # noqa: ANN001
        return {
            "themes": [],
            "_raw_text": "- Theme: Pricing complaints\n- Evidence: [abc123]",
        }

    def generate_narrative(self, evidence_payload):  # noqa: ANN001
        return "Should not be called in this test"


def test_theme_workflow_preserves_raw_step_a_output_when_unstructured() -> None:
    comments = [make_comment("c1"), make_comment("c2")]
    result = run_evidence_first_theme_workflow(comments, _RawOnlyClient())
    result_dict = result.to_dict()

    assert result_dict["llm_enabled"] is True
    assert result_dict["themes"] == []
    assert result_dict["raw_step_a_output"] is not None
    assert "unstructured text/markdown" in result_dict["narrative"]


class _BatchClient:
    provider = "anthropic"
    model = "test-model"

    def generate_structured_themes(self, comments_payload):  # noqa: ANN001
        first_id = comments_payload[0]["comment_id"]
        if any(item["comment_id"] == "c3" for item in comments_payload):
            raise RuntimeError("transient batch error")
        return {
            "themes": [
                {
                    "theme": f"Theme {first_id}",
                    "support": [
                        {
                            "comment_id": comments_payload[0]["comment_id"],
                            "permalink": comments_payload[0]["permalink"],
                        }
                    ],
                }
            ]
        }


def test_collect_themes_in_batches_merges_and_tracks_errors() -> None:
    payload = []
    for i in range(1, 22):
        payload.append(
            {
                "comment_id": f"c{i}",
                "permalink": f"https://x/c{i}",
                "text": f"text {i}",
            }
        )

    themes, raw_text, errors, success_count, attempted = collect_themes_in_batches(
        payload,
        _BatchClient(),
    )

    assert attempted == 2
    assert success_count == 1
    assert len(themes) == 1
    assert raw_text is None
    assert len(errors) == 1
