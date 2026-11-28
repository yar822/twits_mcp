"""Offline story review over an immutable Gold Judge publication."""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import unicodedata

from .judged_messages import PROJECT, PUBLICATION, digest, instant, local, read_snapshot
from .judged_datasets_v2 import registry, resolve

VERSION = 'gold-story-review-v1'
MATERIAL = {'first_report', 'material_update', 'confirmation', 'contradiction', 'resolution'}
REVIEWABLE = MATERIAL | {'recap_with_detail'}
ROLES = REVIEWABLE | {'repeat', 'related_fact'}


def read_json(path):
    return json.loads(path.read_bytes())


def headline(row):
    return {key: row[key] for key in (
        'source_id', 'text', 'publication_time', 'judge_version', 'strength', 'direction')}


def normalized_text(value):
    text = unicodedata.normalize('NFKC', value).casefold().strip()
    return ' '.join(re.sub(r'\s*(?:\.{3}|…)+\s*$', '', text).split())


def discover_links(rows, reviewed_ids):
    """Group exact repeats and shortlist near matches for human review."""
    ordered = sorted(rows, key=lambda row: (instant(row['publication_time']), row['source_id']))
    anchors = {}
    groups = defaultdict(list)
    suggestions = []
    terms_by_id = {}
    by_term = defaultdict(list)
    for row in ordered:
        sid = row['source_id']
        now = instant(row['publication_time'])
        text = normalized_text(row['text'])
        terms = set(re.findall(r'\b\w+\b', text))
        anchor = anchors.get(text)
        if (sid not in reviewed_ids and anchor is not None
                and timedelta(0) < now - instant(anchor['publication_time']) <= timedelta(days=30)):
            if anchor['source_id'] not in reviewed_ids:
                groups[anchor['source_id']].append(row)
                continue
        if anchor is None or now - instant(anchor['publication_time']) > timedelta(days=30):
            anchors[text] = row
        if row['kind'] != 'driver_information' or len(terms) < 8:
            continue
        if row['strength'] in {'high', 'medium', 'low'} and sid not in reviewed_ids:
            matches = Counter(
                prior for term in sorted(terms, key=lambda word: (len(by_term[word]), word))[:8]
                for prior in by_term[term][-120:]
            )
            best = None
            for prior_id, shared in matches.most_common(25):
                prior, prior_terms = terms_by_id[prior_id]
                if shared < 2 or not timedelta(0) < now - instant(prior['publication_time']) <= timedelta(days=30):
                    continue
                overlap = len(terms & prior_terms) / len(terms | prior_terms)
                if overlap < .55:
                    continue
                prior_text = normalized_text(prior['text'])
                score = SequenceMatcher(None, prior_text, text, autojunk=False).ratio()
                if prior_text != text and score >= .78 and (best is None or score > best[0]):
                    best = (score, prior)
            if best:
                suggestions.append(dict(current=headline(row), earlier=headline(best[1]),
                                        similarity=round(best[0], 4), status='needs_link_review'))
        terms_by_id[sid] = (row, terms)
        for term in terms:
            by_term[term].append(sid)
    rows_by_id = {row['source_id']: row for row in ordered}
    exact = {}
    for anchor_id, repeats in groups.items():
        if any(row['strength'] in {'high', 'medium', 'low'}
               for row in [rows_by_id[anchor_id], *repeats]):
            exact[f'exact_repeat_{anchor_id}'] = [
                dict(source_id=row['source_id'], published_at=row['publication_time'],
                     update_type='first_report' if index == 0 else 'repeat',
                     fact='First saved identical wording in this window.' if index == 0 else
                          'Identical normalized headline text.')
                for index, row in enumerate([rows_by_id[anchor_id], *repeats])
            ]
    return exact, suggestions


