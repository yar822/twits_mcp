from __future__ import annotations

import argparse
import json

from .config import load_settings
from .relevance import TopicClassifier
from .storage import MessageStorage, utc_iso
from .sync import parse_datetime


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify locally stored messages without contacting Telegram")
    parser.add_argument("--channel", default="marketfeed")
    parser.add_argument("--start", help="Inclusive UTC start; defaults to channel history_start")
    parser.add_argument("--end", help="Inclusive UTC end; defaults to now")
    args = parser.parse_args()
    settings = load_settings().for_channel(args.channel)
    if settings.matching != "text":
        parser.error("topic classification is only enabled for text-matching channels")
    start = parse_datetime(args.start or settings.history_start)
    end = parse_datetime(args.end)
    if start > end:
        parser.error("start must not be later than end")
    classifier = TopicClassifier(settings.project_root)
    storage = MessageStorage(settings.database_path)
    count = storage.ensure_topics(settings.channel_id, start, end, classifier)
    print(json.dumps({"channel": args.channel, "start": utc_iso(start), "end": utc_iso(end),
                      "reclassified": count, "rule_version": classifier.version,
                      "classification_id": classifier.fingerprint}))


if __name__ == "__main__":
    main()
