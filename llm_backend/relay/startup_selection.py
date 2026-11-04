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
        if document['release']!='relay-1.5.0' or not isinstance(migrations,list) or len(migrations)!=1:
            raise ValueError('Explicit Relay1.5 OpenRouter migration required')
        change=migrations[0]
        if (set(change)!={'backend','profile_file','expected_sha256','start_at_initial'} or
            change['backend']!='openrouter' or change['profile_file']!='config/relay_provider_policies_v3.json' or
            change['start_at_initial']is not True):
            raise ValueError('Invalid staged OpenRouter capacity migration')
        manifest=root/'llm_backend/relay/releases/relay-1.5.0/manifest.json'
        target=json.loads(manifest.read_bytes())
        if target.get('release')!='relay-1.5.0' or target.get('lifecycle')!='mcp-parent-pipe-v1':
            raise ValueError('Invalid staged Relay1.5 manifest')
        for name,expected in target['files'].items():
            file=(manifest.parent/name).resolve()
            if not file.is_relative_to(manifest.parent.resolve()) or hashlib.sha256(file.read_bytes()).hexdigest()!=expected:
                raise ValueError('Staged Relay release file mismatch before migration')
        migrate(reason=document['reason'],root=root,**change)
    select(document['release'],document['expected_selector_sha256'],root=root)
    if receipt.exists():
        previous=receipt.read_bytes()
        archive=receipt.with_name('relay_pending_release.applied.'+hashlib.sha256(previous).hexdigest()+'.json')
        if not archive.exists():archive.write_bytes(previous)
    pending.replace(receipt)
    return True
