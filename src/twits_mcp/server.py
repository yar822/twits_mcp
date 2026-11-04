from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .config import load_settings
from .http_runtime import run_http
from .mapping import InstrumentMapping
from .service import TwitsService
from .storage import MessageStorage
from .sync import HistorySynchronizer
from .telegram_provider import TelegramHistoryProvider
from . import worldview_store
from . import judged_messages
from llm_backend.relay.mcp_lifecycle import RelayProcess


settings = load_settings()
storage = MessageStorage(settings.database_path)
provider = TelegramHistoryProvider(settings)
synchronizer = HistorySynchronizer(settings, provider, storage)
service = TwitsService(settings, storage, synchronizer, InstrumentMapping(settings.mapping_path))
services = {settings.default_channel: service}
for channel in settings.channels:
    if channel == settings.default_channel:
        continue
    configured = settings.for_channel(channel)
    services[channel] = TwitsService(
        configured, storage,
        HistorySynchronizer(configured, provider.for_channel(configured), storage),
        InstrumentMapping(settings.mapping_path),
    )
for item in services.values():
    item.channel_services = services


@asynccontextmanager
async def lifespan(app):
    async with provider.session():
        yield {}

mcp = FastMCP(
    name="MarketTwits Telegram Archive",
    lifespan=lifespan,
    instructions=(
        "Search configured Telegram news archives. Use list_channels for sources. "
        "Use get_message_by_id with an exact source key and numeric message_id to read the original local archived message, without fetching, filtering or judging. Missing messages return found=false. "
        "Use get_asset_background for source price explanations: omitted version defaults to v3 for GC1!/marketfeed, reading pinned v6.2.1 includes with manual digest exclusions; digests and broad market roundups are excluded. Original text, saved LLM summaries and provenance are returned; all other assets/sources default to v1 local patterns. Explicit v1/v2 remain available; v2 is the partial Aug24–30,2026 Gold extraction. All versions are read-only, use inclusive start/end and exclusive publication as_of, never fetch or invoke models, and report coverage gaps. V3 has no exact-quote spans. Judgment availability is separate from publication as_of; saved results are retrospective. "
        "Use list_worldviews and get_worldview to inspect saved worldview frameworks, versions, historical evidence and UTC evidence cutoffs. These tools never fetch headlines or invoke models. Evidence cutoff and actual worldview availability are distinct; a retrospective reconstruction is not proof of historical availability. "
        "Use list_judge_datasets to discover published judging configurations, defaults and dated worldview segments. get_judged_messages hot-loads the explicitly selected dataset/default; optional configuration_version and dataset_id preserve older versions. as_of means UTC day start: historical_cutoff admits retrospective judgments using eligible cutoffs, while strict_available also enforces actual publication/availability. Headline dates use their own eligible worldview segment. Held/technical sources are opt-in via status. No filtering, fetching or inference is rerun. "
        "Time policy: use UTC for all query periods and returned timestamps, including publication, classification availability and context cutoff. "
        "Normalize explicit source/input offsets to UTC (for example 03:00+03:00 becomes 00:00Z); structured timestamps use ISO-8601 Z and text timestamps identify UTC. "
        "Do not shift timestamps already in UTC or infer a source offset from the Telegram client's display timezone. Offset-free query dates are interpreted as UTC. "
        "MarketTwits uses original hashtags; Market Feed uses generated topic tags mapped to assets. "
        "Use list_topics to inspect topic mappings; min_relevance defaults to macro (direct plus macro). "
        "Use view=events for local event grouping and min_materiality=medium or high for priority filtering. "
        "Materiality estimates potential importance, not measured price impact. Raw is the default view. "
        "view=major defaults to major_source=batch20: read collected DeepSeek-20 classifications for BRN1! (Oil) or NQ1! (Nasdaq-100) on marketfeed, without Telegram or paid LLM calls. "
        "Full collected history is supported. Use major_limit and next_cursor as major_cursor, keeping the query unchanged, to retrieve every page. "
        "Check major_summary.coverage_complete, classified_through and review_pending; missing classification intervals are reported, never silently generated. "
        "Major is materiality only: direction=not_assessed, actionable=null. Cached metadata includes headline IDs, publication time, model/prompt provenance, novelty_status and provisional event_id with explicit link status. "
        "Pending judgments have major=null and classification_status=pending in review_pending; they are not minor. "
        "Batch prompts expose later headlines: classification_context_cutoff (legacy Oil evaluation_available_at) is the latest visible input time. NQ records retrospective classification_available_at where present; Oil availability is unknown. Neither establishes historical real-time availability. "
        "major_source=single explicitly selects the older Oil-only potentially paid per-message judge, maximum seven days; NQ accepts batch20 only. "
        "Use view=worldview for published cached NQ1!, BRN1! Oil, GC1! Gold (USD) and BTCUSD Bitcoin worldview judgments on marketfeed, and MX1! Russian equities and USDRUB (SI1!) across marketfeed+markettwits. For BTC and Gold worldview, omitted channel or all uses marketfeed only; markettwits is unsupported. For MX and SI worldview, omitted channel or channel=all combines both sources; either channel name filters the cached results. classification defaults to high: high returns high only, medium returns high+medium, low returns high+medium+low. "
        "worldview_limit and next_cursor as worldview_cursor paginate messages; keep classification, dates, format and limit unchanged. End defaults to the published coverage cutoff. "
        "Worldview reads a separate snapshot; it never overwrites view=major or fetches Telegram or calls an LLM. Legacy keyword relevance is not reapplied. Leave min_relevance/min_materiality/major options at defaults. "
        "Inspect worldview_summary coverage, source_coverage_gaps and classification_counts. Pending judged rows are separate in review_pending with classification=null; upstream_pending_summary reports unresolved selection. Dedup review flags remain attached. SI positive means USD/RUB rises (ruble weakens); negative means USD/RUB falls (ruble strengthens). BTC positive means BTC/USD rises; negative means BTC/USD falls. Gold positive means USD gold rises; negative means USD gold falls, without RUB translation. Oil, MX, SI, BTC and Gold classifications are provisional: inspect worldview_summary.quality for known direction and duplicate issues. "
        "Worldview messages preserve classification, impact_kind (fundamental/market_reaction/context/uncertain), direction, supports/challenges relation, novelty, provisional event links and UTC provenance. High importance is not automatically actionable. "
        "Use view=worldview_v2 for the separate Gold GC1! story-v2 snapshot on marketfeed, including published retrospective backfills. It supports the same period, cumulative classification and worldview pagination parameters. Filter effective classification; preserve materiality_strength separately. Freshness-unresolved high materiality is review_pending with classification=null, never returned as completed high. event_groups preserve reviewed pilot episodes; new singleton groups are provisional and do not imply independent distinct events. IDs respect requested period/classification. Upstream selection pending is separate. Inspect published coverage rather than assuming current-day data; wider queries report gaps and never fetch/judge. Original pilot decisions and availability survive backfills. Existing worldview and major views are unchanged. "
        "Use view=worldview_v2.2 for updated grouped Gold GC1! judgments from August 3 through the published cached cutoff. It is a separate snapshot, leaving worldview_v2 unchanged. high returns only high, medium adds medium, low adds low; Pending judgments and upstream uncertainties remain separate with classification=null. Check current counts rather than assuming those totals for every period. IDs identify event groups or headline singletons; exact source_messages retain Telegram IDs, UTC publication times and links. Groups are filtered by packet-complete publication time, with earlier members explicitly context, not in-period headlines. evidence_role_status and metadata_pending_fields preserve unresolved metadata. canonical_event_id links reviewed repeats; novelty_status and novelty_review_pending are separate from materiality. High repeats remain visible; refreshes_driver_state=false means do not refresh persistent pressure. True is novelty eligibility only, not trading permission. model_novelty and reconciliation_available_at_utc preserve the original decision and later review timing. The view name v2.2 is distinct from the frozen v2.4 judge version. Queries never fetch or invoke models. "
        "Use view=v3_son55_low for cached Gold GC1! Sonnet 5.5 Low results from August 3 through the published cutoff, with fixed-system continuation. Default high; medium adds medium, low adds low. Separate review_pending and upstream_pending have classification=null; failed judgments have no classification availability. Source times are UTC, groups match packet completion, and prompt_layout/inherited_from_parent preserve mixed-layout provenance. The v3 view name is a public alias for full-v2 criteria, not a new worldview. No model or Telegram calls. "
        "Use view=v2_glm53_low for the separately published cached GLM-5.3 Low Gold full-v2 run from August 3 to its cached cutoff. It preserves completed classifications and explicit pending categories; 76 upstream uncertainties are separate. Defaults to high; medium includes high+medium and low adds low. It uses UTC, period filtering and worldview pagination. No models or Telegram calls are made. Existing views remain unchanged. "
        "worldview_application=retrospective_fixed applies one frozen later-built worldview to earlier headlines; inspect worldview_source_cutoff_utc. classification_context_cutoff_utc includes that worldview cutoff, while headline_context_cutoff_utc records headline/batch context separately. This is not an as-of historical simulation. "
        "Worldview event_group annotations are retrospective full-pilot grouping, with a separate grouping_context_cutoff_utc and in-period headline count; do not use later group annotations as evidence available at the headline time. "
        "Missing raw/events date ranges are fetched from Telegram automatically. "
        "Use search_messages for raw archive search, including messages without hashtags."
    ),
)


