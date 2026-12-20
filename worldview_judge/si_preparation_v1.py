"""Two-source MX originals, normalized retrieval and weekly Background."""
import hashlib
import json
from pathlib import Path

from llm_backend.files import save
from .btc_weekly_context_v1_1 import bounds, build_prefixes, week_start
from .weekly_context_v1 import instant


def load_inputs(run, resolved, resource, rows, start, end, project):
    from twits_mcp import message_reader, message_matching_v2, search_normalization
    identity = resolved['asset_settings']['normalizer_id']
    search_normalization.manifest(identity)
    for module, key in [(message_reader, 'mx_judge_reader'), (message_matching_v2, 'mx_judge_matcher')]:
        if hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() != hashlib.sha256(resource(run, resolved, key).read_bytes()).hexdigest():
            raise ValueError('MX shared reader/matcher differs from frozen settings')
    profile = json.loads(resource(run, resolved, resolved['asset_settings']['message_source_resource']).read_bytes())
    profiles = {p['source']: p for p in profile['sources']}
    loaded = []
    excluded = []
    provenance = {}
    for name in sorted({r['metadata']['source'] for r in rows}):
        source = profiles[name]
        group = [r for r in rows if r['metadata']['source'] == name]
        original_ids = [r['metadata']['origin_source_id'] for r in group]
        if len(set(original_ids)) != len(original_ids):
            raise ValueError('Duplicate MX source/original ID pair')
        selected = [dict(source_id=r['metadata']['origin_source_id'], text=r['text'],
                         publication_time=r['metadata']['publication_time']) for r in group]
        batch = message_reader.load_messages(project / source['archive_path'], channel_id=source['channel_id'],
                    source_name=name, start=start, end_exclusive=end, selected=selected,
                    normalized=True, normalizer_id=identity)
        mapped = {r['metadata']['origin_source_id']: r for r in group}
        provenance[name] = batch['provenance']
        for item in batch['messages']:
            original = int(str(item['source_id']).rsplit(':', 1)[-1])
            record = mapped[original]
            if record['metadata']['channel_id'] != source['wire_channel_id']:
                raise ValueError('MX wire/source channel mismatch')
            loaded.append(dict(item, source_id=record['source_id'], source=name, origin_source_id=original))
        excluded.extend(dict(item, source=name) for item in batch['excluded'])
    kept = {r['source_id'] for r in loaded}
    result = dict(messages=loaded, excluded=excluded,
                  provenance=dict(reader_version=message_reader.VERSION, normalization=dict(normalizer_id=identity),
                                  sources=provenance, counts=dict(input=len(rows), eligible=len(loaded), excluded=len(excluded))))
    save(Path(run)/'inputs/message_filter.json', result['provenance'])
    save(Path(run)/'inputs/filter_exclusions.json', excluded)
    return profile, result, [r for r in rows if r['source_id'] in kept]


def retrieve(run, rows, loaded, world, identity, binding):
    from twits_mcp.message_matching_v2 import compile_rules, hits, VERSION
    rules = compile_rules(world['result']['topics'], normalizer_id=identity)
    fallback = world['retrieval_config']['direct_asset_retrieval']
    if world['asset'] != 'si' or fallback['asset'] != 'si':
        raise ValueError('MX worldview/fallback binding required')
    direct = compile_rules([dict(id='si_direct', keyword_rules=fallback['keyword_rules'])], normalizer_id=identity)
    normalized = {r['source_id']: r for r in loaded['messages']}
    decisions = [dict(source_id=r['source_id'], topic_ids=hits(normalized[r['source_id']], rules),
                      direct_asset_match=bool(hits(normalized[r['source_id']], direct))) for r in rows]
    keep = {d['source_id'] for d in decisions if d['topic_ids'] or d['direct_asset_match']}
    output = [r for r in rows if r['source_id'] in keep]
    save(Path(run)/'inputs/normalized_messages.json', loaded['messages'])
    save(Path(run)/'inputs/compiled_rules.json', dict(topics=rules, direct_asset=direct))
    result = dict(matcher=VERSION, normalizer_id=identity, worldview_sha256=binding, eligible=len(rows),
                  matched=len(output), unmatched=len(rows)-len(output),
                  direct_asset_policy=world['retrieval_config']['version'],
                  fallback_only=sum(not d['topic_ids'] and d['direct_asset_match'] for d in decisions))
    save(Path(run)/'inputs/keyword_retrieval.json', dict(result, decisions=decisions))
    if not output:
        raise ValueError('No MX candidates matched the frozen rules')
    return output, result


