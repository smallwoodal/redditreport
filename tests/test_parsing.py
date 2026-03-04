import pytest

from core.reddit import (
    RedditFetchError,
    normalize_input_url,
    parse_reddit_thread,
    select_threads_from_listing,
)


def test_parse_reddit_thread_flattens_tree_and_tracks_more_nodes() -> None:
    payload = [
        {
            "data": {
                "children": [
                    {
                        "kind": "t3",
                        "data": {
                            "id": "abc123",
                            "title": "Sample Thread",
                            "subreddit": "python",
                            "permalink": "/r/python/comments/abc123/sample_thread/",
                            "url": "https://www.reddit.com/r/python/comments/abc123/sample_thread/",
                            "num_comments": 3,
                            "created_utc": 1700000000,
                        },
                    }
                ]
            }
        },
        {
            "data": {
                "children": [
                    {
                        "kind": "t1",
                        "data": {
                            "id": "c1",
                            "author": "user1",
                            "body": "Great post",
                            "score": 10,
                            "created_utc": 1700000100,
                            "parent_id": "t3_abc123",
                            "permalink": "/r/python/comments/abc123/sample_thread/c1/",
                            "replies": {
                                "data": {
                                    "children": [
                                        {
                                            "kind": "t1",
                                            "data": {
                                                "id": "c2",
                                                "author": "[deleted]",
                                                "body": "[deleted]",
                                                "score": 1,
                                                "created_utc": 1700000200,
                                                "parent_id": "t1_c1",
                                                "permalink": "/r/python/comments/abc123/sample_thread/c2/",
                                                "replies": "",
                                            },
                                        }
                                    ]
                                }
                            },
                        },
                    },
                    {"kind": "more", "data": {"children": ["c3", "c4"]}},
                ]
            }
        },
    ]

    meta, comments, parse_info = parse_reddit_thread(payload)

    assert meta.id == "abc123"
    assert len(comments) == 2
    assert comments[0].id == "c1"
    assert comments[0].depth == 0
    assert comments[1].id == "c2"
    assert comments[1].depth == 1
    assert comments[1].is_deleted is True
    assert parse_info.encountered_more_nodes == 1
    assert parse_info.more_children_count == 2


def test_parse_reddit_thread_rejects_subreddit_listing_payload() -> None:
    subreddit_payload = {
        "kind": "Listing",
        "data": {"children": []},
    }

    with pytest.raises(RedditFetchError) as exc:
        parse_reddit_thread(subreddit_payload)

    assert "subreddit/feed listing" in str(exc.value)


def test_select_threads_from_listing_returns_all_thread_posts() -> None:
    listing_payload = {
        "kind": "Listing",
        "data": {
            "children": [
                {"kind": "t5", "data": {"id": "subredditmeta"}},
                {
                    "kind": "t3",
                    "data": {
                        "id": "p1",
                        "title": "Post 1",
                        "permalink": "/r/python/comments/p1/post_1/",
                    },
                },
                {
                    "kind": "t3",
                    "data": {
                        "id": "p2",
                        "title": "Post 2",
                        "permalink": "https://www.reddit.com/r/python/comments/p2/post_2/",
                    },
                },
            ]
        },
    }

    selections = select_threads_from_listing(listing_payload)

    assert len(selections) == 2
    assert selections[0].selected_post_id == "p1"
    assert selections[0].selected_thread_url == "https://www.reddit.com/r/python/comments/p1/post_1/"
    assert selections[1].selected_post_id == "p2"
    assert selections[1].selected_thread_url == "https://www.reddit.com/r/python/comments/p2/post_2/"


def test_normalize_input_url_accepts_and_normalizes_reddit_urls() -> None:
    assert (
        normalize_input_url("reddit.com/r/python/")
        == "https://reddit.com/r/python/"
    )
    assert (
        normalize_input_url("http://www.reddit.com/r/python/comments/abc123/test/")
        == "https://www.reddit.com/r/python/comments/abc123/test/"
    )


def test_normalize_input_url_rejects_non_reddit_domain() -> None:
    with pytest.raises(RedditFetchError):
        normalize_input_url("https://example.com/r/python/comments/abc123/test/")


def test_normalize_input_url_rejects_non_http_scheme() -> None:
    with pytest.raises(RedditFetchError):
        normalize_input_url("javascript:alert(1)")