@mcp.tool()
async def asset_twits(
    instrument: Annotated[
        str,
        Field(
            description=(
                "Market instrument from instrument_hashtags.csv, optionally using "
                "EXCHANGE:SYMBOL. SI1! is treated as USDRUB"
            )
        ),
    ],
    start: Annotated[
        str | None,
        Field(
            description=(
                "Inclusive ISO-8601 UTC window start. Values without an offset are "
                "interpreted as UTC. When omitted, start is derived from end and days"
            )
        ),
    ] = None,
    end: Annotated[
        str | None,
        Field(
            description=(
                "Inclusive ISO-8601 UTC window end. Values without an offset are "
                "interpreted as UTC. Defaults to current UTC time, or the published classified cutoff for worldview/worldview_v2/worldview_v2.2/v2_glm53_low/v3_son55_low or view=major/major_source=batch20"
            )
        ),
    ] = None,
    days: Annotated[
        int | None,
        Field(ge=1, le=3650, description="Legacy lookback used only when start is omitted"),
    ] = 5,
    format: Annotated[
        Literal["text", "structured"],
        Field(description="Text output or structured message objects"),
    ] = "text",
    channel: Annotated[
        str | None, Field(description="Configured channel key; defaults to markettwits. For GC1! Gold worldview/worldview_v2/worldview_v2.2/v2_glm53_low/v3_son55_low or BTCUSD worldview, omitted or all uses marketfeed only; explicit markettwits is unsupported. For MX1! and USDRUB/SI1! view=worldview only, omitted channel or all combines both cached sources; marketfeed or markettwits filters a source. Use list_channels.")
    ] = None,
    min_relevance: Annotated[
        Literal["direct", "macro", "weak"],
        Field(description="Legacy Market Feed threshold: direct only, macro includes direct, weak includes all candidates. For worldview leave macro; relevance is already judged and old keyword rules are not reapplied.")
    ] = "macro",
    view: Annotated[
        Literal["raw", "events", "major", "worldview", "worldview_v2", "worldview_v2.2", "v2_glm53_low", "v3_son55_low"], Field(description="v3_son55_low is the separate Gold GC1! cached Sonnet 5.5 Low snapshot, including preserved legacy-layout judgments and fixed-system continuation. The public v3 name does not mean a v3 worldview prompt; full-v2 criteria were used. Period, cumulative classification and worldview pagination apply; pending is explicit and separate. v2_glm53_low is the separate saved Gold GC1! GLM-5.3 Low full-v2 snapshot on marketfeed. Reuse classification and worldview pagination; pending and upstream uncertainties remain separate with classification=null. Failed judgments keep classification_available_at_utc=null and expose processing_failure_available_at_utc. Raw, local events, cached major, published worldview, worldview_v2, or worldview_v2.2 (updated grouped Gold GC1! on marketfeed only). worldview_v2.2 returns grouped judgment units plus headline singletons from August 3; defaults high, uses classification/worldview pagination, and returns materiality pending, upstream pending and metadata flags separately. Group IDs are not Telegram headline IDs; source_messages preserve exact source IDs/times. A group matches the period at its latest-member publication time, not earliest source. Existing views are unchanged. worldview_v2 filters effective classification with high default, preserves materiality_strength and freshness separately, returns reviewed event_groups and explicit review_pending; reuse worldview_limit/cursor. Existing worldview supports NQ1!, BRN1!, GC1!, BTCUSD on marketfeed and MX1!/USDRUB/SI1! across both sources. UTC timestamps; missing coverage never triggers fetching or judging.")
    ] = "raw",
    min_materiality: Annotated[
        Literal["all", "medium", "high"],
        Field(description="Events only: rule-based potential importance, not measured price impact")
    ] = "all",
    major_source: Annotated[
        Literal["batch20", "single"], Field(description="Major only: batch20 reads collected Oil/NQ DeepSeek classifications without new calls, across full published history. single is Oil-only and selects the potentially paid per-message judge, limited to seven days; NQ rejects single.")
    ] = "batch20",
    major_limit: Annotated[
        int, Field(ge=1, le=500, description="Collected batch20 major messages per page. major_summary counts cover the entire requested window; review_pending is returned separately.")
    ] = 100,
    major_cursor: Annotated[
        str | None, Field(description="next_cursor from a batch20 major response; keep dates, format, relevance and limit unchanged. Restart pagination when the dataset changes.")
    ] = None,
    classification: Annotated[
        Literal["high", "medium", "low"], Field(description="worldview/worldview_v2/worldview_v2.2/v2_glm53_low/v3_son55_low: cumulative minimum classification. high=high only (default); medium=high+medium; low=high+medium+low. V2 filters effective classification, keeping materiality_strength separate. Pending, including unresolved freshness, is separate and never included as low. Leave at high for other views.")
    ] = "high",
    worldview_limit: Annotated[
        int, Field(ge=1, le=500, description="Worldview completed messages per page; default 100. total_count and worldview_summary counts cover the whole period; review_pending is separate.")
    ] = 100,
    worldview_cursor: Annotated[
        str | None, Field(description="next_cursor from worldview, worldview_v2, worldview_v2.2, v2_glm53_low or v3_son55_low; keep view, dates, classification, format and worldview_limit unchanged. Restart pagination if the published snapshot changes.")
    ] = None,
) -> dict:
    """Return relevant MarketTwits messages, newest first.

    Relevance uses the selected channel's hashtag mapping or text rules.
    An optional exchange prefix is discarded, and
    SI1! is treated as USDRUB. Both range boundaries are inclusive.
    Text messages use ``[22-Jul-26 19:27 UTC] message text``; structured messages
    contain a stable ID, ISO-8601 UTC timestamp, cleaned body, and hashtags.
    All views use UTC, including classification metadata. Explicit input/source
    offsets are converted to UTC once; already-UTC values are not shifted.
    """
    return await service.asset_twits(instrument, start, end, days, format, channel, min_relevance,
                                     view, min_materiality, major_source, major_limit, major_cursor,
                                     classification, worldview_limit, worldview_cursor)


