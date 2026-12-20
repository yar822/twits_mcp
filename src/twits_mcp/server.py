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
from .sync_v2 import HistorySynchronizer
from .telegram_provider import TelegramHistoryProvider
from . import worldview_store
from . import judged_messages
from . import judge_story_collection, judge_story_context, judge_story_embedding
from llm_backend.relay.mcp_lifecycle import RelayProcess


settings = load_settings()
storage = MessageStorage(settings.database_path)
provider = TelegramHistoryProvider(settings)
synchronizer = HistorySynchronizer(settings, provider, storage)
service = TwitsService(settings, storage, synchronizer, InstrumentMapping(settings.mapping_path), normalization_version="v4")
services = {settings.default_channel: service}
for channel in settings.channels:
    if channel == settings.default_channel:
        continue
    configured = settings.for_channel(channel)
    services[channel] = TwitsService(
        configured, storage,
        HistorySynchronizer(configured, provider.for_channel(configured), storage),
        InstrumentMapping(settings.mapping_path), normalization_version="v4",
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
        "Use get_asset_background for saved source explanations: omitted version uses each instrument/source publication default. v4 serves sealed Gold, BTC and Nasdaq-100 (NQ1!) MarketFeed datasets and two-source MX and USD/RUB datasets. Publication updates hot-load. MX1! and USDRUB accept channel=all to combine sources. Explicit v3 preserves Gold's v6.2.1 snapshot. Unconfigured assets/sources default to v1 local patterns. All versions are read-only, use inclusive start/end and exclusive publication as_of, never fetch or invoke models, and report coverage gaps. Judgment availability is separate; saved results are retrospective. "
        "Use list_worldviews and get_worldview to inspect saved worldview frameworks, versions, historical evidence and UTC evidence cutoffs. These tools never fetch headlines or invoke models. Evidence cutoff and actual worldview availability are distinct; a retrospective reconstruction is not proof of historical availability. "
        "Use list_judge_datasets to discover published judging configurations, defaults and dated worldview segments. get_judged_messages hot-loads the explicitly selected dataset/default; optional configuration_version and dataset_id preserve older versions. as_of means UTC day start: historical_cutoff admits retrospective judgments using eligible cutoffs, while strict_available also enforces actual publication/availability. Headline dates use their own eligible worldview segment. Held/technical sources are opt-in via status. No filtering, fetching or inference is rerun. "
        "Time policy: use UTC for all query periods and returned timestamps, including publication, classification availability and context cutoff. "
        "Normalize explicit source/input offsets to UTC (for example 03:00+03:00 becomes 00:00Z); structured timestamps use ISO-8601 Z and text timestamps identify UTC. "
        "Do not shift timestamps already in UTC or infer a source offset from the Telegram client's display timezone. Offset-free query dates are interpreted as UTC. "
        "Use get_messages for a complete channel/date range and search_messages for literal case-insensitive text search, including untagged messages. "
        "Both download missing history first. Set filtered=true for eligible headlines using accepted SQL digest/duplicate flags: MarketFeed structural digests then RapidFuzz 80% within 120 minutes. MarketTwits applies content-only exclusions with deduplication disabled; other channels use their own policy. "
        "Filtering preserves complete original text, happens before pagination and fails if flags are missing, stale or incomplete. Raw filtered=false remains the default. total_matches counts the selected mode; message_filter reports settings and exclusions when enabled. "
        "Set normalized=true with filtered=true to add precomputed Russian/English normalized_text, normalizer_id and source_text_sha256; originals remain intact. Search defaults to original literal substrings. search_mode=normalized requires filtered=true and matches conservative normalized literals with reviewed v4 original-text phrase families; normalized controls output separately. Exact get_message_by_id also supports normalized=true for eligible originals. Missing/stale normalization fails explicitly and requires a finite backfill/drain. "
        "Cursor pages must keep channel, query, filtered, normalized, search_mode and limit unchanged. Filtered cursors bind the policy/build and matching result inventory; normalized cursors also bind normalizer identity, and normalized search binds matcher version. Restart pagination if these change. "
        "get_messages returns up to 1000 messages per page; search_messages returns up to 50. Use next_cursor to retrieve every page. "
        "asset_twits is temporarily disabled and is not an MCP tool. Use list_topics to inspect source topic mappings. "
        "Saved Background and judged snapshots remain separate immutable outputs. Current raw-message flags do not silently rewrite published results."
    ),
)


