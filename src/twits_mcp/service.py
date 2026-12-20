from __future__ import annotations

import json
import base64
import asyncio
import os
from datetime import timedelta
from pathlib import Path

from .cleaning import clean_message_text
from .events import build_events
from .config import Settings
from .mapping import InstrumentMapping, normalize_instrument
from .oil_major import OilMajorJudge, major_view
from .oil_major_archive import OilMajorArchive
from .nq_major_archive import NqMajorArchive
from .worldview_archive import WorldviewArchive
from .worldview_v2_archive import WorldviewV2Archive
from .worldview_v22_archive import WorldviewV22Archive
from .glm_gold_archive import GlmGoldArchive
from .sonnet_gold_archive import SonnetGoldArchive
from .relevance import TIERS, TopicClassifier
from .storage import MessageStorage, parse_utc, utc_iso
from .sync import HistorySynchronizer, parse_datetime


class TwitsService:
    def _normalization_reader(self):
        if self.normalization_version == 'v4':
            from . import message_reader_v4
            return message_reader_v4
        from . import message_reader
        return message_reader

    def _normalization_matcher_version(self):
        if self.normalization_version == 'v4':
            from .message_matching_v3 import VERSION
        else:
            from .message_matching_v1 import VERSION
        return VERSION

    def __init__(
        self,
        settings: Settings,
        storage: MessageStorage,
        synchronizer: HistorySynchronizer,
        mapping: InstrumentMapping,
        normalization_version: str = "v3",
    ):
        self.settings = settings
        if normalization_version not in ("v3","v4"):
            raise ValueError("Unsupported normalization version")
        self.normalization_version = normalization_version
        self.storage = storage
        self.synchronizer = synchronizer
        self.mapping = mapping
        self.channel_services: dict[str, TwitsService] = {}
        self.oil_major_judge = None
        dataset = Path(os.environ.get("OIL_MAJOR_BATCH_DATASET", "research/major/oil_deepseek20_aug03"))
        self.oil_major_archive = OilMajorArchive(dataset if dataset.is_absolute() else settings.project_root / dataset)
        nq_dataset = Path(os.environ.get("NQ_MAJOR_BATCH_DATASET", "research/major/nq_deepseek20_aug03_v5"))
        self.nq_major_archive = NqMajorArchive(nq_dataset if nq_dataset.is_absolute() else settings.project_root / nq_dataset)
        default_worldview = "worldview_output/nq_worldview"
        if not (settings.project_root / default_worldview / "manifest.json").is_file():
            default_worldview = "worldview_output/nq_worldview_oct12_18_v2"
        worldview_dataset = Path(os.environ.get("NQ_WORLDVIEW_DATASET", default_worldview))
        self.worldview_archive = WorldviewArchive(worldview_dataset if worldview_dataset.is_absolute() else settings.project_root / worldview_dataset)
        oil_worldview_dataset = Path(os.environ.get("OIL_WORLDVIEW_DATASET", "worldview_output/oil_worldview"))
        self.oil_worldview_archive = WorldviewArchive(
            oil_worldview_dataset if oil_worldview_dataset.is_absolute() else settings.project_root / oil_worldview_dataset,
            expected_instrument="BRN1!")
        mx_worldview_dataset = Path(os.environ.get("MX_WORLDVIEW_DATASET", "worldview_output/mx_worldview"))
        self.mx_worldview_archive = WorldviewArchive(
            mx_worldview_dataset if mx_worldview_dataset.is_absolute() else settings.project_root / mx_worldview_dataset,
            expected_instrument="MX1!")
        si_worldview_dataset = Path(os.environ.get("SI_WORLDVIEW_DATASET", "worldview_output/si_worldview"))
        self.si_worldview_archive = WorldviewArchive(
            si_worldview_dataset if si_worldview_dataset.is_absolute() else settings.project_root / si_worldview_dataset,
            expected_instrument="USDRUB")
        btc_worldview_dataset = Path(os.environ.get("BTC_WORLDVIEW_DATASET", "worldview_output/btc_worldview"))
        self.btc_worldview_archive = WorldviewArchive(
            btc_worldview_dataset if btc_worldview_dataset.is_absolute() else settings.project_root / btc_worldview_dataset,
            expected_instrument="BTCUSD")
        gold_worldview_dataset = Path(os.environ.get("GOLD_WORLDVIEW_DATASET", "worldview_output/gold_worldview"))
        self.gold_worldview_archive = WorldviewArchive(
            gold_worldview_dataset if gold_worldview_dataset.is_absolute() else settings.project_root / gold_worldview_dataset,
            expected_instrument="GC1!")
        gold_v2_dataset = Path(os.environ.get("GOLD_WORLDVIEW_V2_DATASET", "worldview_output/gold_worldview_v2"))
        self.gold_worldview_v2_archive = WorldviewV2Archive(
            gold_v2_dataset if gold_v2_dataset.is_absolute() else settings.project_root / gold_v2_dataset)
        gold_v22_dataset = Path(os.environ.get("GOLD_WORLDVIEW_V22_DATASET", "worldview_output/gold_worldview_v2_2"))
        self.gold_worldview_v22_archive = WorldviewV22Archive(
            gold_v22_dataset if gold_v22_dataset.is_absolute() else settings.project_root / gold_v22_dataset)
        glm_dataset = Path(os.environ.get("GOLD_GLM53_LOW_DATASET", "worldview_output/gold_v2_glm53_low"))
        self.gold_glm53_low_archive = GlmGoldArchive(
            glm_dataset if glm_dataset.is_absolute() else settings.project_root / glm_dataset)

        sonnet_dataset = Path(os.environ.get("GOLD_SON55_LOW_DATASET", "worldview_output/gold_v3_son55_low"))
        self.gold_son55_low_archive = SonnetGoldArchive(
            sonnet_dataset if sonnet_dataset.is_absolute() else settings.project_root / sonnet_dataset)

    async def asset_twits(
        self,
        instrument: str,
        start: str | None = None,
        end: str | None = None,
        days: int | None = 5,
        format: str = "text",
        channel: str | None = None,
        min_relevance: str = "macro",
        view: str = "raw",
        min_materiality: str = "all",
        major_source: str = "batch20",
        major_limit: int = 100,
        major_cursor: str | None = None,
        classification: str = "high",
        worldview_limit: int = 100,
        worldview_cursor: str | None = None,
    ) -> dict:
        multisource_worldview = view == "worldview" and normalize_instrument(instrument) in ("MX1!", "USDRUB")
        if view in ("worldview", "worldview_v2", "worldview_v2.2", "v2_glm53_low", "v3_son55_low") and normalize_instrument(instrument) in ("BTCUSD", "GC1!") and channel in (None, "all"):
            selected = self.select_channel("marketfeed")
        else:
            selected = self if multisource_worldview and channel in (None, "all") else self.select_channel(channel)
        if selected is not self:
            return await selected.asset_twits(instrument, start, end, days, format, channel=channel,
                                              min_relevance=min_relevance, view=view,
                                              min_materiality=min_materiality, major_source=major_source,
                                              major_limit=major_limit, major_cursor=major_cursor,
                                              classification=classification, worldview_limit=worldview_limit,
                                              worldview_cursor=worldview_cursor)
        if view not in ("raw", "events", "major", "worldview", "worldview_v2", "worldview_v2.2", "v2_glm53_low", "v3_son55_low"):
            raise ValueError("view must be raw, events, major, worldview, worldview_v2, worldview_v2.2, or v2_glm53_low, or v3_son55_low")
        classification = classification.lower() if isinstance(classification, str) else None
        if classification not in ("high", "medium", "low"):
            raise ValueError("classification must be high, medium, or low")
        if view not in ("worldview", "worldview_v2", "worldview_v2.2", "v2_glm53_low", "v3_son55_low") and (classification != "high" or worldview_cursor or worldview_limit != 100):
            raise ValueError("classification/worldview_limit/worldview_cursor require view=worldview, worldview_v2, worldview_v2.2, or v2_glm53_low, or v3_son55_low")
        if min_materiality not in ("all", "medium", "high"):
            raise ValueError("min_materiality must be all, medium, or high")
        if view == "raw" and min_materiality != "all":
            raise ValueError("min_materiality filtering requires view=events")
        if min_relevance not in TIERS:
            raise ValueError("min_relevance must be direct, macro, or weak")
        if major_source not in ("batch20", "single"):
            raise ValueError("major_source must be batch20 or single")
        if major_cursor and (view != "major" or major_source != "batch20"):
            raise ValueError("major_cursor requires view=major and major_source=batch20")
        instrument_key = normalize_instrument(instrument)
        if view in ("worldview_v2", "worldview_v2.2", "v2_glm53_low", "v3_son55_low"):
            if instrument_key != "GC1!" or self.settings.default_channel != "marketfeed":
                raise ValueError(f"view={view} supports GC1! Gold on marketfeed only")
            if min_materiality != "all" or min_relevance != "macro" or major_source != "batch20" or major_limit != 100:
                raise ValueError(f"view={view} uses classification and worldview_limit; leave legacy options at defaults")
        if view == "worldview":
            if instrument_key not in ("NQ1!", "BRN1!", "BTCUSD", "GC1!", "MX1!", "USDRUB") or (instrument_key not in ("MX1!", "USDRUB") and self.settings.default_channel != "marketfeed"):
                raise ValueError("view=worldview supports NQ1!, BRN1!, BTCUSD and GC1! Gold on marketfeed; MX1! and USDRUB/SI1! support all, marketfeed or markettwits")
            if min_materiality != "all" or min_relevance != "macro" or major_source != "batch20" or major_limit != 100:
                raise ValueError("view=worldview uses classification and worldview_limit; leave legacy relevance/materiality/major options at defaults")
        if view == "major":
            if instrument_key not in ("BRN1!", "NQ1!") or self.settings.default_channel != "marketfeed":
                raise ValueError("major batch20 supports BRN1! and NQ1! on marketfeed only")
            if major_source == "single" and instrument_key != "BRN1!":
                raise ValueError("major_source=single is oil-only; NQ uses cached batch20 results")
            if min_materiality != "all":
                raise ValueError("view=major uses its update judge; leave min_materiality=all")
        if days is not None and (
            isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650
        ):
            raise ValueError("days must be an integer between 1 and 3650")
        if format not in ("text", "structured"):
            raise ValueError('format must be "text" or "structured"')
        if view in ("worldview_v2", "worldview_v2.2", "v2_glm53_low", "v3_son55_low"):
            archive = {"worldview_v2":self.gold_worldview_v2_archive,
                       "worldview_v2.2":self.gold_worldview_v22_archive,
                       "v2_glm53_low":self.gold_glm53_low_archive,
                       "v3_son55_low":self.gold_son55_low_archive}[view]
            return await asyncio.to_thread(archive.query, start=start, end=end,
                days=days, classification=classification, limit=worldview_limit,
                cursor=worldview_cursor, format=format)
        if view == "worldview":
            if instrument_key in ("MX1!", "USDRUB"):
                archive = self.mx_worldview_archive if instrument_key == "MX1!" else self.si_worldview_archive
                return await asyncio.to_thread(archive.query, start=start, end=end,
                    days=days, classification=classification, limit=worldview_limit,
                    cursor=worldview_cursor, format=format, source_channel=channel if channel not in (None,"all") else None)
            archive = {"NQ1!":self.worldview_archive,"BRN1!":self.oil_worldview_archive,
                       "BTCUSD":self.btc_worldview_archive,"GC1!":self.gold_worldview_archive}[instrument_key]
            return await asyncio.to_thread(archive.query, start=start, end=end,
                days=days, classification=classification, limit=worldview_limit,
                cursor=worldview_cursor, format=format)
        if view == "major" and major_source == "batch20":
            archive = self.nq_major_archive if instrument_key == "NQ1!" else self.oil_major_archive
            return await asyncio.to_thread(archive.query, start=start, end=end,
                days=days, min_relevance=min_relevance, limit=major_limit,
                cursor=major_cursor, format=format)
        window_end = parse_datetime(end)
        if start is None:
            window_start = window_end - timedelta(days=days or 5)
        else:
            window_start = parse_datetime(start)
        if window_start > window_end:
            raise ValueError("start must not be later than end")
        if view == "major" and window_end - window_start > timedelta(days=7):
            raise ValueError("major pilot requests are limited to seven days plus causal context")
        query_start = window_start
        if view == "major":
            if self.oil_major_judge is None:
                self.oil_major_judge = OilMajorJudge(self.settings.database_path.with_name("oil_major.sqlite3"))
            query_start -= timedelta(hours=self.oil_major_judge.config.context_hours)
        classifier = None
        if self.settings.matching == "text":
            classifier = TopicClassifier(self.settings.project_root)
            links = classifier.links_for(instrument_key, min_relevance)
            hashtags = ()
        else:
            hashtags = self.mapping.hashtags_for(instrument_key)
        sync_result = await self.synchronizer.ensure_range(query_start, window_end)
        reasons = {}
        relevance = {}
        if classifier is not None:
            self.storage.ensure_topics(self.settings.channel_id, query_start, window_end, classifier)
            rows = self.storage.window_messages(self.settings.channel_id, query_start, window_end,
                                                topics=tuple(links))
            for row in rows:
                matched = classifier.relevance(json.loads(row["classification_json"]),
                                                instrument_key, min_relevance)
                relevance[row["message_id"]] = matched
                reasons[row["message_id"]] = [
                    f"{topic['tag']} ({topic['tier']}): {topic['reason']}"
                    for topic in matched["matched_topics"]
                ]
            truncated = False
        else:
            rows, truncated = self.storage.relevant_messages(
                self.settings.channel_id, hashtags, window_start, window_end, limit=None,
            )
            reasons = {
                row["message_id"]: [f"hashtag:{tag}" for tag in hashtags
                    if tag in {value.casefold() for value in json.loads(row["hashtags_json"])}]
                for row in rows
            }
        event_result = None
        major_summary = None
        review_pending = []
        if view == "major":
            result = await major_view([
                self.structured_message(row, reasons[row["message_id"]], relevance.get(row["message_id"]))
                for row in rows
            ], window_start, window_end, self.oil_major_judge)
            major_summary = {**result["major_summary"], "context_start": utc_iso(query_start)}
            major_summary["source"] = "single"
            truncated = not major_summary["complete"]
            review_pending = result["review_pending"]
            messages = result["messages"]
            if format == "text":
                messages = [f"[{m['ts']}] MAJOR: {m['new_information']} | {m['reason']} "
                            f"({m['credibility']}; {m['claim_status']}) {m['permalink']}" for m in messages]
        elif view == "events":
            event_result = build_events([
                self.structured_message(row, reasons[row["message_id"]], relevance.get(row["message_id"]))
                for row in rows
            ], min_materiality, instrument_key)
            messages = event_result.pop("events")
            if format == "text":
                messages = [f"[{event['first_seen']}] {event['materiality'].upper()} "
                            f"({event['message_count']} messages) "
                            + " | ".join(fact["text"] for fact in event["facts"])
                            for event in messages]
        elif format == "structured":
            messages = [
                self.structured_message(row, reasons[row["message_id"]], relevance.get(row["message_id"]))
                for row in rows
            ]
        else:
            messages = [
                f"[{parse_utc(row['message_datetime']).strftime('%d-%b-%y %H:%M')} UTC] "
                f"{clean_message_text(row['message'])}"
                for row in rows
            ]
        return {
            "instrument": instrument_key,
            "channel": self.settings.default_channel,
            "channel_id": self.settings.channel_id,
            "matching": self.settings.matching,
            "min_relevance": min_relevance if classifier else None,
            "rule_version": classifier.version if classifier else None,
            "start": utc_iso(window_start),
            "end": utc_iso(window_end),
            "days": days if start is None else None,
            "format": format,
            "view": view,
            "major_source": major_source if view == "major" else None,
            "min_materiality": min_materiality,
            "event_summary": event_result,
            "major_summary": major_summary,
            "review_pending": review_pending,
            "hashtags": list(hashtags),
            "count": len(messages),
            "truncated": truncated,
            "messages": messages,
            "sync": sync_result,
        }

    def get_asset_background(self, instrument: str, channel: str, start: str, end: str, as_of: str, version: str | None = None) -> dict:
        from worldview_create.background import get_asset_background

        if not channel:
            raise ValueError("channel must be an exact configured source key")
        instrument = normalize_instrument(instrument)
        from worldview_create import background_publication
        scopes = background_publication.MULTISOURCE_SCOPES.get(instrument)
        if channel == 'all' and scopes:
            if version not in (None, 'v4'):
                raise ValueError(f'{instrument} combined Background requires v4')
            index, _ = background_publication.read_index(self.settings.project_root)
            results = []
            for scope in scopes:
                selected = self.select_channel(scope[1])
                if selected.settings.channel_id != scope[2]:
                    raise ValueError(f'{instrument} configured source binding differs')
                result = background_publication.get_asset_background(*scope,start,end,as_of,
                    index=index,project=self.settings.project_root)
                selected._attach_background_duplicate_counts(result)
                results.append(result)
            return background_publication.combine_sources(results)
        selected = self.select_channel(channel)
        instrument = normalize_instrument(instrument)
        scope = (instrument, selected.settings.default_channel, selected.settings.channel_id)
        from worldview_create import background_publication
        if version == 'v4' or (version is None and scope in background_publication.PUBLISHED_SCOPES):
            index, _ = background_publication.read_index(selected.settings.project_root)
            resolved_version = version or background_publication.default_version(index, scope)
            if resolved_version == 'v4':
                result = background_publication.get_asset_background(
                    *scope, start, end, as_of, index=index, project=selected.settings.project_root)
                selected._attach_background_duplicate_counts(result)
                return result
            version = resolved_version
        return get_asset_background(
            selected.settings.database_path, *scope, selected.settings.channel_username,
            start, end, as_of, version)

    def _attach_background_duplicate_counts(self, result: dict) -> None:
        from contextlib import closing
        import sqlite3
        from .message_loader import _ready
        from .message_loader_query import count_duplicate_links

        messages = result["messages"]
        if not messages:
            return
        if result['message_filter'].get('deduplication_enabled') is False:
            result['duplicate_count_status'] = {'available':True,'applied':False,
                'reason':'Published source policy disables deduplication','as_of':result['as_of']}
            for message in messages:
                message['duplicate_count'] = 0
            return
        channel_id = self.settings.channel_id
        message_ids = [int(message["source_id"].split(":")[-1]) for message in messages]
        cutoff = result["as_of"]
        try:
            database = self.settings.database_path.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(database, uri=True)) as connection:
                connection.row_factory = sqlite3.Row
                connection.execute("BEGIN")
                identity = _ready(connection, channel_id, result["start"], cutoff)
                if any(result["message_filter"].get(key) != value for key, value in identity.items()):
                    raise ValueError("Current filter build differs from the published Background build")
                if connection.execute(
                    "SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? LIMIT 1",
                    (channel_id,),
                ).fetchone():
                    raise ValueError("Message filtering pending")
                counts = count_duplicate_links(
                    connection, channel_id, identity, message_ids, as_of=cutoff, inclusive=False,
                )
        except (sqlite3.Error, ValueError) as exc:
            result["duplicate_count_status"] = {"available": False, "reason": str(exc), "as_of": cutoff}
            for message in messages:
                message["duplicate_count"] = None
        else:
            result["duplicate_count_status"] = {"available": True, "as_of": cutoff}
            for message, message_id in zip(messages, message_ids):
                message["duplicate_count"] = counts.get(message_id, 0)

    def select_channel(self, channel: str | None):
        key = channel or self.settings.default_channel
        if key == self.settings.default_channel:
            return self
        if key not in self.channel_services:
            raise ValueError(f"unknown channel: {key}")
        return self.channel_services[key]

    def get_message_by_id(self, source: str, message_id: int, normalized: bool = False) -> dict:
        if type(normalized) is not bool:
            raise ValueError('normalized must be a boolean')
        if not isinstance(source, str) or not source:
            raise ValueError("source must be an exact configured source key; use list_channels")
        if type(message_id) is not int or not 0 < message_id < 2**63:
            raise ValueError("message_id must be a positive signed 64-bit integer")
        selected = self.select_channel(source)
        row = selected.storage.message_by_id(selected.settings.channel_id, message_id)
        message = None
        if row is not None:
            message = {
                "source": source,
                "source_id": row["message_id"],
                "channel_id": selected.settings.channel_id,
                "publication_time": utc_iso(parse_utc(row["message_datetime"])),
                "text": row["message"],
                "permalink": f"https://t.me/{selected.settings.channel_username}/{row['message_id']}",
                "hashtags": list(json.loads(row["hashtags_json"])),
                "urls": list(json.loads(row["urls_json"])),
                "views_count": row["views_count"],
            }
        if normalized and message is not None:
            read_normalized = self._normalization_reader().read_normalized
            message.update(read_normalized(selected.storage.database_path, selected.settings.channel_id, [row])[message_id])
        return {"found": message is not None, "source": source, "message_id": message_id,
                "message": message, "timezone": "UTC", "telegram_fetches": 0, "new_model_calls": 0}

    def list_channels(self) -> dict:
        services = self.channel_services or {self.settings.default_channel: self}
        return {"default_channel": self.settings.default_channel, "channels": [
            {"channel": key, "channel_id": service.settings.channel_id,
             "title": service.settings.channel_title,
             "username": service.settings.channel_username,
             "history_start": service.settings.history_start,
             "matching": service.settings.matching}
            for key, service in services.items()
        ]}

    def structured_message(self, row, reasons: list[str], relevance: dict | None = None) -> dict:
        result = {
            "id": f"{self.settings.channel_id}:{row['message_id']}",
            "ts": utc_iso(parse_utc(row["message_datetime"])),
            "text": clean_message_text(row["message"], remove_hashtags=True),
            "raw_text": row["message"],
            "hashtags": list(json.loads(row["hashtags_json"])),
            "channel": self.settings.default_channel,
            "channel_id": self.settings.channel_id,
            "permalink": f"https://t.me/{self.settings.channel_username}/{row['message_id']}",
            "urls": list(json.loads(row["urls_json"])),
            "match_reasons": reasons,
        }
        if self.settings.matching == "text" and "classification_json" in row.keys() and row["classification_json"]:
            result.update(json.loads(row["classification_json"]))
            if relevance is not None:
                result["relevance"] = relevance
        return result

    def list_topics(self, instrument: str | None = None) -> dict:
        return TopicClassifier(self.settings.project_root).describe(
            normalize_instrument(instrument) if instrument is not None else None)

    async def search_messages(self, channel: str | None = None, query: str = "",
                              start: str | None = None, end: str | None = None,
                              days: int = 5, limit: int = 50,
                              cursor: str | None = None, filtered: bool = False,
                              as_of: str | None = None, normalized: bool = False,
                              search_mode: str = 'original') -> dict:
        return await self._query_messages(channel, query, start, end, days, limit, cursor, 50, filtered, as_of, normalized, search_mode)

    async def get_messages(self, channel: str, start: str | None = None,
                           end: str | None = None, limit: int = 1000,
                           cursor: str | None = None, filtered: bool = False,
                           as_of: str | None = None, normalized: bool = False) -> dict:
        if not isinstance(channel, str) or not channel:
            raise ValueError("channel must be an exact configured source key; use list_channels")
        if not cursor and (not start or not end):
            raise ValueError("start and end are required for the first page")
        return await self._query_messages(channel, "", start, end, 5, limit, cursor, 1000, filtered, as_of, normalized)

    async def _query_messages(self, channel: str | None, query: str,
                              start: str | None, end: str | None, days: int,
                              limit: int, cursor: str | None, max_limit: int, filtered: bool = False,
                              as_of: str | None = None, normalized: bool = False,
                              search_mode: str = 'original') -> dict:
        selected = self.select_channel(channel)
        if selected is not self:
            return await selected._query_messages(None, query, start, end, days, limit, cursor, max_limit, filtered, as_of, normalized, search_mode)
        if type(filtered)is not bool:raise ValueError('filtered must be a boolean')
        if type(normalized) is not bool:
            raise ValueError('normalized must be a boolean')
        if normalized and not filtered:
            raise ValueError('normalized=true requires filtered=true; normalized storage covers eligible messages')
        if search_mode not in ('original', 'normalized'):
            raise ValueError('search_mode must be original or normalized')
        if search_mode == 'normalized' and not filtered:
            raise ValueError('search_mode=normalized requires filtered=true')
        if as_of is not None:
            if not filtered:
                raise ValueError("as_of requires filtered=true")
            if not isinstance(as_of, str) or not as_of.strip():
                raise ValueError("as_of must be an ISO-8601 timestamp")
            as_of = utc_iso(parse_datetime(as_of))
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= max_limit:
            raise ValueError(f"limit must be an integer between 1 and {max_limit}")
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650:
            raise ValueError("days must be an integer between 1 and 3650")
        before = None
        if cursor:
            try:
                token = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
                if token["channel"] != self.settings.default_channel or token["query"] != query:
                    raise ValueError()
                if type(token.get('filtered',False))is not bool or token.get('filtered',False)!=filtered:
                    raise ValueError()
                if type(token.get('normalized', False)) is not bool or token.get('normalized', False) != normalized:
                    raise ValueError()
                if token.get('search_mode', 'original') != search_mode:
                    raise ValueError()
                if search_mode == 'normalized':
                    matcher_version = self._normalization_matcher_version()
                    if token.get('matcher_version') != matcher_version:
                        raise ValueError()
                if normalized or search_mode == 'normalized':
                    normalizer_identity = self._normalization_reader().normalizer_identity
                    if token.get('normalizer_id') != normalizer_identity() or token.get('limit') != limit:
                        raise ValueError()
                if filtered:
                    binding=token.get('message_filter')
                    if (not isinstance(binding,dict)or any(not isinstance(binding.get(k),str)for k in ('policy_hash','build_id','result_sha256'))
                            or type(binding.get('limit'))is not int):raise ValueError()
                    cursor_cutoff = token.get("as_of")
                    if cursor_cutoff is not None and (
                        not isinstance(cursor_cutoff, str)
                        or not cursor_cutoff
                        or utc_iso(parse_datetime(cursor_cutoff)) != cursor_cutoff
                    ):
                        raise ValueError()
                    if as_of is not None and as_of != cursor_cutoff:
                        raise ValueError()
                    as_of = cursor_cutoff
                if start is not None and utc_iso(parse_datetime(start)) != token["start"]:
                    raise ValueError()
                if end is not None and utc_iso(parse_datetime(end)) != token["end"]:
                    raise ValueError()
                start, end = token["start"], token["end"]
                before = (utc_iso(parse_datetime(token["before"][0])), int(token["before"][1]))
            except (ValueError, KeyError, TypeError, UnicodeError, IndexError) as exc:
                raise ValueError("invalid cursor or cursor does not match search") from exc
        window_end = parse_datetime(end)
        window_start = parse_datetime(start) if start else window_end - timedelta(days=days)
        if window_start > window_end:
            raise ValueError("start must not be later than end")
        sync = await self.synchronizer.ensure_range(window_start, window_end)
        if self.settings.matching == "text":
            self.storage.ensure_topics(self.settings.channel_id, window_start, window_end,
                                       TopicClassifier(self.settings.project_root))
        filter_metadata=None
        if filtered:
            query_messages = self._normalization_reader().query_messages
            result=await asyncio.to_thread(query_messages,self.settings.database_path,
                channel_id=self.settings.channel_id,start=utc_iso(window_start),end=utc_iso(window_end),
                query=query,limit=limit,before=before,expected_filter=token['message_filter']if cursor else None,
                as_of=as_of,normalized=normalized,search_mode=search_mode,
                **({'source_name':self.settings.default_channel} if search_mode == 'normalized' else {}))
            rows=result['rows'];total_matches=result['total_matches'];has_more=result['has_more']
            filter_metadata=result['message_filter']
        else:
            rows = self.storage.window_messages(self.settings.channel_id, window_start, window_end,
                                                query, limit + 1, before)
            total_matches = self.storage.count_window_messages(
                self.settings.channel_id, window_start, window_end, query)
            has_more = len(rows) > limit
            rows = rows[:limit]
        next_cursor = None
        normalized_records = None
        if normalized:
            normalized_records = result['normalized_records']
        if has_more:
            token = {"channel": self.settings.default_channel, "query": query,
                     "start": utc_iso(window_start), "end": utc_iso(window_end),
                     "before": [rows[-1]["message_datetime"], rows[-1]["message_id"]]}
            token['filtered']=filtered
            if normalized or search_mode == 'normalized':
                normalizer_identity = self._normalization_reader().normalizer_identity
                token.update(normalized=normalized, normalizer_id=normalizer_identity(), limit=limit)
            if search_mode != 'original':
                token['search_mode'] = search_mode
                token['matcher_version'] = filter_metadata['matcher_version']
            if filtered:
                token['message_filter']={k:filter_metadata[k]for k in ('policy_hash','build_id','result_sha256')}|{'limit':limit}
                token['as_of'] = as_of
            next_cursor = base64.urlsafe_b64encode(json.dumps(token).encode()).decode()
        response={"channel": self.settings.default_channel, "channel_id": self.settings.channel_id,
                "query": query, "start": utc_iso(window_start), "end": utc_iso(window_end),
                "count": len(rows), "total_matches": total_matches,
                "has_more": has_more, "next_cursor": next_cursor,
                "truncated": has_more, "sync": sync,
                "filtered":filtered,
                "messages": [self.structured_message(row, ["text search"] if query else []) for row in rows]}
        if filtered:
            response['message_filter'] = filter_metadata
            for message, row in zip(response['messages'], rows):
                message['duplicate_count'] = result['duplicate_counts'].get(row['message_id'], 0)
        if normalized_records is not None:
            response.update(normalized=True, normalizer_id=result['normalizer_id'])
            for message, row in zip(response['messages'], rows):
                message.update(normalized_records[row['message_id']])
        if search_mode != 'original':
            response['search_mode'] = search_mode
        return response
