from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(slots=True)
class Comment:
    id: str
    author: str
    created_utc: float
    score: int | None
    body: str
    depth: int
    parent_id: str | None
    permalink: str
    is_deleted: bool
    is_removed: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ThreadMeta:
    id: str
    title: str
    subreddit: str
    permalink: str
    url: str
    num_comments: int | None
    created_utc: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
