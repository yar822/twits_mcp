"""Freeze exact, completed compatible Background decisions for incremental jobs."""
import json
from pathlib import Path

from llm_backend.files import save
from . import evidence_selection as selection

VERSION = 'universal-background-exact-judgment-reuse-v1.1-partial-parent'
ORIGINAL_FIELDS = ('text', 'source_text_sha256', 'publication_time', 'permalink')


def match_rows(sources, prior_rows, provenance):
    expected = {r['source_id']: r for r in sources}
    result = []
    seen = set()
    for row in prior_rows:
        sid = row['source_id']
        if sid in seen: raise ValueError('Duplicate parent source ID')
        seen.add(sid)
        if (row.get('decision') not in ('include','exclude','uncertain') or
                not row.get('reason') or not row.get('execution_request_id') or
                not row.get('selection_available_at_utc')):
            raise ValueError('Parent judgment is incomplete')
        if sid not in expected: continue
        if any(row.get(k) != expected[sid].get(k) for k in ORIGINAL_FIELDS):
            raise ValueError('Prior source differs from current frozen original: '+sid)
        result.append({**row, 'reused_from': provenance})
    return result


def freeze_reuse(run, manifest_path=None, *, project):
    run, project = Path(run).resolve(), Path(project).resolve()
    _, current, inputs, config = selection.verified(run/'selection')
    sources = inputs['sources']; reused = {}; parents = []
    folder = run/'reuse'; folder.mkdir(exist_ok=False)
    if manifest_path:
        manifest_path = Path(manifest_path).resolve()
        manifest = json.loads(manifest_path.read_bytes())
        if manifest.get('schema') != VERSION: raise ValueError('Unknown reuse manifest')
        save(folder/'parent_manifest.json', manifest)
        for parent in manifest['parents']:
            path = (project/parent['run']).resolve()
            if not path.is_relative_to(project): raise ValueError('Parent outside project')
            summary_path = (path/parent['summary']).resolve()
            if not summary_path.is_relative_to(path): raise ValueError('Parent summary outside run')
            if selection.sha(summary_path) != parent['summary_sha256']:
                raise ValueError('Parent summary changed')
            summary = json.loads(summary_path.read_bytes())
            if type(summary.get('pending')) is not int or summary['pending'] < 0: raise ValueError('Parent pending count missing')
            if any(summary.get(k) != value for k,value in (
                    ('prompt','universal-background-selection-v1'),('backend',config.backend),
                    ('model',config.model),('reasoning',config.reasoning_effort))):
                raise ValueError('Parent prompt/model contract mismatch')
            _, old, old_inputs, _ = selection.verified(path/'selection')
            if old['scope']['prompt_sha256'] != current['scope']['prompt_sha256']:
                raise ValueError('Parent rendered prompt changed')
            decision_path = summary_path.parent/'decisions.jsonl'
            if selection.sha(decision_path) != summary['files']['decisions.jsonl']:
                raise ValueError('Parent decisions changed')
            prior = selection.rows(decision_path)
            originals = {r['source_id']:r for r in old_inputs['sources']}
            pending_path = summary_path.parent/'pending.jsonl'
            if selection.sha(pending_path) != summary['files']['pending.jsonl']: raise ValueError('Parent pending changed')
            pending = selection.rows(pending_path)
            accepted_ids = {r['source_id'] for r in prior}; pending_ids = {r['source_id'] for r in pending}
            if (len(pending) != summary['pending'] or len(pending_ids) != len(pending) or len(accepted_ids) != len(prior)
                    or accepted_ids & pending_ids or accepted_ids | pending_ids != set(originals)
                    or any(any(r.get(k)!=originals[r['source_id']].get(k) for k in ORIGINAL_FIELDS) for r in prior+pending)):
                raise ValueError('Parent decisions do not cover sealed original inputs')
            proof = dict(run=parent['run'],summary_sha256=parent['summary_sha256'],
                         decisions_sha256=selection.sha(decision_path),
                         candidate_preparation=summary.get('candidate_preparation','asset-evidence-preparation-v3.4-mechanism'))
            for row in match_rows(sources,prior,proof):
                if row['source_id'] in reused: raise ValueError('Overlapping reuse parents')
                reused[row['source_id']] = row
            parents.append(proof)
    selection.write_rows(folder/'decisions.jsonl', list(reused.values()))
    result = dict(version=VERSION,reused=len(reused),new_sources=len(sources)-len(reused),parents=parents,
                  decisions_sha256=selection.sha(folder/'decisions.jsonl'))
    save(folder/'manifest.json',result)
    return result


def read_reuse(run, sources):
    folder = Path(run)/'reuse'; manifest=json.loads((folder/'manifest.json').read_bytes())
    if manifest['version'] != VERSION or selection.sha(folder/'decisions.jsonl') != manifest['decisions_sha256']:
        raise ValueError('Frozen reuse artifact changed')
    rows = selection.rows(folder/'decisions.jsonl')
    checked = match_rows(sources, rows, {})
    if len(checked) != len(rows) or len(rows) != manifest['reused']:
        raise ValueError('Frozen reuse inventory differs from candidates')
    return {r['source_id']: r for r in rows}
