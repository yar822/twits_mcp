"""Normalized BTC admission and historic Background for the versioned runner."""
import hashlib
import json
from pathlib import Path

from llm_backend.files import save
from .btc_weekly_context_v1_1 import bounds, build_prefixes, week_start
from .weekly_context_v1 import instant


def verify_modules(run, resolved, resource):
    from twits_mcp import message_reader, message_matching_v2, search_normalization
    identity = resolved['asset_settings']['normalizer_id']
    if search_normalization.manifest(identity)['normalizer_id'] != identity:
        raise ValueError('BTC normalizer identity mismatch')
    for module, name in [(message_reader, 'btc_judge_reader'), (message_matching_v2, 'btc_judge_matcher')]:
        if hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() != hashlib.sha256(resource(run, resolved, name).read_bytes()).hexdigest():
            raise ValueError('BTC preparation module differs from frozen settings')


def retrieve(run, rows, loaded, world, identity, binding):
    from twits_mcp.message_matching_v2 import compile_rules, hits, VERSION
    topics = world['result']['topics']
    rules = compile_rules(topics, normalizer_id=identity)
    fallback = world['retrieval_config']['direct_asset_retrieval']
    if fallback['asset'] != 'btc':
        raise ValueError('BTC direct retrieval scope mismatch')
    direct = compile_rules([dict(id='btc_direct', keyword_rules=fallback['keyword_rules'])], normalizer_id=identity)
    normalized = {int(str(r['source_id']).rsplit(':', 1)[-1]): r for r in loaded['messages']}
    decisions = [dict(source_id=r['source_id'], topic_ids=hits(normalized[r['source_id']], rules),
                      direct_asset_match=bool(hits(normalized[r['source_id']], direct))) for r in rows]
    selected = {d['source_id'] for d in decisions if d['topic_ids'] or d['direct_asset_match']}
    output = [r for r in rows if r['source_id'] in selected]
    save(Path(run)/'inputs/normalized_messages.json', loaded['messages'])
    save(Path(run)/'inputs/compiled_rules.json', dict(topics=rules, direct_asset=direct))
    provenance = dict(matcher=VERSION, normalizer_id=identity, worldview_sha256=binding,
                      eligible=len(rows), matched=len(output), unmatched=len(rows)-len(output),
                      direct_asset_policy=fallback['version'],
                      fallback_only=sum(not d['topic_ids'] and d['direct_asset_match'] for d in decisions))
    save(Path(run)/'inputs/keyword_retrieval.json', dict(provenance, decisions=decisions))
    if not output:
        raise ValueError('No BTC headlines matched the frozen rules')
    return output, provenance


def background(run, resolved, paths, world, rows, loaded, source, resource, project):
    from twits_mcp.message_reader import load_messages
    from worldview_create.background_publication import read_snapshot
    descriptor_key = resolved['asset_settings']['background_v4_resource']
    path = resource(run, resolved, descriptor_key)
    descriptor, _, observations = read_snapshot(
        dict(path=resolved['resources'][descriptor_key]['path'], sha256=hashlib.sha256(path.read_bytes()).hexdigest()),
        project=project)
    if (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != (
            'BTCUSD', source['source'], source['channel_id']):
        raise ValueError('BTC Background source mismatch')
    publication_times = {r['message_id']: r['publication_time'] for r in loaded['provenance']['messages']}
    weeks = {week_start(publication_times[r['source_id']]) for r in rows}
    oldest = min(bounds(w)[0] for w in weeks)
    newest = max(bounds(w)[1] for w in weeks)
    observations = [r for r in observations if r['decision'] in ('include', 'uncertain')
                    and oldest <= instant(r['publication_time']) < newest]
    identity = resolved['asset_settings']['normalizer_id']
    filtered = load_messages(project/source['archive_path'], channel_id=source['channel_id'],
                             source_name=source['source'], start=oldest.isoformat(), end_exclusive=newest.isoformat(),
                             selected=observations, normalized=True, normalizer_id=identity)
    save(Path(run)/'inputs/background_filter.json', filtered['provenance'])
    save(Path(run)/'inputs/background_filter_exclusions.json', filtered['excluded'])
    save(Path(run)/'inputs/background_observations.json', filtered['messages'])
    weekly = build_prefixes(run, paths['prefix'].read_text(encoding='utf-8'), rows, publication_times,
                            world['cutoff_exclusive_utc'], descriptor, filtered['messages'])
    weekly.update(background_revision=descriptor['revision'], availability_mode='retrospective_publication_time',
                  background_published_at_utc=descriptor['published_at_utc'], background_coverage=descriptor['scope'])
    return weekly
