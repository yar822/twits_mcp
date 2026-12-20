"""Recover intact result rows around malformed, non-source placeholder fragments.

No values, IDs, reasons or decisions are repaired or inferred. A skipped fragment
mentioning any expected numeric ID makes recovery fail closed.
"""
import hashlib
import json
import re

from . import evidence_selection as selection

VERSION='background-intact-row-recovery-v1'


def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Duplicate JSON key')
        result[key]=value
    return result


def invalid_constant(value):raise ValueError('Nonfinite JSON value')


def recover(text,sources):
    prefix=re.match(r'\s*\{\s*"results"\s*:\s*\[',text)
    suffix=re.search(r'\]\s*\}\s*$',text)
    if not prefix or not suffix or prefix.end()>suffix.start():
        raise ValueError('Require a complete results-only container')
    body=text[prefix.end():suffix.start()]
    expected=set(selection.numeric_source_id_map(sources))
    decoder=json.JSONDecoder(object_pairs_hook=unique,parse_constant=invalid_constant)
    rows=[];spans=[];quarantined=[];pos=0
    while pos<len(body):
        while pos<len(body) and body[pos].isspace():pos+=1
        if pos==len(body):break
        begin=pos
        try:
            value,end=decoder.raw_decode(body,pos)
        except ValueError:
            found=None
            for candidate in re.finditer(r',\s*(?=\{\s*"id"\s*:)',body[pos:]):
                resume=pos+candidate.end()
                try:
                    following,_=decoder.raw_decode(body,resume)
                except ValueError:continue
                if isinstance(following,dict):found=resume;break
            if found is None:raise ValueError('No intact following result row')
            fragment=body[pos:found]
            if expected.intersection(map(int,re.findall(r'\d+',fragment))):
                raise ValueError('Malformed fragment mentions expected ID; cannot discard')
            quarantined.append(dict(start_offset=prefix.end()+pos,end_offset=prefix.end()+found,
                original_text=fragment,sha256=hashlib.sha256(fragment.encode()).hexdigest()))
            pos=found;continue
        if (not isinstance(value,dict) or set(value)!={'id','reason','decision'}
                or type(value['id']) is not int or value['id'] not in expected):
            raise ValueError('Non-source or invalid intact row cannot be silently discarded')
        rows.append(value);spans.append(dict(id=value['id'],start_offset=prefix.end()+begin,end_offset=prefix.end()+end))
        pos=end
        while pos<len(body) and body[pos].isspace():pos+=1
        if pos<len(body):
            if body[pos]!=',':raise ValueError('Unframed result row')
            pos+=1
            if not body[pos:].strip():raise ValueError('Trailing comma')
    if not quarantined:raise ValueError('No malformed placeholder fragments to recover')
    if len(rows)!=len(expected) or len({r['id'] for r in rows})!=len(rows):
        raise ValueError('Require every exact expected ID once')
    valid,pending,anomalies=selection.partition_selection({'results':rows},sources,output_layout=selection.REASON_LAYOUT)
    if pending or anomalies or len(valid)!=len(expected):raise ValueError('Recovered rows fail exact schema/ID checks')
    return dict(valid=valid,pending=[],anomalies=[],proof=dict(version=VERSION,
        response_sha256=hashlib.sha256(text.encode()).hexdigest(),intact_row_spans=spans,
        quarantined_non_source_fragments=quarantined,values_changed=False,guessed_ids=False))
