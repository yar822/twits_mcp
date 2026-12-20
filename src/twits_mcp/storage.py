from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from .hashtags import normalize_hashtag
from .models import ChannelMessage
from .relevance import TopicClassifier, text_hash


AUDIT_FIELDS = (
    "channel_id",
    "last_message_id",
    "last_message_datetime",
    "messages_requested",
    "status",
    "input_timestamp",
)
_AUDIT_LOCK = Lock()


class MessageStorage:
    def __init__(self, database_path: Path):
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    message_datetime TEXT NOT NULL,
                    message TEXT NOT NULL,
                    views_count INTEGER NOT NULL,
                    hashtags_json TEXT NOT NULL,
                    PRIMARY KEY (channel_id, message_id)
                );
                CREATE INDEX IF NOT EXISTS messages_channel_datetime
                    ON messages(channel_id, message_datetime DESC);

                CREATE TABLE IF NOT EXISTS message_hashtags (
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    hashtag TEXT NOT NULL,
                    PRIMARY KEY (channel_id, message_id, hashtag),
                    FOREIGN KEY (channel_id, message_id)
                        REFERENCES messages(channel_id, message_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS hashtags_lookup
                    ON message_hashtags(channel_id, hashtag, message_id);

                CREATE TABLE IF NOT EXISTS message_classifications (
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    fingerprint TEXT NOT NULL,
                    input_hash TEXT NOT NULL,
                    classification_json TEXT NOT NULL,
                    PRIMARY KEY(channel_id, message_id),
                    FOREIGN KEY(channel_id, message_id)
                        REFERENCES messages(channel_id, message_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS message_topic_tags (
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    topic TEXT NOT NULL,
                    PRIMARY KEY(channel_id, message_id, topic),
                    FOREIGN KEY(channel_id, message_id)
                        REFERENCES message_classifications(channel_id, message_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS topics_lookup
                    ON message_topic_tags(channel_id, topic, message_id);

                CREATE TABLE IF NOT EXISTS sync_coverage_ranges (
                    channel_id INTEGER NOT NULL,
                    covered_from TEXT NOT NULL,
                    covered_to TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (channel_id, covered_from, covered_to)
                );
                """
            )

            columns = {row[1] for row in connection.execute("PRAGMA table_info(messages)")}
            if "urls_json" not in columns:
                connection.execute("ALTER TABLE messages ADD COLUMN urls_json TEXT NOT NULL DEFAULT '[]'")

            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='message_filters_current'"
            ).fetchone():
                connection.execute("""
                    CREATE INDEX IF NOT EXISTS message_filter_duplicate_count
                    ON message_filters_current(channel_id, duplicate_of_message_id, policy_hash, build_id)
                    WHERE duplicate_decision = 'skip'
                """)

    def upsert_messages(self, messages: list[ChannelMessage]) -> None:
        if not messages:
            return
        with self._connect() as connection:
            for item in messages:
                connection.execute(
                    """
                    INSERT INTO messages (
                        channel_id, message_id, message_datetime, message,
                        views_count, hashtags_json, urls_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(channel_id, message_id) DO UPDATE SET
                        message_datetime=excluded.message_datetime,
                        message=excluded.message,
                        views_count=excluded.views_count,
                        hashtags_json=excluded.hashtags_json,
                        urls_json=excluded.urls_json
                    """,
                    (
                        item.channel_id,
                        item.message_id,
                        utc_iso(item.message_datetime),
                        item.text,
                        item.views_count,
                        json.dumps(item.hashtags, ensure_ascii=False),
                        json.dumps(item.urls, ensure_ascii=False),
                    ),
                )
                connection.execute(
                    "DELETE FROM message_hashtags WHERE channel_id=? AND message_id=?",
                    (item.channel_id, item.message_id),
                )
                connection.executemany(
                    "INSERT INTO message_hashtags(channel_id, message_id, hashtag) VALUES (?, ?, ?)",
                    [
                        (item.channel_id, item.message_id, normalize_hashtag(tag))
                        for tag in item.hashtags
                    ],
                )

    def coverage(self, channel_id: int) -> tuple[datetime, datetime] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT MIN(covered_from) AS covered_from,
                          MAX(covered_to) AS covered_to
                   FROM sync_coverage_ranges WHERE channel_id=?""",
                (channel_id,),
            ).fetchone()
        if row is None or row["covered_from"] is None:
            return None
        return parse_utc(row["covered_from"]), parse_utc(row["covered_to"])

    def duplicate_download_fence(self, channel_id: int, start: datetime,
                                 end: datetime, status: str) -> None:
        from .duplicate_filter_incremental_v1 import download_fence
        download_fence(self.database_path, channel_id, utc_iso(start), utc_iso(end), status)

    def process_duplicate_pending(self, channel_id: int) -> dict:
        from .duplicate_filter_incremental_v1 import drain, release_covered_fences
        release_covered_fences(self.database_path, channel_id, self.missing_ranges)
        from .message_filter_pipeline_v1 import enabled, drain as combined_drain
        with self._connect() as connection:
            combined = enabled(connection)
            from .markettwits_filter_pipeline_v1 import CHANNEL, installed
            content_only = combined and channel_id == CHANNEL and installed(connection)
        if content_only:
            from .markettwits_filter_pipeline_v1 import drain as content_drain
            return content_drain(self.database_path)
        if combined:
            return combined_drain(self.database_path, channel_id)
        return drain(self.database_path, channel_id)

    def missing_ranges(
        self, channel_id: int, start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT covered_from, covered_to
                   FROM sync_coverage_ranges
                   WHERE channel_id=? AND covered_to>=? AND covered_from<=?
                   ORDER BY covered_from""",
                (channel_id, utc_iso(start), utc_iso(end)),
            ).fetchall()
        if start == end:
            return [] if rows else [(start, end)]
        missing: list[tuple[datetime, datetime]] = []
        cursor = start
        for row in rows:
            covered_from = parse_utc(row["covered_from"])
            covered_to = parse_utc(row["covered_to"])
            if covered_from > cursor:
                missing.append((cursor, min(covered_from, end)))
            cursor = max(cursor, covered_to)
            if cursor >= end:
                break
        if cursor < end:
            missing.append((cursor, end))
        return missing

    def extend_coverage(self, channel_id: int, start: datetime, end: datetime) -> None:
        now = utc_iso(datetime.now(timezone.utc))
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT covered_from, covered_to FROM sync_coverage_ranges
                   WHERE channel_id=? ORDER BY covered_from""",
                (channel_id,),
            ).fetchall()
            ranges = [(parse_utc(row[0]), parse_utc(row[1])) for row in rows]
            ranges.append((start, end))
            merged: list[tuple[datetime, datetime]] = []
            for range_start, range_end in sorted(ranges):
                if merged and range_start <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], range_end))
                else:
                    merged.append((range_start, range_end))
            connection.execute(
                "DELETE FROM sync_coverage_ranges WHERE channel_id=?", (channel_id,)
            )
            connection.executemany(
                """INSERT INTO sync_coverage_ranges(
                       channel_id, covered_from, covered_to, updated_at
                   ) VALUES (?, ?, ?, ?)""",
                [
                    (channel_id, utc_iso(range_start), utc_iso(range_end), now)
                    for range_start, range_end in merged
                ],
            )

    def message_by_id(self, channel_id: int, message_id: int) -> sqlite3.Row | None:
        """Exact archived source/ID lookup with a read-only SQLite connection."""
        if type(message_id) is not int or not 0 < message_id < 2**63:
            raise ValueError("message_id must be a positive signed 64-bit integer")
        with sqlite3.connect(self.database_path.resolve().as_uri()+"?mode=ro", uri=True) as connection:
            connection.row_factory = sqlite3.Row
            return connection.execute(
                "SELECT message_id, message_datetime, message, views_count, hashtags_json, urls_json "
                "FROM messages WHERE channel_id=? AND message_id=?",
                (channel_id, message_id),
            ).fetchone()

    def newest_message(self, channel_id: int) -> tuple[int | None, datetime | None]:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT message_id, message_datetime FROM messages
                WHERE channel_id=? ORDER BY message_datetime DESC, message_id DESC LIMIT 1""",
                (channel_id,),
            ).fetchone()
        if row is None:
            return None, None
        return int(row["message_id"]), parse_utc(row["message_datetime"])

    def relevant_messages(
        self,
        channel_id: int,
        hashtags: tuple[str, ...],
        start: datetime,
        end: datetime,
        limit: int | None,
    ) -> tuple[list[sqlite3.Row], bool]:
        placeholders = ",".join("?" for _ in hashtags)
        parameters = [channel_id, utc_iso(start), utc_iso(end), *hashtags]
        sql = f"""
            SELECT DISTINCT m.message_datetime, m.message, m.message_id, m.hashtags_json, m.urls_json
            FROM messages AS m
            JOIN message_hashtags AS h
              ON h.channel_id=m.channel_id AND h.message_id=m.message_id
            WHERE m.channel_id=?
              AND m.message_datetime>=? AND m.message_datetime<=?
              AND h.hashtag IN ({placeholders})
            ORDER BY m.message_datetime DESC, m.message_id DESC
        """
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(limit + 1)
        with self._connect() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        if limit is None:
            return rows, False
        return rows[:limit], len(rows) > limit


    def count_window_messages(self, channel_id: int, start: datetime, end: datetime,
                              query: str = "") -> int:
        """Count all raw-text matches in the window, independently of pagination."""
        sql = """SELECT COUNT(*) FROM messages
                 WHERE channel_id=? AND message_datetime>=? AND message_datetime<=?"""
        params = [channel_id, utc_iso(start), utc_iso(end)]
        if query:
            sql += " AND instr(casefold(message), ?) > 0"
            params.append(query.casefold())
        with self._connect() as connection:
            connection.create_function("casefold", 1, lambda value: value.casefold())
            return int(connection.execute(sql, params).fetchone()[0])

    def window_messages(self, channel_id: int, start: datetime, end: datetime,
                        query: str = "", limit: int | None = None,
                        before: tuple[str, int] | None = None,
                        topics: tuple[str, ...] | None = None) -> list[sqlite3.Row]:
        sql = """SELECT m.message_datetime, m.message, m.message_id, m.hashtags_json,
                        m.urls_json, c.classification_json
                 FROM messages m LEFT JOIN message_classifications c
                   ON c.channel_id=m.channel_id AND c.message_id=m.message_id
                 WHERE m.channel_id=? AND m.message_datetime>=?
                 AND m.message_datetime<=?"""
        params = [channel_id, utc_iso(start), utc_iso(end)]
        if topics is not None:
            if not topics:
                return []
            sql += f""" AND EXISTS (SELECT 1 FROM message_topic_tags t
                WHERE t.channel_id=m.channel_id AND t.message_id=m.message_id
                AND t.topic IN ({','.join('?' for _ in topics)}))"""
            params.extend(topics)
        if query:
            # Literal, Unicode-aware substring matching, without LIKE wildcards.
            sql += " AND instr(casefold(message), ?) > 0"
            params.append(query.casefold())
        if before:
            sql += " AND (m.message_datetime < ? OR (m.message_datetime = ? AND m.message_id < ?))"
            params.extend([before[0], before[0], before[1]])
        sql += " ORDER BY m.message_datetime DESC, m.message_id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._connect() as connection:
            connection.create_function("casefold", 1, lambda value: value.casefold())
            return connection.execute(sql, params).fetchall()

    def ensure_topics(self, channel_id: int, start: datetime, end: datetime,
                      classifier: TopicClassifier) -> int:
        """Classify only new/edited messages or messages using an older rule set.

        Hash checks also detect edits written by an older running service.
        A transaction keeps cached metadata and indexed tags consistent.
        """
        with self._connect() as connection:
            connection.create_function("text_hash", 1, text_hash)
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute("""
                SELECT m.message_id, m.message FROM messages m
                LEFT JOIN message_classifications c
                  ON c.channel_id=m.channel_id AND c.message_id=m.message_id
                WHERE m.channel_id=? AND m.message_datetime>=? AND m.message_datetime<=?
                  AND (c.fingerprint IS NULL OR c.fingerprint<>? OR c.input_hash<>text_hash(m.message))
                """, (channel_id, utc_iso(start), utc_iso(end), classifier.fingerprint)).fetchall()
            for row in rows:
                result = classifier.classify(row["message"])
                connection.execute("""INSERT INTO message_classifications VALUES (?,?,?,?,?)
                    ON CONFLICT(channel_id,message_id) DO UPDATE SET
                    fingerprint=excluded.fingerprint, input_hash=excluded.input_hash,
                    classification_json=excluded.classification_json""",
                    (channel_id, row["message_id"], classifier.fingerprint, text_hash(row["message"]),
                     json.dumps(result, ensure_ascii=False)))
                connection.execute("DELETE FROM message_topic_tags WHERE channel_id=? AND message_id=?",
                                   (channel_id, row["message_id"]))
                connection.executemany("INSERT INTO message_topic_tags VALUES (?,?,?)",
                                       [(channel_id, row["message_id"], tag) for tag in result["topic_tags"]])
            return len(rows)


class DownloadAuditLog:
    def __init__(self, path: Path):
        self.path = path

    def record(
        self,
        channel_id: int,
        last_message_id: int | None,
        last_message_datetime: datetime | None,
        messages_requested: int,
        status: str,
    ) -> None:
        row = {
            "channel_id": channel_id,
            "last_message_id": last_message_id if last_message_id is not None else "",
            "last_message_datetime": (
                utc_iso(last_message_datetime) if last_message_datetime else ""
            ),
            "messages_requested": messages_requested,
            "status": status,
            "input_timestamp": utc_iso(datetime.now(timezone.utc)),
        }
        with _AUDIT_LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_header = not self.path.exists() or self.path.stat().st_size == 0
            with self.path.open("a", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=AUDIT_FIELDS)
                if write_header:
                    writer.writeheader()
                writer.writerow(row)


def utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