@mcp.tool()
def get_asset_background(
    instrument: Annotated[str, Field(description="GC1!, BTCUSD, BRN1!, NQ1!, MX1!, USDRUB (SI1! alias); exchange prefixes accepted")],
    channel: Annotated[str, Field(description="Exact configured source key, e.g. marketfeed")],
    start: Annotated[str, Field(description="Inclusive ISO-8601 publication start; offset-free means UTC")],
    end: Annotated[str, Field(description="Inclusive ISO-8601 publication end; offset-free means UTC")],
    as_of: Annotated[str, Field(description="Exclusive publication cutoff; does not reconstruct historical text edits")],
    version: Annotated[Literal['v1', 'v2', 'v3'] | None, Field(description="Omitted/null: v3 for GC1!/marketfeed, v1 otherwise. v1: local patterns. v2: partial saved Aug24–30,2026 Gold extraction. v3: pinned v6.2.1 Gold includes/reason summaries, March2025–Oct20,2026 partial day. No inference or fallback.")] = None,
) -> dict:
    """Read source price explanations, newest first; Gold/marketfeed defaults to v3.

    Includes digest passages and retrospective explanations; excludes price-only
    reports. Matches are heuristic reported attribution, not verified causality.
    No Telegram downloads, model calls, sampling quotas or silent result cap.
    Inspect coverage.gaps and explanation_spans. All timestamps are UTC.
    V2 reads only saved partial judge metadata; inspect review_pending and dataset.
    V3 reads only consolidated include decisions; reasons are LLM summaries,
    explanation_spans is empty, and judgment availability is reported separately.
    It never generates missing metadata or falls back to another version.
    """
    return service.get_asset_background(instrument, channel, start, end, as_of, version)


