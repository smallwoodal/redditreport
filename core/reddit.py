from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import ParseResult, parse_qsl, urlencode, urlparse, urlunparse

import requests

from core.cache import SQLiteCache
from core.models import Comment, ThreadMeta


class RedditFetchError(RuntimeError):
    pass


_ALLOWED_SCHEMES = {"http", "https"}
_ALLOWED_REDDIT_HOSTS = {"reddit.com", "www.reddit.com", "old.reddit.com", "m.reddit.com", "np.reddit.com"}


@dataclass(slots=True)
class ParseInfo:
    encountered_more_nodes: int
    more_children_count: int


@dataclass(slots=True)
class FetchInfo:
    input_url: str
    request_url: str
    from_cache: bool
    source_type: str
    feed_request_url: str | None
    resolved_thread_url: str | None
    selected_post_id: str | None
    selected_post_title: str | None
    processed_thread_count: int
    selected_thread_count: int
    selected_thread_urls: list[str]
    selected_thread_titles: list[str]
    thread_request_urls: list[str]
    skipped_threads: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ListingSelection:
    selected_post_id: str
    selected_post_title: str
    selected_thread_url: str


def normalize_input_url(input_url: str) -> str:
    raw = input_url.strip()
    if not raw:
        raise RedditFetchError("Please provide a Reddit thread or subreddit URL.")

    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise RedditFetchError("Only http(s) Reddit URLs are supported.")

    if parsed.username or parsed.password:
        raise RedditFetchError("Reddit URL must not include user credentials.")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not is_allowed_reddit_hostname(hostname):
        raise RedditFetchError(
            "Only Reddit domains are allowed. Use a URL like https://www.reddit.com/r/<subreddit>/..."
        )

    try:
        port = parsed.port
    except ValueError as exc:
        raise RedditFetchError("Reddit URL contains an invalid port.") from exc
    netloc = hostname
    if port is not None:
        netloc = f"{hostname}:{port}"

    normalized = ParseResult(
        scheme="https",
        netloc=netloc,
        path=parsed.path or "/",
        params="",
        query=parsed.query,
        fragment="",
    )
    return urlunparse(normalized)


def normalize_thread_json_url(thread_url: str) -> str:
    parsed = urlparse(thread_url.strip())
    if not parsed.scheme:
        parsed = urlparse(f"https://{thread_url.strip()}")

    path = parsed.path.rstrip("/")
    if not path.endswith(".json"):
        path = f"{path}.json"

    query_items = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)]
    query_keys = {k for k, _ in query_items}
    if "raw_json" not in query_keys:
        query_items.append(("raw_json", "1"))
    if "limit" not in query_keys:
        query_items.append(("limit", "500"))

    normalized = ParseResult(
        scheme=parsed.scheme or "https",
        netloc=parsed.netloc,
        path=path,
        params="",
        query=urlencode(query_items),
        fragment="",
    )
    return urlunparse(normalized)


def is_allowed_reddit_hostname(hostname: str) -> bool:
    if hostname in _ALLOWED_REDDIT_HOSTS:
        return True
    return hostname.endswith(".reddit.com")


