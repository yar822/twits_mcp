"""The two-source layout must preserve original text and unique evidence identity."""
import pytest

from worldview_create import construction_v29, construction_v30


def test_two_sources_keep_ids_channels_and_complete_originals():
    rows = [
        {'source_id':'evidence:9','model_channel_id':0,'decision':'include','text':'Рубль укрепился.\nПолный текст.'},
        {'source_id':'evidence:17','model_channel_id':1,'decision':'uncertain','text':'USD/RUB fell on FX sales.'},
    ]
    assert construction_v30.payload(rows)=={
        'include':[{'source_id':9,'channel_id':0,'text':rows[0]['text']}],
        'uncertain':[{'source_id':17,'channel_id':1,'text':rows[1]['text']}],
    }
    with pytest.raises(ValueError,match='one source'):
        construction_v29.payload(rows)


def test_two_source_ids_cannot_collide():
    rows = [{'source_id':'evidence:9','model_channel_id':c,'decision':'include','text':'Same message number'}
            for c in (0,1)]
    with pytest.raises(ValueError,match='Unique'):
        construction_v30.payload(rows)


def test_two_source_requires_an_explicit_supported_channel():
    with pytest.raises(ValueError,match='channel'):
        construction_v30.payload([{'source_id':'evidence:9','model_channel_id':2,
                                  'decision':'include','text':'Original'}])