@mcp.tool()
def list_topics(instrument: str | None = None) -> dict:
    """Inspect generated topic rules and relevance tiers linked to each instrument."""
    return service.list_topics(instrument)


@mcp.tool()
def list_channels() -> dict:
    """List configured archive sources, matching methods, and history boundaries."""
    return service.list_channels()


@mcp.tool()
def get_message_by_id(
    source: Annotated[str, Field(description="Exact configured source key, e.g. marketfeed or markettwits; use list_channels")],
    message_id: Annotated[int, Field(gt=0, le=2**63-1, strict=True, description="Original numeric Telegram message ID within that source")],
) -> dict:
    """Get one original archived message by source and ID. Missing: found=false/message=null. No Telegram fetches or model calls."""
    return service.get_message_by_id(source, message_id)


@mcp.tool()
def list_judge_datasets(
    asset: str = 'gold',
    configuration_version: str | None = None,
    as_of: Annotated[str | None, Field(description="YYYY-MM-DD at 00:00 UTC; only eligible worldview cutoffs are listed")] = None,
    availability_mode: Literal['historical_cutoff','strict_available'] = 'historical_cutoff',
) -> dict:
    """Discover published judge configurations, defaults, snapshots and date-eligible segments. Hot-loaded; no inference."""
    return judged_messages.list_datasets(asset=asset,configuration_version=configuration_version,
        as_of=as_of,availability_mode=availability_mode,project=settings.project_root)