def freeze_reprints(run, project, profile, loaded, rows, end):
    from .reprint_review_v1 import freeze
    links = {}
    policies = {}
    for source in profile['sources']:
        name = source['source']
        group = [r for r in rows if r['metadata']['source'] == name]
        if not group:
            continue
        provenance = loaded['provenance']['sources'][name]
        policies[name] = {k: provenance[k] for k in ('build_id', 'policy_hash')}
        if name == 'markettwits':
            policies[name]['duplicate_applied'] = False
            continue
        original_ids = [r['metadata']['origin_source_id'] for r in group]
        result = freeze(project/source['archive_path'], source['channel_id'], provenance, original_ids, end)
        policies[name]['duplicate_applied'] = True
        for row in group:
            links[str(row['source_id'])] = [dict(item, source=name) for item in result['links'].get(str(row['metadata']['origin_source_id']), [])]
    digest = hashlib.sha256(json.dumps(policies, sort_keys=True).encode()).hexdigest()
    result = dict(version='medium-reprint-review-v1', sources=policies, build_id='two-source-' + digest,
                  policy_hash=digest, cutoff_exclusive_utc=end, links=links)
    save(Path(run)/'inputs/reprint_review_evidence.json', result)
    return result


def background(run, resolved, paths, world, rows, loaded, profile, resource, project):
    from twits_mcp.message_reader import load_messages
    from worldview_create.background_publication import read_snapshot
    times = {r['source_id']: r['metadata']['publication_time'] for r in rows}
    weeks = {week_start(t) for t in times.values()}
    oldest = min(bounds(w)[0] for w in weeks)
    newest = max(bounds(w)[1] for w in weeks)
    observations = []
    descriptors = {}
    for source in profile['sources']:
        key = source['background_resource']
        path = resource(run, resolved, key)
        descriptor, _, evidence = read_snapshot(dict(path=resolved['resources'][key]['path'],
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest()), project=project)
        if (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != ('MX1!', source['source'], source['channel_id']):
            raise ValueError('MX Background scope mismatch')
        if instant(descriptor['scope']['start_utc']) > oldest or instant(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc'])) < newest:
            raise ValueError('MX historical Background coverage is incomplete')
        selected = [r for r in evidence if r['decision'] in ('include', 'uncertain') and oldest <= instant(r['publication_time']) < newest]
        batch = load_messages(project/source['archive_path'], channel_id=source['channel_id'], source_name=source['source'],
               start=oldest.isoformat(), end_exclusive=newest.isoformat(), selected=selected, normalized=True,
               normalizer_id=resolved['asset_settings']['normalizer_id'])
        save(Path(run)/('inputs/background_filter_' + source['source'] + '.json'), batch['provenance'])
        save(Path(run)/('inputs/background_exclusions_' + source['source'] + '.json'), batch['excluded'])
        observations.extend(dict(r, source=source['source']) for r in batch['messages'])
        descriptors[source['source']] = descriptor
    save(Path(run)/'inputs/background_observations.json', observations)
    combined = dict(scope=dict(start_utc=oldest.isoformat(), end_exclusive_utc=newest.isoformat()))
    weekly = build_prefixes(run, paths['prefix'].read_text(encoding='utf-8'), rows, times,
                            world['cutoff_exclusive_utc'], combined, observations)
    weekly.update(background_revisions={k:d['revision'] for k,d in descriptors.items()},
                  availability_mode='retrospective_publication_time', background_sources=descriptors)
    return weekly
