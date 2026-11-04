"""Publish cached Sonnet results under a separate public MCP view; no inference."""
import argparse
from pathlib import Path

from . import glm_gold_archive as shared
from . import worldview_harness as h
from .gold_role_pilot import file_hash

VIEW = 'v3_son55_low'
VERSION = 'gold-son55-low-export-v1'
PROFILE = dict(view=VIEW, version=VERSION, source_version='v2_son55_low',
               model='claude-sonnet-5-5', backend='claude_cli',
               label='Sonnet full-v2 with fixed-system continuation', derive_events=True)


def validate(metadata, rows, upstream, opening, events):
    return shared.validate(metadata, rows, upstream, opening, events, profile=PROFILE)


def publish(source, output):
    source = Path(source)
    manifest, summary, execution = [h.load(source/name) for name in (
        'manifest.json', 'summary.json', 'execution.json')]
    for value in (manifest, summary, execution):
        if (value.get('backend'), value.get('model'), value.get('reasoning_effort')) != (
                PROFILE['backend'], PROFILE['model'], 'low'):
            raise ValueError('Invalid Sonnet source identity')
    if manifest.get('prompt_layout') != 'fixed_system_v1':
        raise ValueError('Expected fixed-system continuation')
    for name,digest in h.load(source/'inherited_checkpoints.json').items():
        if file_hash(source/name) != digest:
            raise ValueError('Inherited Sonnet checkpoint changed')
    return shared.publish(source, output, profile=PROFILE)


class SonnetGoldArchive(shared.GlmGoldArchive):
    view = VIEW
    version = VERSION
    profile = PROFILE
    validate_snapshot = staticmethod(validate)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('research/headline_judging/gold/v2_son55_low_fixed_system'))
    parser.add_argument('--output', type=Path, default=Path('worldview_output/gold_v3_son55_low'))
    args = parser.parse_args()
    print(publish(args.source, args.output))
