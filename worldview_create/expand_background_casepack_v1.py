"""Extend an existing Background casepack with one explicit original-text route."""
import argparse
from pathlib import Path
import re

from twits_mcp.message_reader import load_messages
from twits_mcp.workflow_settings import digest, encoded, read

from .evidence_candidates_v3_2 import instant


def expand(*, database, profile, parent, start, end_exclusive):
    """Keep the parent cohort and add eligible originals in the expansion window."""
    route, = (group for group in profile["candidate_groups"]
              if group["name"] == profile["expansion_route"])
    matcher = re.compile(route["pattern"], re.I)
    if matcher.search(""):
        raise ValueError("Expansion route must require nonempty text")
    loaded = load_messages(database, channel_id=profile["channel_id"],
                           source_name=profile["channel"], start=start,
                           end_exclusive=end_exclusive, normalized=False)
    by_id = {row["source_id"]: row for row in parent}
    if len(by_id) != len(parent):
        raise ValueError("Parent casepack contains duplicate source IDs")
    begin, finish = instant(start), instant(end_exclusive)
    eligible = {row["source_id"]: row for row in loaded["messages"]}
    for row in parent:
        if not row["source_id"].startswith(profile["channel"] + ":"):
            raise ValueError("Parent casepack contains a different source")
        if begin <= instant(row["publication_time"]) < finish:
            original = eligible.get(row["source_id"])
            if (original is None or original["source_text_sha256"] != row["source_text_sha256"]
                    or instant(original["publication_time"]) != instant(row["publication_time"])):
                raise ValueError("Parent original changed or is no longer eligible in the expansion window")
    additions = [row for row in loaded["messages"]
                 if row["source_id"] not in by_id and matcher.search(row["text"])]
    combined = sorted([*parent, *additions],
                      key=lambda row: (instant(row["publication_time"]), row["source_id"]))
    provenance = {key: value for key, value in loaded["provenance"].items() if key != "messages"}
    return combined, additions, provenance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("database", "profile", "parent", "output-dir"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end-exclusive", required=True)
    args = parser.parse_args()
    parent, profile = read(args.parent), read(args.profile)
    combined, additions, provenance = expand(
        database=args.database, profile=profile, parent=parent,
        start=args.start, end_exclusive=args.end_exclusive)
    casepack = encoded(combined)
    summary = {
        "profile_version": profile["version"],
        "profile_sha256": digest(args.profile.read_bytes()),
        "parent_sha256": digest(args.parent.read_bytes()),
        "casepack_sha256": digest(casepack),
        "parent_count": len(parent),
        "candidate_count": len(combined),
        "added_ids": [row["source_id"] for row in additions],
        "filter_provenance": provenance,
        "new_model_calls": 0,
    }
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / "frozen_selection_originals_v2.json").write_bytes(casepack)
    (args.output_dir / "summary.json").write_bytes(encoded(summary))


if __name__ == "__main__":
    main()
