"""Search earlier eligible archive headlines using frozen story metadata."""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
import json
from pathlib import Path
import re

from .gold_story_metadata import FIELDS, search_plan, source_rows, validate
from .gold_story_review import normalized_text
from .gold_story_verify import save
from .judged_messages import PROJECT, digest, instant
from .message_loader import load_messages


def words(text):
    return tuple(re.findall(r'\w+', normalized_text(text)))


def recipe(record, source):
    """Use source-grounded event signatures for common release and policy families."""
    text = ' ' + ' '.join(words(source)) + ' '
    if ' warsh ' in text and (' nomin' in text or ' fed chair ' in text):
        return 'fed_chair_nomination', [
            ['warsh'], ['fed chair', 'fed nomination', 'federal reserve', 'fed'],
            ['nomination', 'nominate', 'nominating', 'nominates', 'picks', 'pick']]
    if ' nonfarm payrolls ' in text or ' non farm payrolls ' in text:
        return 'us_payrolls', [['nonfarm payrolls', 'non farm payrolls', 'nfp', 'payrolls']]
    if ' fed minutes ' in text or ' fomc minutes ' in text:
        return 'fed_minutes', [['fed minutes', 'fomc minutes', 'federal reserve minutes']]
    if ' cpi ' in text or ' consumer prices ' in text:
        return 'inflation_release', [['cpi', 'consumer prices']]
    if ' canada ' in text and (' trade talks ' in text or ' trade negotiations ' in text):
        return 'canada_trade_talks', [['canada', 'canadian'], ['trade talks', 'trade negotiations'],
            ['end', 'ending', 'ends', 'ended', 'terminates', 'terminate', 'terminated', 'called off']]
    if (' china ' in text or ' chinese ' in text) and (' tariff' in text):
        return 'china_tariff', [['china', 'chinese'], ['tariff', 'tariffs']]
    if (' china ' in text or ' chinese ' in text) and ' consensus ' in text:
        return 'china_trade_consensus', [['china', 'chinese'],
            ['trade', 'negotiators', 'negotiations'], ['consensus', 'agreement', 'agreed', 'deal']]
    return 'metadata_exact', search_plan(record)['required_groups']


def recover_metadata(run, valid, sources):
    """Recover only source-exact fields from completed saved replies."""
    exact = {r['source_id']: r for r in sources}
    repairs = {}
    files = sorted((run/'attempts').glob('*/requests/*/result.json'), key=lambda p: int(p.parents[2].name))
    for path in files:
        attempt = json.loads(path.read_bytes())['attempt']
        if attempt.get('http_status') != 200 or not attempt.get('completion_confirmed'):
            continue
        rows = (attempt.get('raw') or {}).get('results', [])
        if not isinstance(rows, list):
            continue
        counts = Counter(row.get('source_id') for row in rows if isinstance(row, dict)
                         and type(row.get('source_id')) is int)
        for row in rows:
            if not isinstance(row, dict) or type(row.get('source_id')) is not int:
                continue
            sid = row['source_id']
            if sid not in exact or counts[sid] != 1 or sid in valid:
                continue
            source = exact[sid]['text']
            repaired = dict(row)
            dropped = []
            for field in (*FIELDS, 'quote'):
                value = row.get(field)
                if not isinstance(value, str) or not value or value in source:
                    continue
                match = re.search(r'\s+'.join(re.escape(part) for part in value.split()), source, flags=re.I) if value.strip() else None
                repaired[field] = match[0] if match else None
                if not match:
                    dropped.append(field)
            if validate({'results': [repaired]}, [exact[sid]]) and search_plan(repaired)['required_groups']:
                valid[sid] = repaired
                repairs[sid] = dict(request=str(path.relative_to(run)), dropped_unsupported_fields=dropped)
    return repairs


