from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.models import Comment

MAX_THEME_INPUT_COMMENTS = 300
MAX_BODY_CHARS = 420
THEME_BATCH_SIZE = 20
THEME_MAX_BATCHES = 6


@dataclass(slots=True)
class ThemeWorkflowResult:
    llm_enabled: bool
    provider: str | None
    model: str | None
    themes: list[dict[str, Any]]
    raw_step_a_output: str | None
    narrative: str
    error: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "llm_enabled": self.llm_enabled,
            "provider": self.provider,
            "model": self.model,
            "themes": self.themes,
            "raw_step_a_output": self.raw_step_a_output,
            "narrative": self.narrative,
            "error": self.error,
            "evidence_map": {
                theme["theme"]: [s["permalink"] for s in theme.get("support", [])]
                for theme in self.themes
            },
        }


def run_evidence_first_theme_workflow(
    comments: list[Comment],
    llm_client: Any,
) -> ThemeWorkflowResult:
    if llm_client is None:
        return ThemeWorkflowResult(
            llm_enabled=False,
            provider=None,
            model=None,
            themes=[],
            raw_step_a_output=None,
            narrative=(
                "LLM analysis is disabled because no API key was detected. "
                "Integrity metrics and raw exports are still available."
            ),
            error=None,
        )

    payload_comments = build_llm_comment_payload(comments)
    comments_by_id = {c.id: c for c in comments if c.id}

    (
        raw_themes,
        raw_step_a_output,
        batch_errors,
        successful_batches,
        attempted_batches,
    ) = collect_themes_in_batches(payload_comments, llm_client)

    if successful_batches == 0 and batch_errors:
        return ThemeWorkflowResult(
            llm_enabled=True,
            provider=getattr(llm_client, "provider", None),
            model=getattr(llm_client, "model", None),
            themes=[],
            raw_step_a_output=None,
            narrative="Theme extraction failed. See error details in analysis.json.",
            error=batch_errors[0],
        )

    themes = enforce_theme_evidence(raw_themes, comments_by_id)

    supported = [theme for theme in themes if theme["status"] == "SUPPORTED"]
    evidence_payload = {
        "themes": [
            {
                "theme": theme["theme"],
                "support": theme["support"],
            }
            for theme in supported
        ]
    }

    if not supported:
        if raw_step_a_output:
            narrative = (
                "Step A returned unstructured text/markdown instead of strict JSON. "
                "Raw output is shown below; no evidence-bound themes were validated."
            )
        else:
            narrative = "No supported themes were found (each claim needs at least 2 evidence comments)."
    else:
        try:
            narrative = llm_client.generate_narrative(evidence_payload)
        except Exception:  # noqa: BLE001
            narrative = default_narrative_from_supported_themes(supported)

    if batch_errors:
        error_text = (
            f"Theme extraction partial warnings: {len(batch_errors)}/{attempted_batches} "
            "batches failed. First error: "
            f"{batch_errors[0]}"
        )
    else:
        error_text = None

    return ThemeWorkflowResult(
        llm_enabled=True,
        provider=getattr(llm_client, "provider", None),
        model=getattr(llm_client, "model", None),
        themes=themes,
        raw_step_a_output=raw_step_a_output,
        narrative=narrative,
        error=error_text,
    )


def build_llm_comment_payload(comments: list[Comment]) -> list[dict[str, Any]]:
    pool = [c for c in comments if c.body.strip() and not (c.is_deleted or c.is_removed)]
    top_scored = sorted(
        pool,
        key=lambda c: (c.score if c.score is not None else -10**9),
        reverse=True,
    )[:200]
    newest = sorted(pool, key=lambda c: c.created_utc, reverse=True)[:100]

    merged: list[Comment] = []
    seen: set[str] = set()
    for item in top_scored + newest:
        if item.id in seen:
            continue
        merged.append(item)
        seen.add(item.id)
        if len(merged) >= MAX_THEME_INPUT_COMMENTS:
            break

    payload = []
    for c in merged:
        payload.append(
            {
                "comment_id": c.id,
                "permalink": c.permalink,
                "text": c.body[:MAX_BODY_CHARS],
            }
        )
    return payload


def enforce_theme_evidence(
    raw_themes: Any,
    comments_by_id: dict[str, Comment],
) -> list[dict[str, Any]]:
    if not isinstance(raw_themes, list):
        return []

    validated: list[dict[str, Any]] = []
    for raw_theme in raw_themes:
        if not isinstance(raw_theme, dict):
            continue
        name = str(raw_theme.get("theme") or "").strip()
        if not name:
            continue

        raw_support = raw_theme.get("support", [])
        support: list[dict[str, str]] = []
        seen_ids: set[str] = set()

        if isinstance(raw_support, list):
            for item in raw_support:
                if not isinstance(item, dict):
                    continue
                comment_id = str(item.get("comment_id") or "").strip()
                if not comment_id or comment_id in seen_ids:
                    continue
                source_comment = comments_by_id.get(comment_id)
                if source_comment is None:
                    continue
                permalink = str(item.get("permalink") or source_comment.permalink or "").strip()
                if not permalink:
                    continue
                support.append({"comment_id": comment_id, "permalink": permalink})
                seen_ids.add(comment_id)

        status = "SUPPORTED" if len(support) >= 2 else "UNSUPPORTED"
        validated.append(
            {
                "theme": name,
                "status": status,
                "support_count": len(support),
                "support": support,
                "note": "No evidence, no claim." if status == "UNSUPPORTED" else "",
            }
        )

    return validated


def default_narrative_from_supported_themes(themes: list[dict[str, Any]]) -> str:
    lines = []
    for theme in themes:
        refs = ", ".join(f"[{item['comment_id']}]" for item in theme.get("support", [])[:3])
        lines.append(f"- {theme['theme']} {refs}".strip())
    return "\n".join(lines)


def normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def collect_themes_in_batches(
    payload_comments: list[dict[str, Any]],
    llm_client: Any,
) -> tuple[list[dict[str, Any]], str | None, list[str], int, int]:
    if not payload_comments:
        return [], None, [], 0, 0

    chunks = split_into_chunks(payload_comments, size=THEME_BATCH_SIZE)[:THEME_MAX_BATCHES]

    merged_themes: list[dict[str, Any]] = []
    raw_outputs: list[str] = []
    errors: list[str] = []
    success_count = 0

    for idx, chunk in enumerate(chunks):
        try:
            raw = llm_client.generate_structured_themes(chunk)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            continue

        success_count += 1
        if isinstance(raw, dict):
            chunk_themes = raw.get("themes", [])
            if isinstance(chunk_themes, list):
                merged_themes.extend(chunk_themes)

            raw_text = normalize_optional_text(raw.get("_raw_text"))
            if raw_text:
                raw_outputs.append(f"Batch {idx + 1}:\\n{raw_text}")

    raw_step_a_output = "\\n\\n---\\n\\n".join(raw_outputs) if raw_outputs else None
    return merged_themes, raw_step_a_output, errors, success_count, len(chunks)


def split_into_chunks(items: list[Any], size: int) -> list[list[Any]]:
    if size <= 0:
        raise ValueError("Chunk size must be positive")
    return [items[i : i + size] for i in range(0, len(items), size)]
