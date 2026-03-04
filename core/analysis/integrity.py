from __future__ import annotations

from datetime import datetime, timezone

from core.models import Comment, ThreadMeta
from core.reddit import FetchInfo, ParseInfo


def compute_coverage_metrics(
    meta: ThreadMeta,
    comments: list[Comment],
    parse_info: ParseInfo,
    fetch_info: FetchInfo,
) -> dict:
    fetched_count = len(comments)
    expected_count = meta.num_comments

    deleted_or_removed_count = sum(1 for c in comments if c.is_deleted or c.is_removed)
    deleted_or_removed_pct = (
        (deleted_or_removed_count / fetched_count) * 100 if fetched_count else 0.0
    )

    created_values = [c.created_utc for c in comments if c.created_utc]
    oldest_ts = min(created_values) if created_values else None
    newest_ts = max(created_values) if created_values else None

    truncation_reasons: list[str] = []
    if parse_info.encountered_more_nodes > 0:
        truncation_reasons.append(
            (
                "Reddit returned 'more' placeholder nodes "
                f"({parse_info.encountered_more_nodes} nodes, "
                f"{parse_info.more_children_count} deferred children), which indicates "
                "not all comments were present in this unauthenticated response."
            )
        )
    if expected_count is not None and fetched_count < expected_count:
        truncation_reasons.append(
            f"Fetched {fetched_count} comments, but thread metadata reports {expected_count}."
        )
    if fetch_info.skipped_threads:
        truncation_reasons.append(
            (
                f"Skipped {len(fetch_info.skipped_threads)} feed threads due to fetch/parse errors. "
                "See skipped_threads for details."
            )
        )

    truncation_flag = len(truncation_reasons) > 0

    return {
        "fetched_comment_count": fetched_count,
        "expected_comment_count": expected_count,
        "deleted_or_removed_count": deleted_or_removed_count,
        "deleted_or_removed_pct": round(deleted_or_removed_pct, 2),
        "oldest_timestamp": format_ts(oldest_ts),
        "newest_timestamp": format_ts(newest_ts),
        "truncation_flag": truncation_flag,
        "truncation_reasons": truncation_reasons,
        "source_type": fetch_info.source_type,
        "input_url": fetch_info.input_url,
        "request_url": fetch_info.request_url,
        "from_cache": fetch_info.from_cache,
        "feed_request_url": fetch_info.feed_request_url,
        "resolved_thread_url": fetch_info.resolved_thread_url,
        "processed_thread_count": fetch_info.processed_thread_count,
        "selected_thread_count": fetch_info.selected_thread_count,
        "thread_request_count": len(fetch_info.thread_request_urls),
        "skipped_thread_count": len(fetch_info.skipped_threads),
        "skipped_threads": fetch_info.skipped_threads,
        "selected_thread_urls": fetch_info.selected_thread_urls,
    }


def format_ts(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
