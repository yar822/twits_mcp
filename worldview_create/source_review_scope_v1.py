"""Project review notes only when every exact supporting original is in scope."""
VERSION='worldview-source-review-scope-v1'

def key(row):
    return (row['origin_channel_id'],row['origin_source_id'],row['source_text_sha256'])

def project_notes(notes,rows):
    mapping={key(r):int(str(r['source_id']).split(':')[-1]) for r in rows}
    if len(mapping)!=len(rows): raise ValueError('Duplicate original evidence identity')
    admitted=[];decisions=[]
    for n,note in enumerate(notes):
        support=[key(s) for s in note['support']]
        if not support or len(set(support))!=len(support):raise ValueError('Exact nonduplicate note support required')
        missing=[s for s in support if s not in mapping]
        decisions.append({'note_index':n,'admitted':not missing,'missing_originals':missing})
        if not missing:
            admitted.append({'source_ids':[mapping[s] for s in support],'finding':note['finding']})
    return admitted,{'version':VERSION,'decisions':decisions}
