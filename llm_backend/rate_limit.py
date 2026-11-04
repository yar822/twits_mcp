"""Python bridge to the process-safe CLI rate controller; no inference/auth."""
from dataclasses import dataclass, field
import json
import hashlib
import os
from pathlib import Path
import re
import subprocess


RATE_POLICY = dict(normalMs=10_000, slowMs=30_000, firstPauseMs=10_000,
                   repeatedPauseMs=30_000, recoveryMs=300_000,
                   recoverySuccesses=10, maxWaitMs=600_000,
                   transportPauseMs=30_000, maxTransportFailures=3)
NODE = 'C:/Users/Test/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
RUNTIME_DIRECTORY = Path(__file__).resolve().parent/'runtime'
ZCODE_RATE_DIRECTORY = RUNTIME_DIRECTORY/'zcode_cli'
CLAUDE_RATE_DIRECTORY = RUNTIME_DIRECTORY/'claude_cli'

# User-configured spacing across all workers/runs sharing an OpenRouter key.
# Provider Retry-After may require a longer cooldown.
OPENROUTER_RATE_POLICY = {**RATE_POLICY,'normalMs':500,'slowMs':5000,
                         'firstPauseMs':5000,'repeatedPauseMs':5000}


def api_key_rate_directory(backend,secret):
    """One gate per backend/key contents; never persist or log the credential."""
    if backend not in ('zcode_cli','openrouter'):
        raise ValueError('Explicit API-key backend required')
    if not isinstance(secret,str) or not secret.strip() or any(c.isspace() for c in secret.strip()):
        raise ValueError('Expected a single API key')
    identity=hashlib.sha256(('llm-rate-key/v1\0'+backend+'\0'+secret.strip()).encode('utf-8')).hexdigest()
    return RUNTIME_DIRECTORY/backend/'credentials'/identity


def scoped_rate_directory(backend,scope):
    """Stable per-run gate under runtime; no creation, auth or state reset."""
    if backend not in ('zcode_cli','claude_cli'):
        raise ValueError('Explicit CLI backend required for runtime state')
    identity=os.path.normcase(str(Path(scope).resolve()))
    key=hashlib.sha256(identity.encode('utf-8')).hexdigest()[:20]
    return RUNTIME_DIRECTORY/backend/'runs'/key


class ControllerError(ValueError):
    """Stops the selected backend rather than running without the gate."""


@dataclass(frozen=True)
class CLIRateController:
    directory: str
    audit: str | None = None
    node: str = NODE
    policy: dict = field(default_factory=lambda:dict(RATE_POLICY))

    def call(self, action, **arguments):
        if not Path(self.directory).is_absolute():
            raise ControllerError('Rate controller requires an absolute directory')
        allowed={'PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','TEMP','TMP'}
        env={k:v for k,v in os.environ.items() if k.upper() in allowed}
        spec=dict(directory=self.directory, audit=self.audit, policy=self.policy,
                  action=action, **arguments)
        limit=self.policy['maxWaitMs']/1000+40 if action=='acquire' else 40
        process=subprocess.run([self.node,str(Path(__file__).parent/'adapters'/'cli_rate_bridge.cjs')],
            input=json.dumps(spec),capture_output=True,text=True,encoding='utf-8',
            timeout=limit,env=env)
        if process.returncode:
            # Controller input contains no credentials or source headlines.
            raise ControllerError(process.stderr.strip()[:200] or 'Rate controller failed')
        return json.loads(process.stdout)['value']

    def acquire(self):return self.call('acquire')
    def success(self,slot):return self.call('success',slot=slot)
    def limited(self,seconds=0):return self.call('limited',delayMs=max(0,seconds)*1000)
    def transport(self,code):return self.call('transport',code=code)
    def fatal(self,status,code):return self.call('fatal',status=status,code=code)


def claude_transport_code(reply):
    """Recognize explicit native CLI transport diagnostics, not generic failures."""
    text=' '.join(str(reply.get(k,'')) for k in ('result','error','errors'))
    if 'api error:' not in text.lower():
        return None
    match=re.search(r'\b(ECONNRESET|ETIMEDOUT|EAI_AGAIN|ECONNREFUSED|UND_ERR_CONNECT_TIMEOUT|UND_ERR_HEADERS_TIMEOUT|UND_ERR_BODY_TIMEOUT|UND_ERR_SOCKET)\b',text)
    return match.group(1) if match else None


def claude_failure(reply):
    """Only explicit temporary 429 is retryable; ambiguous failures stop.

    Native CLI results don't always expose raw HTTP headers. Never reinterpret
    subscription allowance exhaustion as an ordinary rate limit.
    """
    text=' '.join(str(reply.get(k,'')) for k in ('result','error','errors')).lower()
    quota_terms=('usage limit','session limit','weekly limit','out of extra usage',
                 'hit your limit','usage credits','quota','out of capacity for your plan')
    rate_info=reply.get('rate_limit_info') or {}
    quota_types={'five_hour','seven_day','seven_day_sonnet','seven_day_opus','overage'}
    if any(term in text for term in quota_terms) or rate_info.get('rate_limit_type') in quota_types:
        return 'quota',False,0
    if reply.get('api_error_status') in (401,402,403):
        return 'backend_failure',False,0
    if reply.get('api_error_status')==429:
        delay=reply.get('retry_after_seconds',reply.get('retry_after',0))
        try:delay=float(delay)
        except (ValueError,TypeError):delay=0
        if not 0<=delay<=86400:delay=0
        return 'rate_limit',True,delay
    if claude_transport_code(reply):
        return 'connection',True,RATE_POLICY['transportPauseMs']/1000
    return 'backend_failure',False,0
