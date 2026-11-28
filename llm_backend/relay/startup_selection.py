"""Apply one explicitly staged release at MCP startup, never upgrade implicitly."""
import hashlib
import json
from pathlib import Path
from llm_backend.relay.select_release import select


def apply_pending(root):
    root=Path(root)
    pending=root/'config/relay_pending_release.json'
    if not pending.exists():
        return False
    document=json.loads(pending.read_bytes())
    fields={'schema','release','expected_selector_sha256','reason'}
    schema=document.get('schema')
    if schema=='relay-pending-release-v2':fields.add('provider_migrations')
    if set(document)!=fields or schema not in('relay-pending-release-v1','relay-pending-release-v2'):
        raise ValueError('Invalid pending Relay selection; reconcile before MCP startup')
    selector=root/'config/relay.json'
    receipt=root/'config/relay_pending_release.applied.json'
    if hashlib.sha256(selector.read_bytes()).hexdigest()!=document['expected_selector_sha256']:
        raise ValueError('Relay selector changed after staging; reconcile pending selection')
    if schema=='relay-pending-release-v2':
        from llm_backend.relay.provider_policy import migrate
        migrations=document['provider_migrations']
        release=document['release']
        allowed={
            'relay-1.5.0':({'openrouter'},'config/relay_provider_policies_v3.json'),
            'relay-1.6.0':({'codex_cli'},'config/relay_provider_policies_v4.json'),
            'relay-1.7.0':({'codex_cli'},'config/relay_provider_policies_v4.json'),
            'relay-1.7.1':({'codex_cli'},'config/relay_provider_policies_v4.json'),
            'relay-1.9.0':({'claude_cli','codex_cli'},'config/relay_provider_policies_v5.json'),
            'relay-1.9.1':({'claude_cli','codex_cli'},'config/relay_provider_policies_v6.json'),
        }
        if release not in allowed or not isinstance(migrations,list):
            raise ValueError('Explicit supported provider migration required')
        backends,profile=allowed[release]
        if (len(migrations)!=len(backends) or any(
            not isinstance(change,dict) or set(change)!={'backend','profile_file','expected_sha256','start_at_initial'}
            or not isinstance(change['backend'],str) or change['profile_file']!=profile
            or change['start_at_initial']is not True for change in migrations)
            or {change['backend'] for change in migrations}!=backends):
            raise ValueError('Invalid staged provider capacity migration')
        manifest=root/'llm_backend/relay/releases'/release/'manifest.json'
        target=json.loads(manifest.read_bytes())
        if target.get('release')!=release or target.get('lifecycle')!='mcp-parent-pipe-v1':
            raise ValueError('Invalid staged Relay manifest')
        for name,expected in target['files'].items():
            file=(manifest.parent/name).resolve()
            if not file.is_relative_to(manifest.parent.resolve()) or hashlib.sha256(file.read_bytes()).hexdigest()!=expected:
                raise ValueError('Staged Relay release file mismatch before migration')
        if len(migrations)>1:
            for change in migrations:
                migrate(reason=document['reason'],root=root,preflight_only=True,**change)
        for change in migrations:
            migrate(reason=document['reason'],root=root,**change)
    select(document['release'],document['expected_selector_sha256'],root=root)
    if receipt.exists():
        previous=receipt.read_bytes()
        archive=receipt.with_name('relay_pending_release.applied.'+hashlib.sha256(previous).hexdigest()+'.json')
        if not archive.exists():archive.write_bytes(previous)
    pending.replace(receipt)
    return True