@mcp.tool()
def get_judged_messages(
    asset: Annotated[str, Field(description="Published light-judge asset; currently gold only")] = 'gold',
    start: Annotated[str | None, Field(description="Inclusive publication start, ISO-8601; date-only and naive values are UTC")] = None,
    end: Annotated[str | None, Field(description="Inclusive publication end; date-only includes the entire UTC day; omitted uses saved coverage end")] = None,
    strength: Annotated[Literal['high','medium','low'] | None, Field(description="Exact grade, not cumulative. Omit to include all valid kinds, grades and semantic uncertain")] = None,
    kind: Literal['driver_information','price_only','unrelated','uncertain','excluded'] | None = None,
    status: Annotated[Literal['judged','technical_pending','held','all'], Field(description="Default judged excludes held/technical failures; semantic uncertain is a valid judged result")] = 'judged',
    topic: Annotated[str | None, Field(description="Exact worldview topic name")] = None,
    source_ids: Annotated[list[int] | None, Field(description="Exact numeric marketfeed message IDs")] = None,
    limit: Annotated[int, Field(ge=1, le=500)] = 100,
    cursor: Annotated[str | None, Field(description="next_cursor; keep all filters and limit unchanged")] = None,
    dataset_id: Annotated[str | None, Field(description="Exact immutable published snapshot; omit to resolve the instrument default configuration")] = None,
    configuration_version: Annotated[str | None, Field(description="Exact judging configuration identity, including judge/worldview family/model; no cross-version fallback")] = None,
    as_of: Annotated[str | None, Field(description="YYYY-MM-DD at 00:00 UTC: selects eligible worldview cutoffs and excludes headlines at or after that boundary")] = None,
    availability_mode: Annotated[Literal['historical_cutoff','strict_available'], Field(description="historical_cutoff permits retrospective computation; strict_available additionally requires actual dataset publication, worldview and judgment availability by as_of")] = 'historical_cutoff',
) -> dict:
    """Read saved digest-cleaned light judgments with full text, reasons and original provenance. No models or fetching."""
    return judged_messages.query(asset=asset, start=start, end=end, strength=strength, kind=kind,
        status=status, topic=topic, source_ids=source_ids, limit=limit, cursor=cursor,
        dataset_id=dataset_id,configuration_version=configuration_version,as_of=as_of,
        availability_mode=availability_mode,project=settings.project_root)