def build(*, dataset_id, links, stories, output, decisions=None, scan_dataset=False,
          strengths=None, project=PROJECT):
    project = Path(project).resolve()
    reg = registry(read_json(project / PUBLICATION), project)
    binding, error = resolve(reg, 'gold', None, dataset_id)
    if error:
        raise ValueError(error)
    _, _, entry = binding
    path = local(project, entry['manifest_path'])
    manifest = read_json(path)
    messages = local(project, manifest['messages_path'])
    stat = lambda file: (file.stat().st_mtime_ns, file.stat().st_size)
    manifest, rows = read_snapshot(str(project), entry['manifest_path'], entry['manifest_sha256'],
                                   stat(path), stat(messages))
    by_id = {row['source_id']: row for row in rows if row['status'] == 'judged'}
    excluded_ids = set()
    if strengths:
        excluded_ids = {sid for sid, row in by_id.items() if row['strength'] not in strengths}
        by_id = {sid: row for sid, row in by_id.items() if row['strength'] in strengths}
    links_bytes = Path(links).read_bytes()
    source_links = json.loads(links_bytes)
    if strengths:
        for story in stories:
            reports = source_links[story]
            included = [item for item in reports if item['source_id'] not in excluded_ids]
            if included:
                first = min(included, key=lambda item: (instant(item['published_at']), item['source_id']))
                if any(item['update_type'] == 'first_report' and item['source_id'] in excluded_ids
                       for item in reports):
                    if first['update_type'] in {'repeat', 'related_fact'}:
                        raise ValueError(f'{story} lacks a substantive report at the selected strengths')
                    first['update_type'] = 'first_report'
            source_links[story] = included
    suggestions = []
    if scan_dataset:
        reviewed_ids = {item['source_id'] for story_id in stories for item in source_links[story_id]}
        exact, suggestions = discover_links(by_id.values(), reviewed_ids)
        source_links.update(exact)
        stories = [*stories, *exact]
    decision_bytes = Path(decisions).read_bytes() if decisions else b'{}'
    decisions_by_id = {int(sid): decision for sid, decision in json.loads(decision_bytes).items()}
    decisions_by_id = {sid: decision for sid, decision in decisions_by_id.items() if sid not in excluded_ids}
    index, queue, baseline, candidate = {}, [], [], []
    seen = set()
    for story_id in dict.fromkeys(stories):
        reports = source_links[story_id]
        reports = sorted(reports, key=lambda item: (instant(item['published_at']), item['source_id']))
        if not reports or reports[0]['update_type'] != 'first_report':
            raise ValueError(f'{story_id} requires an earliest first report')
        history = []
        for report in reports:
            sid = report['source_id']
            row = by_id.get(sid)
            role = report['update_type']
            if (sid in seen or row is None or role not in ROLES
                    or instant(report['published_at']) != instant(row['publication_time'])):
                raise ValueError(f'Invalid story link for source {sid}')
            seen.add(sid)
            earlier = [item for item in history
                       if instant(item['publication_time']) < instant(row['publication_time'])]
            if role != 'first_report' and not earlier:
                raise ValueError(f'Story update lacks earlier evidence for source {sid}')
            current = dict(headline(row), role=role, fact=report['fact'])
            previous_updates = [item for item in earlier if item['role'] in MATERIAL]
            first = history[0] if history else current
            last = current if role in MATERIAL else previous_updates[-1]
            short_history = []
            for item in ([earlier[0]] + previous_updates[-2:]) if earlier else []:
                if item not in short_history:
                    short_history.append(item)
            packet = dict(story_id=story_id, current=current, earlier=short_history,
                          first_report_at=first['publication_time'],
                          last_material_update_at=last['publication_time'])
            reviewed = row['strength'] in {'medium', 'low'} and role in REVIEWABLE
            decision = decisions_by_id.pop(sid, None)
            if decision is not None:
                if (not reviewed or decision.get('strength') not in {row['strength'], 'high'}
                        or not isinstance(decision.get('reason'), str) or not decision['reason'].strip()):
                    raise ValueError(f'Invalid pilot review decision for source {sid}')
            if reviewed:
                queue.append(dict(packet, decision=decision))
            if row['strength'] == 'high':
                baseline.append(dict(packet, effective_strength='high'))
            if role != 'repeat' and (row['strength'] == 'high' or
                                     decision is not None and decision['strength'] == 'high'):
                candidate.append(dict(packet, effective_strength='high', review_decision=decision))
            history.append(current)
        index[story_id] = history
    if decisions_by_id:
        raise ValueError('Review decisions include sources outside the selected stories')
    order = lambda packet: (instant(packet['current']['publication_time']), packet['current']['source_id'])
    output = Path(output)
    output.mkdir(parents=True)
    artifacts = dict(stories=index, review_queue=sorted(queue, key=order),
                     baseline_high=sorted(baseline, key=order), story_high=sorted(candidate, key=order))
    if scan_dataset:
        original_highs = {sid: headline(row) for sid, row in by_id.items() if row['strength'] == 'high'}
        replay_highs = {sid: dict(row, effective_strength='high', story=None)
                        for sid, row in original_highs.items() if sid not in seen}
        replay_highs.update({packet['current']['source_id']: dict(
            packet['current'], effective_strength='high', story=packet['story_id'],
            first_report_at=packet['first_report_at'],
            last_material_update_at=packet['last_material_update_at'],
            review_decision=packet['review_decision']) for packet in candidate})
        sort_rows = lambda values: sorted(values, key=lambda row: (instant(row['publication_time']), row['source_id']))
        artifacts.update(link_candidates=suggestions, full_baseline_high=sort_rows(original_highs.values()),
                         full_story_high=sort_rows(replay_highs.values()))
    artifact_hashes = {}
    for name, data in artifacts.items():
        raw = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()
        (output / f'{name}.json').write_bytes(raw)
        artifact_hashes[f'{name}.json'] = digest(raw)
    summary = dict(version=VERSION, dataset_id=dataset_id, manifest_sha256=entry['manifest_sha256'],
                   links_sha256=digest(links_bytes), decisions_sha256=digest(decision_bytes),
                   stories=len(index), reports=len(seen), roles=dict(Counter(
                       item['role'] for reports in index.values() for item in reports)),
                   review_candidates=len(queue), reviewed=sum(item['decision'] is not None for item in queue),
                   baseline_high=len(baseline), story_high=len(candidate),
                   suppressed_repeats=[p['current']['source_id'] for p in baseline if p['current']['role'] == 'repeat'],
                   proposed_highs=[p['current']['source_id'] for p in candidate if p['review_decision'] is not None],
                   artifacts=artifact_hashes, new_model_calls=0)
    if scan_dataset:
        summary.update(version='gold-story-review-v1.1', dataset_rows=len(rows), scanned_judgments=len(by_id),
                       automatic_exact_stories=len(exact), unverified_link_candidates=len(suggestions),
                       full_baseline_high=len(original_highs), full_story_high=len(replay_highs))
    if strengths:
        summary['input_strengths'] = sorted(set(strengths))
    (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf8')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-id', required=True)
    parser.add_argument('--links', type=Path, required=True)
    parser.add_argument('--story', action='append', dest='stories', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--decisions', type=Path)
    parser.add_argument('--scan-dataset', action='store_true')
    parser.add_argument('--strength', action='append', dest='strengths', choices=('medium', 'high'))
    print(json.dumps(build(**vars(parser.parse_args())), indent=2))


if __name__ == '__main__':
    main()