# Temporarily unregistered by user request. Preserve the internal implementation
# and saved-view readers; remote MCP clients cannot invoke asset_twits.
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
    channel: Annotated[str, Field(description="Configured source key, e.g. marketfeed or markettwits. MX1! and USDRUB also accept all to combine both published sources.")],
    start: Annotated[str, Field(description="Inclusive ISO-8601 publication start; offset-free means UTC")],
    end: Annotated[str, Field(description="Inclusive ISO-8601 publication end; offset-free means UTC")],
    as_of: Annotated[str, Field(description="Exclusive publication cutoff; does not reconstruct historical text edits")],
    version: Annotated[Literal['v1', 'v2', 'v3', 'v4'] | None, Field(description="Omitted/null uses the instrument/source publication default, or v1 when unconfigured. V1 uses local patterns. V2 and v3 preserve Gold snapshots. V4 includes sealed Gold, BTC, Nasdaq-100, MX and USD/RUB Background.")] = None,
) -> dict:
    """Read saved asset price explanations and mechanism evidence, newest first.

    V3 and V4 use frozen source eligibility. V4 hot-loads the published dataset pointer.
    V4 adds duplicate_count for processed reprints published strictly before as_of.
    Counts are null if the published filter build cannot be read from the current archive.
    Single-story analysis is retained regardless of length or
    line count. V1/V2 can include digest passages. Attribution is not verified causality.
    No Telegram downloads, model calls, sampling quotas or silent result cap.
    Inspect coverage.gaps and explanation_spans. All timestamps are UTC.
    V2 reads only saved partial judge metadata; inspect review_pending and dataset.
    V3 and V4 read saved include decisions; reasons are LLM summaries,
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
    normalized: Annotated[bool, Field(strict=True, description="Add stored RU/EN normalized_text and its version/hash for an eligible original. Fails if excluded, stale or not backfilled. Original text is preserved; no normalization is computed by this lookup.")] = False,
) -> dict:
    """Get one original archived message by source and ID. Missing: found=false/message=null. No Telegram fetches or model calls."""
    return service.get_message_by_id(source, message_id, normalized)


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
def get_judge_story_context(
    dataset_id: Annotated[str, Field(description="Exact published Judge dataset used to select the High headlines")],
    source_ids: Annotated[list[int], Field(min_length=1, max_length=500, description="Numeric source IDs of selected Highs")],
    cutoff: Annotated[str | None, Field(description="Inclusive assessment timestamp with UTC offset. Omit to use each High's own publication time.")] = None,
    asset: str = 'gold',
    availability_mode: Literal['historical_cutoff', 'strict_available'] = 'historical_cutoff',
    history_collection_id: Annotated[str | None, Field(description="Exact frozen history collection. Omit for this dataset's explicit history default.")] = None,
    lookback_days: Annotated[int, Field(strict=True, ge=1, le=365, description="Days before the High to retain from its history collection.")] = 21,
) -> dict:
    """Fetch deterministic timelines plus saved pilot story_relationships when registered. Pilot roles are provisional and never set clocks. No inference or downloads."""
    return judge_story_context.query(dataset_id=dataset_id, source_ids=source_ids, cutoff=cutoff,
        asset=asset, availability_mode=availability_mode, project=settings.project_root,
        history_collection_id=history_collection_id, lookback_days=lookback_days)


@mcp.tool()
def collect_judge_story_context(
    dataset_id: Annotated[str, Field(description="Exact published Judge dataset for the selected Highs")],
    source_ids: Annotated[list[int], Field(min_length=1, max_length=500, description="Numeric source IDs of selected Highs")],
    cutoff: Annotated[str | None, Field(description="Inclusive UTC-offset timestamp. Defaults to each High's publication time.")] = None,
    asset: str = 'gold',
    availability_mode: Literal['historical_cutoff', 'strict_available'] = 'historical_cutoff',
    lookback_days: Annotated[int, Field(strict=True, ge=1, le=judge_story_collection.MAX_LOOKBACK_DAYS,
        description="Days before each High for fallback archive keyword search outside the Judge dataset. Recognized developments use their own windows.")] = judge_story_collection.DEFAULT_LOOKBACK_DAYS,
) -> dict:
    """Collect saved semantic story assignments and unverified archive keyword hits for Highs. No model calls or downloads."""
    return judge_story_collection.query(dataset_id=dataset_id, source_ids=source_ids, cutoff=cutoff,
        asset=asset, availability_mode=availability_mode, lookback_days=lookback_days, project=settings.project_root)


@mcp.tool()
def collect_judge_story_context_embedding(
    dataset_id: Annotated[str, Field(description="Exact published Judge dataset for the selected Highs")],
    source_ids: Annotated[list[int], Field(min_length=1, max_length=500, description="Numeric source IDs of selected Highs")],
    cutoff: Annotated[str | None, Field(description="Inclusive UTC-offset timestamp. Defaults to each High's publication time.")] = None,
    asset: str = 'gold',
    availability_mode: Literal['historical_cutoff', 'strict_available'] = 'historical_cutoff',
    lookback_days: Annotated[int, Field(strict=True, ge=1, le=judge_story_collection.MAX_LOOKBACK_DAYS,
        description="Days before each High to search inside the installed vector index.")] = judge_story_collection.DEFAULT_LOOKBACK_DAYS,
) -> dict:
    """Retrieve rule-screened reports using Qwen embeddings. Reports partial index coverage. An uncached High uses one local embedding request."""
    return judge_story_embedding.query(dataset_id=dataset_id, source_ids=source_ids, cutoff=cutoff,
        asset=asset, availability_mode=availability_mode, lookback_days=lookback_days, project=settings.project_root)


@mcp.tool()
def list_worldviews(asset: Annotated[str | None, Field(description="Saved asset key, e.g. gold, nq, oil, mx, si or btc; omit for all")] = None) -> dict:
    """List saved snapshots and explicit default construction versions; multiple dates can share the default version. No inference or fetching."""
    return worldview_store.public_worldview_list(asset, project=settings.project_root)


@mcp.tool()
def get_worldview(
    worldview_id: Annotated[str | None, Field(description="Optional exact snapshot override from list_worldviews. May accompany asset, as_of and construction_version, which must agree with the snapshot. Exact-ID-only requests also remain supported.")] = None,
    detail: Literal['topics','compact','evidence','full'] = 'topics',
    asset: Annotated[str | None, Field(description="Asset key, e.g. gold; requires as_of. With worldview_id, validates that the snapshot belongs to this asset.")] = None,
    as_of: Annotated[str | None, Field(description="Required with asset: YYYY-MM-DD UTC day. Selects latest exclusive evidence cutoff <= day start, or validates that an explicit worldview_id has no later cutoff. Actual availability is separate.")] = None,
    construction_version: Annotated[str | None, Field(description="Optional construction/prompt version, e.g. light-worldview-v2.5.13. Without worldview_id, overrides the instrument default; with worldview_id, must match the snapshot's construction version. Saved review/model revisions are selected by worldview_id.")] = None,
) -> dict:
    """Read saved topics and conditional effects; optional worldview_id pins a dated request. Every detail level omits keyword/retrieval rules. No inference or refresh."""
    return worldview_store.public_worldview(worldview_id,detail,asset=asset,as_of=as_of,
        construction_version=construction_version,project=settings.project_root)


@mcp.tool()
def list_worldview_toolkit(
    asset: Annotated[str | None, Field(description="Asset key such as gold, nq, oil, mx, si or btc. Omit for all.")] = None,
    tool: Literal['all', 'background', 'judge', 'worldview'] = 'all',
) -> dict:
    """Discover readable versions, defaults, dates, and pipeline metadata without retrieving content."""
    from .worldview_toolkit import list_versions
    return list_versions(asset, tool, project=settings.project_root,
                         channels={name: item.settings.channel_id for name, item in services.items()})


@mcp.tool()
async def get_messages(
    channel: Annotated[str, Field(description="Exact configured source key; use list_channels")],
    start: Annotated[str | None, Field(description="Inclusive ISO-8601 start; required on first page. Date-only and naive timestamps mean UTC midnight")] = None,
    end: Annotated[str | None, Field(description="Inclusive ISO-8601 end; required on first page. Date-only means UTC midnight, not end of day")] = None,
    limit: Annotated[int, Field(ge=1, le=1000)] = 1000,
    cursor: Annotated[str | None, Field(description="next_cursor from previous page; keep channel unchanged; omit dates to reuse the frozen period")] = None,
    filtered: Annotated[bool, Field(strict=True, description="False: raw archive (default). True: apply accepted source eligibility; MarketFeed excludes digests/later duplicates, MarketTwits uses content-only rules without deduplication; preserves original text. Keep this option and limit unchanged across cursor pages.")] = False,
    as_of: Annotated[str | None, Field(description="With filtered=true, optional inclusive ISO-8601 publication cutoff for duplicate_count only. Omit for all currently linked reprints. Cursor pages inherit this cutoff.")] = None,
    normalized: Annotated[bool, Field(strict=True, description="Requires filtered=true. Add precomputed RU/EN normalized_text plus normalizer_id/source_text_sha256, preserving original text. Fails for missing/stale normalization. Keep normalized and limit unchanged across cursor pages.")] = False,
) -> dict:
    """Get raw messages for a period, downloading missing Telegram history first.

    Returns up to 1000 messages per page, newest first. filtered=true applies
    saved digest/duplicate eligibility before pagination; incomplete flags fail.
    count is the page size; total_matches counts the full period before pagination.
    has_more/next_cursor report remaining pages; sync reports download and coverage.
    Downloads are not capped by limit. Uses no model calls.
    """
    return await service.get_messages(channel, start, end, limit, cursor, filtered, as_of, normalized)


@mcp.tool()
async def search_messages(
    channel: Annotated[str | None, Field(description="Configured source key")] = None,
    query: Annotated[str, Field(description="Literal case-insensitive substring; empty returns all messages")] = "",
    start: Annotated[str | None, Field(description="Inclusive ISO-8601 UTC start")] = None,
    end: Annotated[str | None, Field(description="Inclusive ISO-8601 UTC end; defaults to now")] = None,
    days: Annotated[int, Field(ge=1, le=3650)] = 5,
    limit: Annotated[int, Field(ge=1, le=50)] = 50,
    cursor: Annotated[str | None, Field(description="next_cursor from the previous page; keep channel and query unchanged")] = None,
    filtered: Annotated[bool, Field(strict=True, description="False: search raw text (default). True: return source-eligible headlines: MarketFeed digest/duplicate rules; MarketTwits content-only rules with deduplication disabled. Full original text is preserved; keep filtered and limit unchanged across pages.")] = False,
    as_of: Annotated[str | None, Field(description="With filtered=true, optional inclusive ISO-8601 publication cutoff for duplicate_count only. Omit for all currently linked reprints. Cursor pages inherit this cutoff.")] = None,
    normalized: Annotated[bool, Field(strict=True, description="Requires filtered=true. Add stored RU/EN normalized_text plus version/hash. This selects output; search_mode selects the matching representation. Keep normalized and limit unchanged across cursor pages; missing/stale normalization fails explicitly.")] = False,
    search_mode: Annotated[Literal['original', 'normalized'], Field(description="original: existing literal substring search (default). normalized: requires filtered=true; normalize the query with the same version and match an ordered whole-word literal phrase against stored RU/EN normalized text. Keep mode unchanged across cursor pages.")] = 'original',
) -> dict:
    """Search original or normalized archived text independently of instrument classification.

    filtered=true uses accepted SQL eligibility before pagination and fails if
    filtering is incomplete. Pages contain at most 50 messages. total_matches counts all
    matches in the window before pagination; count is the current page size.
    A cursor freezes the original date window.
    has_more and next_cursor explicitly report remaining results.
    All timestamps and windows use UTC; explicit input/source offsets are
    converted to UTC once. Structured timestamps end in Z.
    search_mode=normalized matches the query and stored messages using the same
    RU/EN normalizer; it requires filtered=true and complete window coverage.
    """
    return await service.search_messages(channel, query, start, end, days, limit, cursor, filtered, as_of, normalized, search_mode)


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
