"""Revalidate cached failed judgments after representation-only repairs; zero calls."""
import copy
from pathlib import Path

from . import worldview_protocol as protocol
from .gold_worldview_rules import repair_representation, validate, REPRESENTATION_VERSION
from .storage import parse_utc, utc_iso
from .worldview_harness import load, save, digest, now


def repair(root,records):
    data=load(root/'inputs.json');recipe=load(root/'recipe.json')
    if data.get('instrument')!='GC1!' or not data.get('gold_source_guards'):
        return records,[]
    path=root/'refined/representation_repairs.json'
    prior={r['id']:r for r in load(path)} if path.exists() else {}
    results=[];repairs=[];cache={}
    for original in records:
        row=copy.deepcopy(original)
        if row['processing_status']!='processing_failed':results.append(row);continue
        error=row['processing_error'];key=(error['task_hash'],error['phase'])
        if key not in cache:
            outcome=load(root/'batches'/key[0]/(key[1]+'.json'));task=outcome['task']
            request_files=[p for p in (root/'requests'/key[0]).glob('*.json') if not p.name.endswith('.journal.json')]
            requests=[load(p) for p in request_files]
            # Use only the exact response that produced this outcome.
            response=next((r for r in requests if r['available_at_utc']==outcome['available_at_utc']),None)
            if response is None:raise ValueError('Cached repair response/outcome mismatch')
            fixed,changes=repair_representation('judge',response.get('raw'),task['payload'])
            valid,errors=protocol.decode('judge',fixed,task['payload'])
            for alias,problem in validate('judge',valid,task['payload']).items():valid.pop(alias,None);errors[alias]=problem
            cache[key]=(outcome,valid,changes,digest(response.get('raw')))
        outcome,valid,changes,response_hash=cache[key];task=outcome['task']
        alias=next(int(i) for i,ident in task['source_ids'].items() if ident==row['id'])
        if alias not in valid or alias not in changes:results.append(row);continue
        value=copy.deepcopy(valid[alias]);refs=task['prior_ids'][str(alias)]
        value['prior_ids']=[refs[str(p)] for p in value.pop('prior_aliases')]
        identity={'id':row['id'],'task_hash':key[0],'phase':key[1],
                  'response_hash':response_hash,'version':REPRESENTATION_VERSION,'repairs':changes[alias]}
        older=prior.get(row['id'],{})
        available=older.get('repair_available_at_utc') if all(older.get(k)==v for k,v in identity.items()) else now()
        identity['repair_available_at_utc']=available
        cutoff=max(parse_utc(t['at']) for t in task['payload']['targets'])
        row.update(value,classification=None if value['strength']=='pending' else value['strength'],
            pending=value['strength']=='pending',processing_status='completed',processing_error=None,
            classification_available_at_utc=available,model_response_available_at_utc=outcome['available_at_utc'],
            original_validation_available_at_utc=outcome['validation_available_at_utc'],
            headline_context_cutoff_utc=utc_iso(cutoff),
            classification_context_cutoff_utc=utc_iso(max(cutoff,parse_utc(data['worldview']['state_as_of_utc']))),
            worldview_as_of_utc=data['worldview']['state_as_of_utc'],worldview_context_hash=digest(data['worldview']),
            model=outcome['model'],prompt_version=recipe['protocol_version'],prompt_hash=recipe['prompt_hashes']['judge'],
            source_task_id=key[0],processing_phase=key[1],requested_provider=outcome.get('requested_provider'),
            actual_provider=outcome.get('actual_provider'),advertised_quantization=outcome.get('advertised_quantization'),
            cached_representation_repair=identity)
        repairs.append(identity);results.append(row)
    save(path,repairs)
    return results,repairs