@mcp.tool()
def list_worldviews(asset: Annotated[str | None, Field(description="Saved asset key, e.g. gold, nq, oil, mx, si or btc; omit for all")] = None) -> dict:
    """List saved snapshots and explicit default construction versions; multiple dates can share the default version. No inference or fetching."""
    return worldview_store.public_worldview_list(asset, project=settings.project_root)


@mcp.tool()
def get_worldview(
    worldview_id: Annotated[str | None, Field(description="Exact worldview_id from list_worldviews; provide this or asset")] = None,
    detail: Literal['topics','compact','evidence','full'] = 'topics',
    asset: Annotated[str | None, Field(description="Asset key, e.g. gold; requires as_of. Omit when using an exact worldview_id")] = None,
    as_of: Annotated[str | None, Field(description="Required with asset: YYYY-MM-DD UTC day. Within the default or explicit construction version, selects latest exclusive evidence cutoff <= day start. Actual availability is separate.")] = None,
    construction_version: Annotated[str | None, Field(description="Optional construction/prompt version, e.g. light-worldview-v2.5.7; defaults to the configured instrument construction version. Saved review revisions are distinct; use exact worldview_id for a particular revision.")] = None,
) -> dict:
    """Read topics and conditional effects by default. Every detail level omits keyword/retrieval rules. No inference or refresh."""
    return worldview_store.public_worldview(worldview_id,detail,asset=asset,as_of=as_of,
        construction_version=construction_version,project=settings.project_root)


@mcp.tool()
async def search_messages(
    channel: Annotated[str | None, Field(description="Configured source key")] = None,
    query: Annotated[str, Field(description="Literal case-insensitive substring; empty returns all messages")] = "",
    start: Annotated[str | None, Field(description="Inclusive ISO-8601 UTC start")] = None,
    end: Annotated[str | None, Field(description="Inclusive ISO-8601 UTC end; defaults to now")] = None,
    days: Annotated[int, Field(ge=1, le=3650)] = 5,
    limit: Annotated[int, Field(ge=1, le=1000)] = 100,
    cursor: Annotated[str | None, Field(description="next_cursor from the previous page; keep channel and query unchanged")] = None,
) -> dict:
    """Search raw archived text independently of instrument classification.

    Pages are newest first. A cursor freezes the original date window.
    has_more and next_cursor explicitly report remaining results.
    All timestamps and windows use UTC; explicit input/source offsets are
    converted to UTC once. Structured timestamps end in Z.
    """
    return await service.search_messages(channel, query, start, end, days, limit, cursor)


def main() -> None:
    parser = argparse.ArgumentParser(description="MarketTwits archive MCP server")
    parser.add_argument(
        "transport", choices=["stdio", "streamable-http"], default="stdio", nargs="?"
    )
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--relay-shutdown-timeout",type=int,default=30,
        help="Seconds to drain active LLM calls before stopping MCP's Relay child (default: 30)")
    parser.add_argument(
        "--shutdown-timeout", type=int, default=10,
        help="Seconds to drain HTTP connections on Ctrl+C before cancelling requests (default: 10)",
    )
    args = parser.parse_args()
    if args.shutdown_timeout <= 0:
        parser.error("--shutdown-timeout must be positive")
    if not 1 <= args.relay_shutdown_timeout <= 3600:
        parser.error("--relay-shutdown-timeout must be between 1 and 3600 seconds")
    # Own Relay for the host process, not each FastMCP client session.
    with RelayProcess(settings.project_root,args.relay_shutdown_timeout):
        if args.transport == "stdio":
            mcp.run()
        else:
            mcp.settings.host = args.host
            mcp.settings.port = args.port
            run_http(mcp, args.host, args.port, args.shutdown_timeout)


if __name__ == "__main__":
    main()
