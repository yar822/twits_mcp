"""Finite compare-and-swap selection after manual drain/stop; never starts services."""
import argparse
import hashlib
import json
from pathlib import Path
from llm_backend.files import now
from twits_mcp.workflow_settings import atomic_write, promotion_lock

ROOT=Path(__file__).resolve().parents[2]

def select(release, expected_sha256, *, root=ROOT):
    root=Path(root)
    path=root/'config/relay.json'
    with promotion_lock(root):
        original=path.read_bytes()
        if hashlib.sha256(original).hexdigest()!=expected_sha256:
            raise ValueError('Relay selector changed; inspect before retrying')
        config=json.loads(original)
        if (root/config['runtime']/'endpoint.json').exists():
            raise ValueError('Relay endpoint exists; manually drain/stop before selection')
        if release not in ('relay-1.0.0','relay-1.1.0','relay-1.2.0','relay-1.3.0','relay-1.4.0','relay-1.5.0','relay-1.6.0','relay-1.7.0','relay-1.7.1','relay-1.8.0','relay-1.9.0','relay-1.9.1','relay-1.10.0'):
            raise ValueError('Unsupported Relay release')
        manifest=root/'llm_backend/relay/releases'/release/'manifest.json'
        for name,expected in json.loads(manifest.read_bytes())['files'].items():
            file=(manifest.parent/name).resolve()
            if not file.is_relative_to(manifest.parent.resolve()) or hashlib.sha256(file.read_bytes()).hexdigest()!=expected:
                raise ValueError('Relay release file mismatch')
        config.update(active_release=release,release_manifest=manifest.relative_to(root).as_posix(),
                      manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest())
        if release in ('relay-1.2.0','relay-1.3.0','relay-1.4.0','relay-1.5.0','relay-1.6.0','relay-1.7.0','relay-1.7.1','relay-1.8.0','relay-1.9.0','relay-1.9.1','relay-1.10.0'):
            from llm_backend.relay.provider_policy import resolve
            profile='config/relay_provider_policies_v6.json' if release in ('relay-1.9.1','relay-1.10.0') else 'config/relay_provider_policies_v5.json' if release=='relay-1.9.0' else 'config/relay_provider_policies_v4.json' if release in ('relay-1.6.0','relay-1.7.0','relay-1.7.1','relay-1.8.0') else 'config/relay_provider_policies_v3.json' if release=='relay-1.5.0' else'config/relay_provider_policies_v2.json' if release=='relay-1.4.0' else'config/relay_provider_policies.json'
            document=json.loads((root/profile).read_bytes())
            for backend in document['providers']:resolve(root,backend,document=document)
            if release in('relay-1.4.0','relay-1.5.0','relay-1.6.0','relay-1.7.0','relay-1.7.1','relay-1.8.0','relay-1.9.0','relay-1.9.1','relay-1.10.0') and 'openrouter'not in document['providers']:raise ValueError('OpenRouter profile required')
            config['provider_policies']=profile
        else:
            config.pop('provider_policies',None)
        audit=root/'_journal/RELAY_RELEASE_CHANGELOG.jsonl'
        with audit.open('a',encoding='utf8') as stream:
            stream.write(json.dumps(dict(at_utc=now(),event='selection_intent',previous_sha256=expected_sha256,
                previous=json.loads(original),selected=config))+'\n')
        atomic_write(path,(json.dumps(config,indent=2)+'\n').encode())
        with audit.open('a',encoding='utf8') as stream:
            stream.write(json.dumps(dict(at_utc=now(),event='selection_applied',release=release))+'\n')
        return config

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release',required=True)
    parser.add_argument('--expected-sha256',required=True)
    args=parser.parse_args()
    print(json.dumps(select(args.release,args.expected_sha256)))

if __name__=='__main__':main()
