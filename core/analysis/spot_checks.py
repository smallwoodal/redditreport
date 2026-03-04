from __future__ import annotations

import random
from datetime import datetime, timezone

from core.models import Comment


SNIPPET_LEN = 240


def build_spot_checks(comments: list[Comment], seed: int) -> list[dict]:
    pool = [c for c in comments if c.body and not (c.is_deleted or c.is_removed)]
    if not pool:
        return []

    rng = random.Random(seed)
    random_count = min(2, len(pool))
    random_sample = rng.sample(pool, random_count)

    ranked_pool = sorted(pool, key=lambda c: (c.score if c.score is not None else -10**9), reverse=True)
    newest_pool = sorted(pool, key=lambda c: c.created_utc, reverse=True)

    picks: list[tuple[str, Comment]] = []
    seen: set[str] = set()

    for c in random_sample:
        picks.append(("Random", c))
        seen.add(c.id)

    for label, source in (("Top-voted", ranked_pool), ("Newest", newest_pool)):
        chosen = next((c for c in source if c.id not in seen), source[0] if source else None)
        if chosen is None:
            continue
        picks.append((label, chosen))
        seen.add(chosen.id)

    return [
        {
            "type": label,
            "comment_id": c.id,
            "permalink": c.permalink,
            "timestamp": datetime.fromtimestamp(c.created_utc, tz=timezone.utc).isoformat(),
            "score": c.score,
            "snippet": to_snippet(c.body),
        }
        for label, c in picks
    ]


def build_manual_check_lane(comments: list[Comment], limit: int = 10) -> list[dict]:
    pool = [c for c in comments if c.body and not (c.is_deleted or c.is_removed)]
    top = sorted(
        pool,
        key=lambda c: (
            c.score if c.score is not None else -10**9,
            c.created_utc,
        ),
        reverse=True,
    )[:limit]
    return [
        {
            "rank": i + 1,
            "comment_id": c.id,
            "score": c.score,
            "timestamp": datetime.fromtimestamp(c.created_utc, tz=timezone.utc).isoformat(),
            "permalink": c.permalink,
            "snippet": to_snippet(c.body),
        }
        for i, c in enumerate(top)
    ]


def to_snippet(body: str) -> str:
    body = " ".join(body.split())
    if len(body) <= SNIPPET_LEN:
        return body
    return body[: SNIPPET_LEN - 3] + "..."
