from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import bleach
import markdown as md

from core.models import ThreadMeta


ALLOWED_REPORT_HTML_TAGS = [
    "a",
    "blockquote",
    "br",
    "code",
    "em",
    "h1",
    "h2",
    "h3",
    "hr",
    "li",
    "ol",
    "p",
    "pre",
    "strong",
    "table",
    "tbody",
    "td",
    "th",
    "thead",
    "tr",
    "ul",
]

ALLOWED_REPORT_HTML_ATTRIBUTES = {
    "a": ["href", "title", "target", "rel"],
    "th": ["colspan", "rowspan"],
    "td": ["colspan", "rowspan"],
}


def build_report_markdown(
    meta: ThreadMeta,
    coverage: dict[str, Any],
    spot_checks: list[dict[str, Any]],
    manual_check_lane: list[dict[str, Any]],
    sentiment: dict[str, Any],
    themes: dict[str, Any],
) -> str:
    lines: list[str] = []

    lines.append("# Reddit Report")
    lines.append("")
    lines.append(f"Generated (UTC): {datetime.now(tz=timezone.utc).isoformat()}")
    lines.append("")
    lines.append("## Thread")
    lines.append("")
    lines.append(f"- Title: {meta.title}")
    lines.append(f"- Subreddit: r/{meta.subreddit}")
    lines.append(f"- Permalink: {meta.permalink}")
    lines.append(f"- Thread URL: {meta.url}")
    lines.append(f"- Thread ID: {meta.id}")
    lines.append("")

    lines.append("## Coverage + Integrity (Non-LLM)")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| source_type | {coverage.get('source_type')} |")
    lines.append(f"| input_url | {coverage.get('input_url')} |")
    lines.append(f"| fetched_comment_count | {coverage.get('fetched_comment_count')} |")
    lines.append(f"| expected_comment_count | {coverage.get('expected_comment_count')} |")
    lines.append(f"| deleted_or_removed_count | {coverage.get('deleted_or_removed_count')} |")
    lines.append(f"| deleted_or_removed_pct | {coverage.get('deleted_or_removed_pct')}% |")
    lines.append(f"| oldest_timestamp | {coverage.get('oldest_timestamp')} |")
    lines.append(f"| newest_timestamp | {coverage.get('newest_timestamp')} |")
    lines.append(f"| truncation_flag | {coverage.get('truncation_flag')} |")
    lines.append(f"| processed_thread_count | {coverage.get('processed_thread_count')} |")
    lines.append(f"| selected_thread_count | {coverage.get('selected_thread_count')} |")
    lines.append(f"| skipped_thread_count | {coverage.get('skipped_thread_count')} |")
    lines.append(f"| request_url | {coverage.get('request_url')} |")
    lines.append(f"| feed_request_url | {coverage.get('feed_request_url')} |")
    lines.append(f"| resolved_thread_url | {coverage.get('resolved_thread_url')} |")
    lines.append(f"| from_cache | {coverage.get('from_cache')} |")
    lines.append("")

    reasons = coverage.get("truncation_reasons", []) or []
    if reasons:
        lines.append("### Truncation Warnings")
        lines.append("")
        for reason in reasons:
            lines.append(f"- {reason}")
        lines.append("")

    skipped_threads = coverage.get("skipped_threads", []) or []
    if skipped_threads:
        lines.append("### Skipped Threads")
        lines.append("")
        for item in skipped_threads:
            lines.append(f"- {item}")
        lines.append("")

    lines.append("## Spot Checks (Non-LLM)")
    lines.append("")
    lines.append("| Type | Comment ID | Timestamp | Score | Snippet | Permalink |")
    lines.append("|---|---|---|---|---|---|")
    for item in spot_checks:
        lines.append(
            "| {type} | {comment_id} | {timestamp} | {score} | {snippet} | {permalink} |".format(
                type=escape_pipe(item.get("type")),
                comment_id=escape_pipe(item.get("comment_id")),
                timestamp=escape_pipe(item.get("timestamp")),
                score=item.get("score"),
                snippet=escape_pipe(item.get("snippet")),
                permalink=escape_pipe(item.get("permalink")),
            )
        )
    lines.append("")

    lines.append("## Themes + Evidence")
    lines.append("")
    lines.append(f"- LLM enabled: {themes.get('llm_enabled')}")
    lines.append(f"- Provider: {themes.get('provider')}")
    lines.append(f"- Model: {themes.get('model')}")
    if themes.get("error"):
        lines.append(f"- LLM error: {themes.get('error')}")
    lines.append("")

    lines.append("| Theme | Status | Support Count |")
    lines.append("|---|---|---|")
    for theme in themes.get("themes", []):
        lines.append(
            "| {theme} | {status} | {support_count} |".format(
                theme=escape_pipe(theme.get("theme")),
                status=theme.get("status"),
                support_count=theme.get("support_count"),
            )
        )
    lines.append("")

    for theme in themes.get("themes", []):
        lines.append(f"### Evidence: {theme.get('theme')}")
        lines.append("")
        lines.append(f"- Status: {theme.get('status')}")
        if theme.get("note"):
            lines.append(f"- Note: {theme.get('note')}")
        for support in theme.get("support", []):
            lines.append(
                f"- {support.get('comment_id')}: {support.get('permalink')}"
            )
        lines.append("")

    lines.append("### Narrative Summary (Step B)")
    lines.append("")
    lines.append(themes.get("narrative") or "No narrative generated.")
    lines.append("")

    raw_step_a_output = themes.get("raw_step_a_output")
    if raw_step_a_output:
        lines.append("### Raw Step A Output (Unstructured)")
        lines.append("")
        lines.append(raw_step_a_output)
        lines.append("")

    lines.append("## Sentiment Over Time")
    lines.append("")
    lines.append(f"- Method: {sentiment.get('method')} (heuristic if no LLM)")
    lines.append(f"- Granularity: {sentiment.get('granularity')}")
    lines.append(f"- Upvotes available: {sentiment.get('upvotes_available')}")
    lines.append("")
    lines.append(
        "| Bucket Start | Bucket Size | Avg Sentiment (Unweighted) | Avg Sentiment (Weighted) |"
    )
    lines.append("|---|---|---|---|")
    for bucket in sentiment.get("buckets", []):
        lines.append(
            "| {bucket_start} | {count} | {u} | {w} |".format(
                bucket_start=bucket.get("bucket_start"),
                count=bucket.get("count"),
                u=bucket.get("avg_sentiment_unweighted"),
                w=bucket.get("avg_sentiment_weighted"),
            )
        )
    lines.append("")

    lines.append("## Manual Check Lane (Top 10)")
    lines.append("")
    lines.append("| Rank | Comment ID | Score | Timestamp | Snippet | Permalink |")
    lines.append("|---|---|---|---|---|---|")
    for item in manual_check_lane:
        lines.append(
            "| {rank} | {comment_id} | {score} | {timestamp} | {snippet} | {permalink} |".format(
                rank=item.get("rank"),
                comment_id=escape_pipe(item.get("comment_id")),
                score=item.get("score"),
                timestamp=escape_pipe(item.get("timestamp")),
                snippet=escape_pipe(item.get("snippet")),
                permalink=escape_pipe(item.get("permalink")),
            )
        )
    lines.append("")

    return "\n".join(lines)


def build_report_html(markdown_text: str) -> str:
    body = md.markdown(markdown_text, extensions=["tables", "fenced_code"])
    safe_body = bleach.clean(
        body,
        tags=ALLOWED_REPORT_HTML_TAGS,
        attributes=ALLOWED_REPORT_HTML_ATTRIBUTES,
        protocols=["http", "https", "mailto"],
        strip=True,
    )
    css = """
    body { font-family: -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica, Arial, sans-serif; margin: 2rem; color: #111; }
    h1, h2, h3 { margin-top: 1.5rem; }
    table { border-collapse: collapse; width: 100%; margin: 1rem 0; }
    th, td { border: 1px solid #ddd; padding: 0.5rem; vertical-align: top; }
    th { background: #f4f4f4; text-align: left; }
    code { background: #f5f5f5; padding: 0.1rem 0.25rem; }
    """
    return (
        "<!doctype html>"
        "<html><head><meta charset='utf-8'><title>redditreport</title>"
        f"<style>{css}</style></head><body>{safe_body}</body></html>"
    )


def escape_pipe(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\n", " ")
