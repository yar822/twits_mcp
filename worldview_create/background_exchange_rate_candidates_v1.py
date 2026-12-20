"""Prepare source-separated exchange-rate Background candidates without inference."""
import argparse
from collections import Counter
from datetime import datetime
from pathlib import Path
import re

from twits_mcp.message_reader import load_messages
from twits_mcp.workflow_settings import digest, encoded, read


def near(left, right, text, distance):
    return any(max(a.start() - b.end(), b.start() - a.end()) <= distance
               for a in left.finditer(text) for b in right.finditer(text))


class CandidateRules:
    def __init__(self, profile):
        self.base, self.expanded, self.additional = (
            {name: re.compile(value, re.I) for name, value in profile[group].items()}
            for group in ("baseline", "expanded", "additional"))
        self.clauses = re.compile(profile["clause_pattern"], re.I)
        self.baseline_prefilter = re.compile(profile["baseline_prefilter"], re.I)
        self.prefilter = re.compile(profile["prefilter"], re.I)

    def classify(self, text):
        if not self.prefilter.search(text):
            return None
        b, e, a = self.base, self.expanded, self.additional
        clauses = self.clauses.split(text)
        if self.baseline_prefilter.search(text):
            if any(near(b[key], b["move"], clause, 100)
                   for clause in clauses for key in ("pair", "pair_quote")):
                return "direct_pair_move"
            for clause in clauses:
                if near(b["ruble"], b["move"], clause, 55):
                    if b["dollar_context"].search(clause) or b["dollar"].search(clause):
                        return "contextual_pair_move"
                    if any(near(b["dollar_context"], b["ruble"], other, 100) for other in clauses):
                        return "contextual_pair_move"
        driver = bool(e["driver"].search(text) and e["event"].search(text))
        pair = any(b[key].search(text) for key in ("pair", "pair_quote", "dollar_context")) or e["quote"].search(text)
        expanded_move = any(
            near(e["ruble"], b["move"], clause, 65) or near(e["ruble"], e["move"], clause, 65)
            or near(b["pair"], e["move"], clause, 75) or near(e["quote"], b["move"], clause, 85)
            or near(e["quote"], e["level"], clause, 85)
            for clause in clauses)
        if pair and expanded_move:
            return "expanded_pair_with_driver_cue" if driver else "expanded_pair_move"
        for clause in clauses:
            if near(a["pair"], a["move"], clause, 85) or near(a["pair"], b["move"], clause, 85):
                return "additional_pair_wording"
            if any(near(b[key], a["move"], clause, 85) for key in ("pair", "pair_quote")):
                return "additional_pair_wording"
        if driver and expanded_move:
            return "ruble_context_review"
        return None


def monthly_bounds(start, end):
    left = start
    while left < end:
        day = datetime.fromisoformat(left).date()
        year, month = divmod(day.year * 12 + day.month, 12)
        boundary = f"{year:04d}-{month + 1:02d}-01T00:00:00Z"
        right = min(end, boundary)
        yield left, right
        left = right


def prepare(profile_path, output):
    raw = profile_path.read_bytes()
    profile = read(profile_path)
    rules = CandidateRules(profile)
    artifacts = {}
    for source, binding in profile["sources"].items():
        candidates, review, windows = [], [], []
        counts = Counter()
        for left, right in monthly_bounds(profile["start_utc"], binding["end_exclusive_utc"]):
            data = load_messages(Path(binding["archive_path"]), channel_id=binding["channel_id"],
                source_name=source, start=left, end_exclusive=right, normalized=False)
            provenance = data["provenance"]
            windows.append({key: provenance[key] for key in ("start_utc", "end_exclusive_utc",
                "policy_hash", "build_id", "inventory_sha256", "loader_version", "loader_sha256",
                "reader_version", "reader_sha256", "counts")})
            for row in data["messages"]:
                route = rules.classify(row["text"])
                if route:
                    row = {**row, "retrieval_route": route}
                    counts[route] += 1
                    (review if route == "ruble_context_review" else candidates).append(row)
        artifacts[source] = (candidates, review, dict(counts), windows)
    output.mkdir(parents=True, exist_ok=False)
    summary = {"version": profile["version"], "profile_sha256": digest(raw), "sources": {},
               "new_model_calls": 0}
    for source, (candidates, review, counts, windows) in artifacts.items():
        files = {}
        for label, rows in (("candidates", candidates), ("ruble_review", review)):
            path = output / f"{source}_{label}.json"
            content = encoded(rows)
            path.write_bytes(content)
            files[path.name] = digest(content)
        summary["sources"][source] = {"candidate_count": len(candidates), "ruble_review_count": len(review),
                                      "routes": counts, "windows": windows, "files": files}
    (output / "summary.json").write_bytes(encoded(summary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.profile, args.output)
