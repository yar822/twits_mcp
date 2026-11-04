"""Explicit finite artifact migration; no credentials, inference or service operations."""
import argparse
import json
import tempfile
from pathlib import Path

from twits_mcp import worldview_store as store
from twits_mcp import worldview_harness as h
from worldview_judge.registry import register_run, register_review

CURRENT_VERSION = 'gold-story-v24-research-v1'
GOLD_WORLDVIEW = 'gold/stories-v2_cutoff_2026-10-12_6da92ac9b72c'


def freeze_current(version=CURRENT_VERSION, *, project=store.PROJECT):
    project=Path(project)
    old=project/'worldview_judge/versions/gold-story-v24-storage-v1'
    profile=store.read(old/'gold.json')
    profile.pop('worldview_directory',None)  # Every new preparation selects an exact artifact ID.
    dependencies=[Path(p) for p in store.read(old/'version.json')['dependencies']]
    dependencies += [p for p in (project/'llm_backend').rglob('*')
                     if p.suffix in ('.py','.cjs') and '__pycache__' not in p.parts]
    dependencies += [project/'worldview_judge'/name for name in (
        '__init__.py','harness.py','experiments.py','registry.py','maintenance.py')]
    dependencies += [project/'src/twits_mcp'/name for name in (
        'worldview_workspace.py','_llm_backend_compat.py')]
    with tempfile.TemporaryDirectory() as temp:
        stage=Path(temp)
        store.write(stage/'gold.json',profile)
        (stage/'prepare.py').write_text(
            'from pathlib import Path\nfrom worldview_judge.experiments import prepare_cli\n\n'
            'def main():\n    prepare_cli(Path(__file__).resolve().parent)\n\n'
            'if __name__ == "__main__": main()\n',encoding='utf8')
        store.write(stage/'experiment_contract.json',dict(
            contract='worldview-judge-experiment/v1',major='separate_unchanged',
            worldview_selection='Explicit accepted worldview ID/hash per run',
            backend_selection='Explicit policy per execution; no default or fallback',
            parent_bundle='gold-story-v24-storage-v1',
            criteria_change=False,workflow_change='Shared backend pool, explicit bindings; historical source references relocated to research'))
        files={name:stage/name for name in ('gold.json','prepare.py','experiment_contract.json')}
        files.update({'harness.py':project/'worldview_judge/harness.py',
                      'protocol.py':project/'src/twits_mcp/worldview_story_grouped.py'})
        for name in ('selection','dedup','judge'):
            path=stage/(name+'_prompt.txt')
            path.write_text(h.protocol_for(profile).prompt(name,profile['instrument'],profile['criteria'][name]),encoding='utf8')
            files[path.name]=path
        return store.freeze_version('judge',version,files,project=project,dependencies=sorted(set(dependencies)))


def register_current(*, project=store.PROJECT):
    project=Path(project);base=project/'research/headline_judging/gold'
    results=[]
    for name,source,view in (
        ('v2_son55_low_legacy_partial','v2_son55_low',None),
        ('v3_son55_low','v2_son55_low_fixed_system','v3_son55_low')):
        results.append(register_run('gold',name,base/source,GOLD_WORLDVIEW,public_view=view,project=project))
    reviews=project/'research/reviews/gold/son55_vs_glm53_comparison'
    results.append(register_review('gold','son55_vs_glm53_comparison',
        [p for p in reviews.iterdir() if p.is_file()],['gold/v2_glm53_low','gold/v3_son55_low'],project=project))
    results.append(register_review('gold','glm53_high_novelty_review',
        list((project/'config/worldview_judging').glob('gold_glm53_high_novelty_20261023*.json')),
        ['gold/v2_glm53_low'],kind='cached_source_review',project=project))
    return [dict(name=r['run_name'],files=len(r['references'])) for r in results]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--freeze',action='store_true')
    p.add_argument('--register',action='store_true')
    args=p.parse_args()
    if not args.freeze and not args.register:p.error('Select --freeze and/or --register explicitly')
    result={'new_model_calls':0,'published_data_changed':False}
    if args.freeze:result['bundle']=str(freeze_current())
    if args.register:result['registered']=register_current()
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