class RedditClient:
    def __init__(
        self,
        cache: SQLiteCache,
        user_agent: str = "redditreport/0.1",
        timeout_seconds: int = 20,
        min_request_interval_seconds: float = 1.2,
    ):
        self.cache = cache
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self.min_request_interval_seconds = min_request_interval_seconds
        self._last_request_ts: float = 0.0

    def fetch_thread(
        self, thread_url: str, cache_ttl_seconds: int = 3600
    ) -> tuple[ThreadMeta, list[Comment], ParseInfo, FetchInfo]:
        raw_input_url = normalize_input_url(thread_url)
        request_url = normalize_thread_json_url(raw_input_url)
        payload, initial_from_cache = self._fetch_json(
            request_url,
            cache_ttl_seconds=cache_ttl_seconds,
        )

        if is_subreddit_listing_payload(payload):
            return self._fetch_from_subreddit_listing(
                input_url=raw_input_url,
                feed_request_url=request_url,
                listing_payload=payload,
                initial_from_cache=initial_from_cache,
                cache_ttl_seconds=cache_ttl_seconds,
            )

        meta, comments, parse_info = parse_reddit_thread(payload)
        return (
            meta,
            comments,
            parse_info,
            FetchInfo(
                input_url=raw_input_url,
                request_url=request_url,
                from_cache=initial_from_cache,
                source_type="thread",
                feed_request_url=None,
                resolved_thread_url=meta.permalink or None,
                selected_post_id=meta.id or None,
                selected_post_title=meta.title or None,
                processed_thread_count=1,
                selected_thread_count=1,
                selected_thread_urls=[meta.permalink] if meta.permalink else [],
                selected_thread_titles=[meta.title] if meta.title else [],
                thread_request_urls=[request_url],
                skipped_threads=[],
            ),
        )

    def _fetch_from_subreddit_listing(
        self,
        input_url: str,
        feed_request_url: str,
        listing_payload: dict[str, Any],
        initial_from_cache: bool,
        cache_ttl_seconds: int,
    ) -> tuple[ThreadMeta, list[Comment], ParseInfo, FetchInfo]:
        selections = select_threads_from_listing(listing_payload)
        if not selections:
            raise RedditFetchError(
                "The subreddit/feed URL was valid, but no thread posts were found to analyze."
            )

        all_comments: list[Comment] = []
        aggregate_parse = ParseInfo(encountered_more_nodes=0, more_children_count=0)
        processed_metas: list[ThreadMeta] = []
        skipped_threads: list[str] = []
        thread_request_urls: list[str] = []

        all_from_cache = initial_from_cache

        for selection in selections:
            thread_request_url = normalize_thread_json_url(selection.selected_thread_url)
            thread_request_urls.append(thread_request_url)

            try:
                thread_payload, thread_from_cache = self._fetch_json(
                    thread_request_url,
                    cache_ttl_seconds=cache_ttl_seconds,
                )
                all_from_cache = all_from_cache and thread_from_cache
                meta, comments, parse_info = parse_reddit_thread(thread_payload)
            except RedditFetchError as exc:
                all_from_cache = False
                thread_label = selection.selected_thread_url
                if selection.selected_post_id:
                    thread_label = f"{selection.selected_post_id} ({selection.selected_thread_url})"
                skipped_threads.append(f"{thread_label}: {exc}")
                continue

            processed_metas.append(meta)
            all_comments.extend(comments)
            aggregate_parse.encountered_more_nodes += parse_info.encountered_more_nodes
            aggregate_parse.more_children_count += parse_info.more_children_count

        if not processed_metas:
            first_error = skipped_threads[0] if skipped_threads else "No parseable threads in feed."
            raise RedditFetchError(
                "No threads in this subreddit feed could be processed. "
                f"First error: {first_error}"
            )

        aggregate_meta = build_feed_meta(
            input_url=input_url,
            processed_metas=processed_metas,
            selected_thread_count=len(selections),
        )

        return (
            aggregate_meta,
            all_comments,
            aggregate_parse,
            FetchInfo(
                input_url=input_url,
                request_url=feed_request_url,
                from_cache=all_from_cache,
                source_type="subreddit_feed",
                feed_request_url=feed_request_url,
                resolved_thread_url=None,
                selected_post_id=None,
                selected_post_title=None,
                processed_thread_count=len(processed_metas),
                selected_thread_count=len(selections),
                selected_thread_urls=[s.selected_thread_url for s in selections],
                selected_thread_titles=[s.selected_post_title for s in selections],
                thread_request_urls=thread_request_urls,
                skipped_threads=skipped_threads,
            ),
        )

    def _respect_rate_limit(self) -> None:
        now = time.time()
        elapsed = now - self._last_request_ts
        if elapsed < self.min_request_interval_seconds:
            time.sleep(self.min_request_interval_seconds - elapsed)
        self._last_request_ts = time.time()

    def _fetch_json(self, request_url: str, cache_ttl_seconds: int) -> tuple[Any, bool]:
        cached = self.cache.get(request_url, ttl_seconds=cache_ttl_seconds)
        if cached is not None:
            return cached, True

        self._respect_rate_limit()
        headers = {"User-Agent": self.user_agent}
        try:
            response = requests.get(
                request_url,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        except requests.RequestException as exc:
            raise RedditFetchError(f"Failed to fetch Reddit JSON: {exc}") from exc

        if response.status_code != 200:
            raise RedditFetchError(
                f"Reddit returned HTTP {response.status_code} for {request_url}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise RedditFetchError("Reddit response was not valid JSON") from exc

        self.cache.set(request_url, response.status_code, payload)
        return payload, False


def parse_reddit_thread(payload: Any) -> tuple[ThreadMeta, list[Comment], ParseInfo]:
    if isinstance(payload, dict) and payload.get("kind") == "Listing":
        raise RedditFetchError(
            "This payload is a subreddit/feed listing, not a thread JSON payload. "
            "Use RedditClient.fetch_thread(...) to analyze feed URLs."
        )

    if not isinstance(payload, list) or len(payload) < 2:
        raise RedditFetchError(
            "Unexpected Reddit JSON shape: expected a thread JSON response with 2 listings. "
            "Confirm the URL is a specific thread permalink."
        )

    post_listing = payload[0]
    comment_listing = payload[1]

    post_children = (
        post_listing.get("data", {}).get("children", [])
        if isinstance(post_listing, dict)
        else []
    )
    if not post_children:
        raise RedditFetchError("Thread metadata not found in Reddit response")

    post_data = post_children[0].get("data", {})
    post_permalink = post_data.get("permalink") or ""
    if post_permalink.startswith("/"):
        post_permalink = f"https://www.reddit.com{post_permalink}"

    meta = ThreadMeta(
        id=str(post_data.get("id") or ""),
        title=str(post_data.get("title") or ""),
        subreddit=str(post_data.get("subreddit") or ""),
        permalink=post_permalink,
        url=str(post_data.get("url") or post_permalink),
        num_comments=coerce_int(post_data.get("num_comments")),
        created_utc=float(post_data.get("created_utc") or 0.0),
    )

    comments: list[Comment] = []
    parse_info = ParseInfo(encountered_more_nodes=0, more_children_count=0)

    children = (
        comment_listing.get("data", {}).get("children", [])
        if isinstance(comment_listing, dict)
        else []
    )
    for node in children:
        walk_comment_tree(node=node, comments=comments, parse_info=parse_info, depth=0)

    return meta, comments, parse_info


def walk_comment_tree(
    node: dict[str, Any],
    comments: list[Comment],
    parse_info: ParseInfo,
    depth: int,
) -> None:
    kind = node.get("kind")
    data = node.get("data", {})

    if kind == "more":
        parse_info.encountered_more_nodes += 1
        children = data.get("children")
        if isinstance(children, list):
            parse_info.more_children_count += len(children)
        return

    if kind != "t1":
        return

    comment_id = str(data.get("id") or "")
    parent_id = data.get("parent_id")
    body = str(data.get("body") or "")
    author = str(data.get("author") or "[unknown]")
    score = coerce_int(data.get("score"))

    is_deleted = author == "[deleted]" or body.strip() == "[deleted]"
    is_removed = body.strip() == "[removed]" or data.get("removed_by_category") is not None

    permalink = str(data.get("permalink") or "")
    if permalink.startswith("/"):
        permalink = f"https://www.reddit.com{permalink}"

    comments.append(
        Comment(
            id=comment_id,
            author=author,
            created_utc=float(data.get("created_utc") or 0.0),
            score=score,
            body=body,
            depth=depth,
            parent_id=str(parent_id) if parent_id else None,
            permalink=permalink,
            is_deleted=is_deleted,
            is_removed=is_removed,
        )
    )

    replies = data.get("replies")
    if not isinstance(replies, dict):
        return

    reply_children = replies.get("data", {}).get("children", [])
    if not isinstance(reply_children, list):
        return

    for child in reply_children:
        walk_comment_tree(node=child, comments=comments, parse_info=parse_info, depth=depth + 1)


def coerce_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def is_subreddit_listing_payload(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("kind") == "Listing"


def select_threads_from_listing(payload: dict[str, Any]) -> list[ListingSelection]:
    children = payload.get("data", {}).get("children", [])
    if not isinstance(children, list):
        return []

    selections: list[ListingSelection] = []
    seen_urls: set[str] = set()

    for child in children:
        if not isinstance(child, dict):
            continue
        if child.get("kind") != "t3":
            continue

        data = child.get("data", {})
        if not isinstance(data, dict):
            continue

        post_id = str(data.get("id") or "").strip()
        title = str(data.get("title") or "").strip()
        permalink = str(data.get("permalink") or "").strip()
        if not permalink:
            continue

        thread_url = permalink
        if thread_url.startswith("/"):
            thread_url = f"https://www.reddit.com{thread_url}"

        if thread_url in seen_urls:
            continue
        seen_urls.add(thread_url)

        selections.append(
            ListingSelection(
                selected_post_id=post_id,
                selected_post_title=title,
                selected_thread_url=thread_url,
            )
        )

    return selections


def select_thread_from_listing(payload: dict[str, Any]) -> ListingSelection | None:
    selections = select_threads_from_listing(payload)
    return selections[0] if selections else None


def build_feed_meta(
    input_url: str,
    processed_metas: list[ThreadMeta],
    selected_thread_count: int,
) -> ThreadMeta:
    subreddit = infer_subreddit_name(input_url, processed_metas)

    expected_values = [m.num_comments for m in processed_metas if m.num_comments is not None]
    expected_comment_count = sum(expected_values) if expected_values else None

    created_values = [m.created_utc for m in processed_metas if m.created_utc]
    oldest_thread_created = min(created_values) if created_values else 0.0

    processed_count = len(processed_metas)
    title = (
        f"Subreddit feed aggregate: r/{subreddit} "
        f"({processed_count}/{selected_thread_count} threads processed)"
    )

    return ThreadMeta(
        id=f"feed:{subreddit}",
        title=title,
        subreddit=subreddit,
        permalink=input_url,
        url=input_url,
        num_comments=expected_comment_count,
        created_utc=oldest_thread_created,
    )


def infer_subreddit_name(input_url: str, processed_metas: list[ThreadMeta]) -> str:
    for meta in processed_metas:
        if meta.subreddit:
            return meta.subreddit

    parsed = urlparse(input_url)
    path_parts = [part for part in parsed.path.split("/") if part]
    if len(path_parts) >= 2 and path_parts[0].lower() == "r":
        return path_parts[1]

    return "unknown"