def search(metadata_run, output, project=PROJECT):
    project, metadata_run, output = map(lambda path: Path(path).resolve(), (project, metadata_run, output))
    plan = json.loads((metadata_run/'plan.json').read_bytes())
    entry, rows = source_rows(project, plan['dataset_id'])
    if entry['manifest_sha256'] != plan['judge_manifest_sha256']:
        raise ValueError('Metadata refers to a different Judge manifest')
    source_bytes = (metadata_run/'sources.json').read_bytes()
    if digest(source_bytes) != plan['sources_sha256']:
        raise ValueError('Frozen metadata sources changed')
    sources = json.loads(source_bytes)
    anchors = {row['source_id']: row for row in rows if row['strength'] == 'high'}
    if any(row['text'] != anchors[row['source_id']]['text'] for row in sources):
        raise ValueError('Metadata source differs from published High')
    meta_bytes = (metadata_run/'metadata.json').read_bytes()
    records = json.loads(meta_bytes)
    valid = validate({'results': records}, sources)
    if len(valid) != len(records):
        raise ValueError('Invalid metadata cannot be applied to archive search')
    repairs = recover_metadata(metadata_run, valid, sources)
    times = {row['source_id']: instant(anchors[row['source_id']]['publication_time']) for row in sources}
    if not times:
        raise ValueError('No Highs in the selected metadata run')
    begin = min(times.values()) - timedelta(days=90)
    end = max(times.values())
    resolved = json.loads((metadata_run/'settings/resolved_settings.json').read_bytes())
    profile_key = resolved['asset_settings']['message_source_resource']
    profile = json.loads((metadata_run / resolved['resources'][profile_key]['run_path']).read_bytes())
    archive = load_messages(project/profile['archive_path'], channel_id=profile['channel_id'],
        source_name=profile['source'], start=begin.isoformat(), end_exclusive=end.isoformat())
    postings = defaultdict(set)
    texts, dates, ids = [], [], []
    for index, row in enumerate(archive['messages']):
        tokens = words(row['text'])
        texts.append(' ' + ' '.join(tokens) + ' ')
        dates.append(instant(row['publication_time']))
        ids.append(int(str(row['source_id']).rsplit(':',1)[-1]))
        for term in set(tokens):
            postings[term].add(index)

    def phrase_matches(phrase):
        tokens = words(phrase)
        if not tokens:
            return set()
        common = postings[min(tokens, key=lambda term: len(postings[term]))]
        if len(tokens) == 1:
            return common
        text = ' ' + ' '.join(tokens) + ' '
        return {index for index in common if text in texts[index]}

    reports = []
    for sid, at in times.items():
        if sid not in valid:
            reports.append(dict(source_id=sid, status='metadata_unresolved', candidates=[]))
            continue
        lookup = search_plan(valid[sid])
        route, adapted = recipe(valid[sid], anchors[sid]['text'])
        groups = adapted or lookup['required_groups']
        lookback = 90 if lookup['event_type'] in {'survey', 'fund_flows'} else 30
        matched = set.intersection(*(set.union(*(phrase_matches(term) for term in group))
                                     for group in groups)) if groups else set()
        indices = sorted((i for i in matched if at - timedelta(days=lookback) <= dates[i] < at),
                         key=lambda i: (dates[i], ids[i]), reverse=True)
        if route == 'fed_minutes':
            indices = [i for i in indices if dates[i].date() == at.date()]
        if route in {'inflation_release', 'us_payrolls'}:
            indices = [i for i in indices if timedelta(0) < at-dates[i] <= timedelta(minutes=30)]
        status = ('insufficient_identity' if not groups else
                  'candidates_for_verification' if indices else 'no_candidates')
        selected = indices
        if len(indices) > 20:
            if route == 'fed_chair_nomination':
                # Keep preparation and announcement reports ahead of commentary.
                direct = (' said to be preparing ', ' preparing to nominate ',
                          ' announce that i am nominating ', ' officially nominated ')
                selected = sorted(indices, key=lambda i: not any(term in texts[i] for term in direct))
            selected = selected[:16] + selected[-4:]
        reports.append(dict(lookup, status=status, recipe=route, search_groups=groups,
            lookback_days=lookback, candidate_count=len(indices),
            candidates=[dict(source_id=ids[i], publication_time=archive['messages'][i]['publication_time'],
                             text=archive['messages'][i]['text']) for i in selected]))
    output.mkdir(parents=True)
    save(output/'candidates.json', reports)
    save(output/'applied_metadata.json', list(valid.values()))
    save(output/'metadata_repair_audit.json', repairs)
    save(output/'archive_provenance.json', archive['provenance'])
    summary = dict(dataset_id=plan['dataset_id'], judge_manifest_sha256=entry['manifest_sha256'],
        metadata_sha256=digest(meta_bytes), highs=len(times), archive_eligible=len(texts),
        locally_recovered=len(repairs),
        outcomes=dict(Counter(report['status'] for report in reports)), new_model_calls=0)
    save(output/'summary.json', summary)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--metadata-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    print(json.dumps(search(**vars(parser.parse_args())), indent=2))
