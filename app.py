from __future__ import annotations

import json
from datetime import datetime
from html import escape
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from core.analysis.integrity import compute_coverage_metrics
from core.analysis.sentiment import compute_sentiment_over_time
from core.analysis.spot_checks import build_manual_check_lane, build_spot_checks
from core.analysis.themes import ThemeWorkflowResult, run_evidence_first_theme_workflow
from core.cache import SQLiteCache
from core.export import create_output_dir, write_analysis_json, write_comments_jsonl, write_report_files
from core.llm.client import LLMError, get_client_from_env
from core.reddit import RedditClient, RedditFetchError
from core.report import build_report_html, build_report_markdown


load_dotenv(dotenv_path=Path.home() / ".env", override=False)
load_dotenv(override=False)

st.set_page_config(
    page_title="redditreport",
    page_icon="R",
    layout="wide",
    initial_sidebar_state="expanded",
)


def inject_app_styles() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap');

        :root {
            --rr-bg: #0e1219;
            --rr-bg-soft: #141b25;
            --rr-surface: #1a2331;
            --rr-surface-2: #202b3c;
            --rr-border: #324256;
            --rr-text: #f4f7fb;
            --rr-text-soft: #9db0c7;
            --rr-accent: #4cc9a6;
            --rr-accent-soft: #274f46;
            --rr-link: #6ed8ff;
        }

        .stApp {
            background:
                radial-gradient(1300px 700px at -5% -10%, #173147 0%, rgba(23, 49, 71, 0) 72%),
                radial-gradient(900px 520px at 100% -20%, #2a2543 0%, rgba(42, 37, 67, 0) 70%),
                var(--rr-bg);
            color: var(--rr-text);
        }

        .main .block-container {
            padding-top: 2rem;
            padding-bottom: 3rem;
            max-width: 1180px;
        }

        header[data-testid="stHeader"] {
            background: transparent;
        }

        [data-testid="collapsedControl"] {
            display: none !important;
        }

        [data-testid="stSidebarCollapsedControl"] {
            display: none !important;
        }

        button[title="Open sidebar"],
        button[aria-label="Open sidebar"] {
            display: none !important;
        }

        h1, h2, h3 {
            font-family: 'Space Grotesk', sans-serif !important;
            letter-spacing: -0.02em;
            color: var(--rr-text);
        }

        body, p, li, .stMarkdown, .stDataFrame, label {
            font-family: 'IBM Plex Sans', sans-serif !important;
            color: var(--rr-text);
        }

        .rr-hero {
            border: 1px solid var(--rr-border);
            background: linear-gradient(135deg, rgba(25, 34, 47, 0.96), rgba(21, 29, 41, 0.95));
            border-radius: 18px;
            padding: 1rem 1.2rem;
            margin-bottom: 1rem;
            box-shadow: 0 12px 28px rgba(0, 0, 0, 0.34);
        }

        .rr-hero-title {
            font-family: 'Space Grotesk', sans-serif;
            font-size: 1.35rem;
            font-weight: 700;
            margin-bottom: 0.2rem;
            color: #f9fcff;
        }

        .rr-hero-subtitle {
            font-size: 0.92rem;
            color: var(--rr-text-soft);
            margin: 0;
        }

        .rr-overview-title {
            font-family: 'Space Grotesk', sans-serif;
            font-size: clamp(3.1rem, 8vw, 5.8rem);
            line-height: 0.96;
            margin: 0.05rem 0 0.35rem;
            font-weight: 700;
            letter-spacing: -0.045em;
            background: linear-gradient(90deg, #f2f9ff 0%, #8de6d0 45%, #7cc8ff 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
            text-shadow: 0 10px 26px rgba(10, 24, 42, 0.42);
        }

        .rr-landing-brand {
            font-size: clamp(2.6rem, 7vw, 4.9rem);
            margin: 0 0 0.45rem;
        }

        .rr-overview-sub {
            color: var(--rr-text-soft);
            font-size: 0.94rem;
            margin-bottom: 0.9rem;
        }

        .rr-card {
            border: 1px solid var(--rr-border);
            background: linear-gradient(160deg, var(--rr-surface), var(--rr-surface-2));
            border-radius: 14px;
            padding: 0.9rem 1rem;
            box-shadow: 0 8px 20px rgba(0, 0, 0, 0.28);
            min-height: 102px;
        }

        .rr-card-label {
            font-size: 0.8rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: var(--rr-text-soft);
            margin-bottom: 0.22rem;
        }

        .rr-card-value {
            font-family: 'Space Grotesk', sans-serif;
            font-size: 1.6rem;
            font-weight: 700;
            color: #f9fcff;
            line-height: 1.2;
        }

        .rr-card-sub {
            margin-top: 0.15rem;
            font-size: 0.84rem;
            color: var(--rr-text-soft);
        }

        .rr-spot {
            border: 1px solid var(--rr-border);
            background: rgba(21, 30, 42, 0.92);
            border-radius: 12px;
            padding: 0.8rem;
            margin-bottom: 0.65rem;
        }

        .rr-spot-head {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.4rem;
            margin-bottom: 0.35rem;
        }

        .rr-chip {
            display: inline-block;
            border: 1px solid #2f7060;
            border-radius: 999px;
            padding: 0.15rem 0.55rem;
            font-size: 0.76rem;
            color: #abf2de;
            background: var(--rr-accent-soft);
        }

        .rr-muted {
            color: var(--rr-text-soft);
            font-size: 0.88rem;
        }

        .rr-divider {
            border-top: 1px dashed #3a4b60;
            margin: 0.8rem 0 0.9rem;
        }

        .rr-feed-banner {
            border: 1px solid #365673;
            background: rgba(26, 48, 70, 0.55);
            border-radius: 12px;
            padding: 0.68rem 0.9rem;
            margin: 0.35rem 0 1.1rem;
            color: #d6ecff;
        }

        .rr-theme-card {
            border: 1px solid var(--rr-border);
            background: rgba(21, 30, 42, 0.9);
            border-radius: 12px;
            padding: 0.75rem 0.9rem;
            margin-bottom: 0.6rem;
        }

        .rr-theme-name {
            font-family: 'Space Grotesk', sans-serif;
            font-size: 1rem;
            color: #f7fbff;
            margin-bottom: 0.25rem;
        }

        .rr-narrative {
            border: 1px solid #3a5b75;
            background: linear-gradient(155deg, rgba(31, 54, 75, 0.66), rgba(23, 36, 54, 0.7));
            border-radius: 12px;
            padding: 0.85rem 1rem;
            margin-bottom: 0.9rem;
        }

        .stTabs [data-baseweb="tab-list"] {
            gap: 0.35rem;
        }

        .stTabs [data-baseweb="tab"] {
            background: rgba(24, 33, 46, 0.7);
            border: 1px solid var(--rr-border);
            border-radius: 10px;
            color: var(--rr-text-soft);
            padding: 0.3rem 0.8rem;
        }

        .stTabs [aria-selected="true"] {
            border-color: #3f8d78 !important;
            color: #dff8f1 !important;
            background: rgba(34, 66, 58, 0.75) !important;
        }

        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #121923 0%, #111821 100%);
            border-right: 1px solid #2c3b4e;
        }

        section[data-testid="stSidebar"] * {
            color: var(--rr-text) !important;
        }

        .stTextInput input, .stNumberInput input, textarea {
            background: #141d2a !important;
            border: 1px solid #33445a !important;
            color: var(--rr-text) !important;
        }

        .stButton > button {
            background: linear-gradient(135deg, #2e8f76, #28756e) !important;
            color: #f6fffc !important;
            border: 1px solid #4da28f !important;
            border-radius: 10px !important;
            box-shadow: 0 6px 16px rgba(10, 48, 43, 0.4);
        }

        .stButton > button:hover {
            background: linear-gradient(135deg, #38a085, #2e877f) !important;
        }

        .stDataFrame, div[data-testid="stDataFrame"] {
            border: 1px solid var(--rr-border);
            border-radius: 12px;
            overflow: hidden;
            background: #131b27;
        }

        div[data-testid="stDataFrame"] * {
            color: #eef5ff !important;
        }

        .stAlert {
            background: #182231 !important;
            border-color: #31465f !important;
            color: #e9f2ff !important;
        }

        a {
            color: var(--rr-link) !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_metric_card(label: str, value: str, sub: str = "") -> None:
    st.markdown(
        f"""
        <div class="rr-card">
          <div class="rr-card-label">{escape(label)}</div>
          <div class="rr-card-value">{escape(value)}</div>
          <div class="rr-card-sub">{escape(sub)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def safe_html_text_block(text: str) -> str:
    return escape(text).replace("\n", "<br>")


def render_spot_checks_cards(spot_checks: list[dict]) -> None:
    if not spot_checks:
        st.info("No visible comments available for spot checks.")
        return

    random_counter = 0

    for item in spot_checks:
        raw_type = str(item.get("type") or "")
        if raw_type == "Random":
            random_counter += 1
            type_label = f"Random Check {random_counter}"
        elif raw_type == "Top-voted":
            type_label = "Highest Upvoted Check"
        elif raw_type == "Newest":
            type_label = "Most Recent Check"
        else:
            type_label = raw_type or "Spot Check"

        score = item.get("score")
        timestamp = escape(str(item.get("timestamp") or ""))
        snippet = escape(str(item.get("snippet") or ""))
        permalink = str(item.get("permalink") or "")
        comment_id = escape(str(item.get("comment_id") or ""))
        score_label = "n/a" if score is None else str(score)

        st.markdown(
            f"""
            <div class="rr-spot">
              <div class="rr-spot-head">
                <span class="rr-chip">{escape(type_label)}</span>
                <span class="rr-muted">score: {escape(score_label)}</span>
              </div>
              <div><strong>{comment_id}</strong></div>
              <div class="rr-muted">{timestamp}</div>
              <div class="rr-divider"></div>
              <div>{snippet}</div>
              <div style="margin-top:0.45rem;"><a href="{escape(permalink)}" target="_blank">Open permalink</a></div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_feed_overview(coverage: dict) -> None:
    if coverage.get("source_type") != "subreddit_feed":
        return

    processed = coverage.get("processed_thread_count", 0)
    selected = coverage.get("selected_thread_count", 0)
    skipped = coverage.get("skipped_thread_count", 0)
    st.markdown(
        (
            "<div class='rr-feed-banner'>"
            f"<strong>Feed Coverage:</strong> processed <strong>{processed}</strong>/<strong>{selected}</strong> threads. "
            f"Skipped: <strong>{skipped}</strong>."
            "</div>"
        ),
        unsafe_allow_html=True,
    )

    selected_urls = coverage.get("selected_thread_urls") or []
    if selected_urls:
        show_urls = st.toggle("Show processed thread URLs", value=False)
        if show_urls:
            max_items = min(100, len(selected_urls))
            for url in selected_urls[:max_items]:
                st.markdown(f"- [{url}]({url})")
            if len(selected_urls) > max_items:
                st.caption(f"Showing first {max_items} of {len(selected_urls)} threads.")


inject_app_styles()

st.markdown(
    """
    <div class="rr-hero">
      <div class="rr-overview-title rr-landing-brand">RedditReport</div>
      <p class="rr-hero-subtitle">
        Analyze one thread or an entire subreddit feed with integrity-first metrics,
        evidence-linked themes, and exports your team can review.
      </p>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Run Settings")
    cache_ttl_seconds = int(
        st.number_input(
            "Cache TTL (seconds)",
            min_value=60,
            max_value=86400,
            value=3600,
            step=60,
        )
    )
    seed_override = st.text_input(
        "Random seed (optional)",
        value="",
        help="If blank, the app uses current timestamp for deterministic sampling within the run.",
    )

thread_url = st.text_input(
    "Reddit thread or subreddit URL",
    placeholder="https://www.reddit.com/r/python/comments/xxxxxx/thread_title/ or https://www.reddit.com/r/python/",
)

run_clicked = st.button("Generate Report", type="primary")

if run_clicked:
    if not thread_url.strip():
        st.error("Please enter a Reddit thread or subreddit URL.")
        st.stop()

    if seed_override.strip():
        try:
            run_seed = int(seed_override)
        except ValueError:
            st.error("Seed must be an integer.")
            st.stop()
    else:
        run_seed = int(datetime.now().timestamp())

    output_dir = create_output_dir("outputs")
    cache = SQLiteCache(".cache/redditreport/cache.db")
    reddit = RedditClient(cache=cache)

    with st.spinner("Fetching Reddit JSON and building report..."):
        try:
            meta, comments, parse_info, fetch_info = reddit.fetch_thread(
                thread_url,
                cache_ttl_seconds=cache_ttl_seconds,
            )
        except RedditFetchError as exc:
            st.error(str(exc))
            st.stop()

        coverage = compute_coverage_metrics(meta, comments, parse_info, fetch_info)
        spot_checks = build_spot_checks(comments, seed=run_seed)
        manual_lane = build_manual_check_lane(comments, limit=10)
        sentiment = compute_sentiment_over_time(comments)

        llm_error: str | None = None
        llm_client = None
        try:
            llm_client = get_client_from_env()
        except LLMError as exc:
            llm_error = str(exc)

        themes_result = run_evidence_first_theme_workflow(comments, llm_client)
        if llm_error is not None:
            themes_result = ThemeWorkflowResult(
                llm_enabled=False,
                provider=None,
                model=None,
                themes=[],
                raw_step_a_output=None,
                narrative=(
                    "LLM analysis disabled because provider configuration is invalid. "
                    "Fix env vars to enable AI sections."
                ),
                error=llm_error,
            )

        themes_dict = themes_result.to_dict()

        analysis = {
            "run_seed": run_seed,
            "thread_meta": meta.to_dict(),
            "fetch_info": fetch_info.to_dict(),
            "coverage": coverage,
            "spot_checks": spot_checks,
            "manual_check_lane": manual_lane,
            "sentiment": sentiment,
            "themes": themes_dict,
        }

        report_md = build_report_markdown(
            meta=meta,
            coverage=coverage,
            spot_checks=spot_checks,
            manual_check_lane=manual_lane,
            sentiment=sentiment,
            themes=themes_dict,
        )
        report_html = build_report_html(report_md)

        write_comments_jsonl(output_dir / "comments.jsonl", comments)
        write_analysis_json(output_dir / "analysis.json", analysis)
        write_report_files(
            path_md=output_dir / "report.md",
            path_html=output_dir / "report.html",
            markdown=report_md,
            html=report_html,
        )

    st.success(f"Report generated in {output_dir}")

    tab_overview, tab_integrity, tab_themes, tab_sentiment, tab_manual, tab_exports = st.tabs(
        [
            "Overview",
            "Integrity",
            "Themes",
            "Sentiment",
            "Manual Check",
            "Exports",
        ]
    )

    with tab_overview:
        st.markdown("<div class='rr-overview-title'>RedditReport</div>", unsafe_allow_html=True)
        st.markdown(
            (
                f"<div class='rr-overview-sub'><strong>Primary Source:</strong> r/{escape(meta.subreddit)}"
                f"  |  <a href='{escape(meta.permalink)}' target='_blank'>Open thread</a></div>"
            ),
            unsafe_allow_html=True,
        )

        render_feed_overview(coverage)

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_metric_card(
                "Fetched Comments",
                str(coverage.get("fetched_comment_count", 0)),
                "Visible in this run",
            )
        with k2:
            expected = coverage.get("expected_comment_count")
            render_metric_card(
                "Expected Comments",
                "n/a" if expected is None else str(expected),
                "Thread metadata",
            )
        with k3:
            render_metric_card(
                "Deleted/Removed",
                str(coverage.get("deleted_or_removed_count", 0)),
                f"{coverage.get('deleted_or_removed_pct', 0)}% of fetched",
            )
        with k4:
            render_metric_card(
                "Truncation Flag",
                "YES" if coverage.get("truncation_flag") else "NO",
                "Check integrity tab",
            )

        st.markdown("### Spot Checks Lane")
        st.caption("Two random checks, one highest-upvoted check, and one newest check.")
        render_spot_checks_cards(spot_checks)

    with tab_integrity:
        st.subheader("Integrity Review")
        st.caption("Plain-language quality checks for coverage, time range, and retrieval limits.")

        col_a, col_b = st.columns(2)
        with col_a:
            st.markdown("#### Coverage Snapshot")
            st.markdown(
                f"- Collected comments: **{coverage.get('fetched_comment_count', 0)}**"
            )
            expected = coverage.get("expected_comment_count")
            if expected is None:
                st.markdown("- Expected comments in source metadata: **Not available**")
            else:
                st.markdown(f"- Expected comments in source metadata: **{expected}**")
            st.markdown(
                (
                    "- Deleted or removed comments: "
                    f"**{coverage.get('deleted_or_removed_count', 0)} "
                    f"({coverage.get('deleted_or_removed_pct', 0)}%)**"
                )
            )
            st.markdown(
                (
                    "- Time window captured: "
                    f"**{coverage.get('oldest_timestamp', 'n/a')}** to "
                    f"**{coverage.get('newest_timestamp', 'n/a')}**"
                )
            )

        with col_b:
            st.markdown("#### Retrieval Context")
            source_type = coverage.get("source_type", "thread")
            if source_type == "subreddit_feed":
                st.markdown("- Input type: **Subreddit feed (multi-thread aggregate)**")
                st.markdown(
                    (
                        "- Feed thread coverage: "
                        f"**{coverage.get('processed_thread_count', 0)} / "
                        f"{coverage.get('selected_thread_count', 0)} processed**"
                    )
                )
                st.markdown(
                    f"- Feed thread skips: **{coverage.get('skipped_thread_count', 0)}**"
                )
            else:
                st.markdown("- Input type: **Single thread**")

            st.markdown(
                f"- Source retrieved from cache: **{bool(coverage.get('from_cache'))}**"
            )
            st.markdown(
                f"- Request endpoint: `{coverage.get('request_url')}`"
            )

        truncation_reasons = coverage.get("truncation_reasons", [])
        if truncation_reasons:
            st.warning("Truncation/retrieval warnings detected.")
            for reason in truncation_reasons:
                st.markdown(f"- {reason}")
        else:
            st.success("No truncation warnings detected in this run.")

        skipped_threads = coverage.get("skipped_threads") or []
        if skipped_threads:
            with st.expander("Skipped thread details", expanded=False):
                for item in skipped_threads:
                    st.markdown(f"- {item}")

    with tab_themes:
        st.subheader("Evidence-First Themes")
        st.caption("Narrative first, then structured evidence.")

        st.markdown("### Narrative Summary")
        narrative_text = str(themes_dict.get("narrative") or "No narrative generated.")
        st.markdown(
            f"<div class='rr-narrative'>{safe_html_text_block(narrative_text)}</div>",
            unsafe_allow_html=True,
        )

        llm_state = {
            "LLM Enabled": themes_dict.get("llm_enabled"),
            "Provider": themes_dict.get("provider"),
            "Model": themes_dict.get("model"),
            "Error": themes_dict.get("error"),
        }
        llm_rows = [{"field": k, "value": str(v)} for k, v in llm_state.items()]
        st.dataframe(
            pd.DataFrame(llm_rows),
            hide_index=True,
            width="stretch",
        )

        if themes_dict.get("themes"):
            with st.expander(
                f"Theme Evidence ({len(themes_dict['themes'])} themes)",
                expanded=False,
            ):
                for theme in themes_dict["themes"]:
                    note = theme.get("note")
                    st.markdown(
                        (
                            "<div class='rr-theme-card'>"
                            f"<div class='rr-theme-name'>{escape(theme.get('theme', 'Untitled Theme'))}</div>"
                            f"<div class='rr-muted'>Status: {escape(str(theme.get('status')))}  |  "
                            f"Evidence links: {escape(str(theme.get('support_count')))}</div>"
                            "</div>"
                        ),
                        unsafe_allow_html=True,
                    )
                    if note:
                        st.caption(note)
                    for support in theme.get("support", []):
                        cid = support.get("comment_id")
                        url = support.get("permalink")
                        st.markdown(f"- `{cid}`: [{url}]({url})")
        else:
            st.info("No themes generated.")

        raw_step_a_output = themes_dict.get("raw_step_a_output")
        if raw_step_a_output:
            with st.expander("Raw Step A Output (Unstructured)", expanded=False):
                st.markdown(raw_step_a_output)

    with tab_sentiment:
        st.subheader("Sentiment Over Time")
        st.caption("Heuristic lexicon sentiment. Upvote weighting available when scores exist.")

        buckets = sentiment.get("buckets", [])
        if buckets:
            df = pd.DataFrame(buckets)
            df["bucket_start"] = pd.to_datetime(df["bucket_start"])

            if sentiment.get("upvotes_available"):
                mode = st.radio(
                    "Sentiment mode",
                    ["unweighted", "upvote-weighted"],
                    horizontal=True,
                )
                value_column = (
                    "avg_sentiment_weighted"
                    if mode == "upvote-weighted"
                    else "avg_sentiment_unweighted"
                )
            else:
                st.info("Upvote scores unavailable; showing unweighted sentiment only.")
                value_column = "avg_sentiment_unweighted"

            chart = (
                alt.Chart(df)
                .mark_line(point=True, strokeWidth=3, interpolate="monotone")
                .encode(
                    x=alt.X("bucket_start:T", title="Bucket Start"),
                    y=alt.Y(f"{value_column}:Q", title="Average Sentiment"),
                    tooltip=[
                        alt.Tooltip("bucket_start:T", title="Bucket"),
                        alt.Tooltip("count:Q", title="Bucket Size"),
                        alt.Tooltip("avg_sentiment_unweighted:Q", title="Unweighted", format=".4f"),
                        alt.Tooltip("avg_sentiment_weighted:Q", title="Weighted", format=".4f"),
                    ],
                )
                .properties(height=320)
            )
            st.altair_chart(chart, width="stretch")

            with st.expander("Show raw sentiment bucket data", expanded=False):
                st.dataframe(df, hide_index=True, width="stretch")
        else:
            st.info("No sentiment buckets available.")

    with tab_manual:
        st.subheader("Manual Check Lane")
        st.caption("Top 10 comments by score for human review.")

        if manual_lane:
            lane_df = pd.DataFrame(manual_lane)
            st.dataframe(lane_df, hide_index=True, width="stretch")
        else:
            st.info("No visible comments available for manual check lane.")

    with tab_exports:
        st.subheader("Run Artifacts")
        st.markdown(f"- Output folder: `{output_dir}`")
        st.markdown(f"- comments.jsonl: `{output_dir / 'comments.jsonl'}`")
        st.markdown(f"- analysis.json: `{output_dir / 'analysis.json'}`")
        st.markdown(f"- report.md: `{output_dir / 'report.md'}`")
        st.markdown(f"- report.html: `{output_dir / 'report.html'}`")

        analysis_json_text = json.dumps(analysis, indent=2)
        comments_jsonl_text = "\n".join(
            json.dumps(comment.to_dict(), ensure_ascii=True) for comment in comments
        )

        d1, d2, d3, d4 = st.columns(4)
        with d1:
            st.download_button(
                label="report.md",
                data=report_md,
                file_name="report.md",
                mime="text/markdown",
                width="stretch",
            )
        with d2:
            st.download_button(
                label="report.html",
                data=report_html,
                file_name="report.html",
                mime="text/html",
                width="stretch",
            )
        with d3:
            st.download_button(
                label="analysis.json",
                data=analysis_json_text,
                file_name="analysis.json",
                mime="application/json",
                width="stretch",
            )
        with d4:
            st.download_button(
                label="comments.jsonl",
                data=comments_jsonl_text,
                file_name="comments.jsonl",
                mime="application/x-ndjson",
                width="stretch",
            )
