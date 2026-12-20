"""Strictly prior original reports, attached only to their reviewed target."""
from .weekly_context_v1 import instant


def resolve(rows):
    by_id = {row['source_id']: row for row in rows}
    notes = {}
    for row in rows:
        metadata = row['metadata']
        linked = metadata.get('prior_source_ids', [])
        if not isinstance(linked, list) or len(linked) > 3 or any(type(i) is not int for i in linked):
            raise ValueError('Expected up to three reviewed prior source IDs')
        if len(set(linked)) != len(linked):
            raise ValueError('Duplicate prior evidence')
        prior = []
        for sid in linked:
            earlier = by_id.get(sid)
            if earlier is None or instant(earlier['metadata']['publication_time']) >= instant(metadata['publication_time']):
                raise ValueError('Linked report must be eligible and strictly earlier than its target')
            prior.append(earlier)
        prior.sort(key=lambda item: (instant(item['metadata']['publication_time']), item['source_id']))
        if prior:
            notes[str(row['source_id'])] = [item['text'] for item in prior]
        metadata['prior_reports'] = notes.get(str(row['source_id']), [])
    return notes


def wire_source(source, channel, prior):
    result = dict(source, channel_id=channel)
    if prior:
        result['prior_reports'] = prior
    return result
