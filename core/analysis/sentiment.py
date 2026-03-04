from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from core.models import Comment

TOKEN_RE = re.compile(r"[a-zA-Z']+")

POSITIVE_WORDS = {
    "good",
    "great",
    "excellent",
    "love",
    "like",
    "helpful",
    "best",
    "awesome",
    "amazing",
    "happy",
    "positive",
    "agree",
    "thanks",
    "thank",
    "improve",
    "improved",
    "clear",
    "useful",
    "works",
    "working",
}

NEGATIVE_WORDS = {
    "bad",
    "terrible",
    "awful",
    "hate",
    "dislike",
    "worst",
    "broken",
    "bug",
    "bugs",
    "angry",
    "negative",
    "disagree",
    "confusing",
    "slow",
    "issue",
    "issues",
    "problem",
    "problems",
    "fail",
    "failed",
    "failing",
}


def heuristic_sentiment_score(text: str) -> float:
    tokens = [t.lower() for t in TOKEN_RE.findall(text)]
    if not tokens:
        return 0.0

    pos = sum(1 for token in tokens if token in POSITIVE_WORDS)
    neg = sum(1 for token in tokens if token in NEGATIVE_WORDS)
    if pos == 0 and neg == 0:
        return 0.0
    return max(-1.0, min(1.0, (pos - neg) / (pos + neg)))


def auto_bucket_granularity(comments: list[Comment]) -> str:
    times = [c.created_utc for c in comments if c.created_utc]
    if len(times) < 2:
        return "day"

    oldest = min(times)
    newest = max(times)
    span_days = max((newest - oldest) / 86400.0, 0.0)

    if span_days <= 2:
        return "hour"
    if span_days <= 120:
        return "day"
    return "week"


def compute_sentiment_over_time(comments: list[Comment]) -> dict:
    granularity = auto_bucket_granularity(comments)
    bucket_values: dict[datetime, list[tuple[float, float]]] = defaultdict(list)

    for c in comments:
        if c.is_deleted or c.is_removed or not c.body.strip():
            continue
        score = heuristic_sentiment_score(c.body)
        weight = float(max(1, c.score if c.score is not None else 1))
        bucket_dt = floor_to_bucket(
            datetime.fromtimestamp(c.created_utc, tz=timezone.utc),
            granularity,
        )
        bucket_values[bucket_dt].append((score, weight))

    buckets = []
    for bucket_dt in sorted(bucket_values.keys()):
        values = bucket_values[bucket_dt]
        unweighted = sum(v for v, _ in values) / len(values)
        weighted_num = sum(v * w for v, w in values)
        weighted_den = sum(w for _, w in values)
        weighted = weighted_num / weighted_den if weighted_den > 0 else 0.0

        buckets.append(
            {
                "bucket_start": bucket_dt.isoformat(),
                "count": len(values),
                "avg_sentiment_unweighted": round(unweighted, 4),
                "avg_sentiment_weighted": round(weighted, 4),
            }
        )

    upvotes_available = any(c.score is not None for c in comments)

    return {
        "method": "heuristic_lexicon",
        "granularity": granularity,
        "upvotes_available": upvotes_available,
        "bucket_count": len(buckets),
        "buckets": buckets,
    }


def floor_to_bucket(dt: datetime, granularity: str) -> datetime:
    if granularity == "hour":
        return dt.replace(minute=0, second=0, microsecond=0)
    if granularity == "day":
        return dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if granularity == "week":
        start_of_day = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return start_of_day - timedelta(days=start_of_day.weekday())
    raise ValueError(f"Unsupported granularity: {granularity}")
