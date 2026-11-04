"""Original-output-preserving Claude Code transport v2 using the user's subscription, never API keys.

Uses the existing transport(job) interface. No classification/export logic here.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from ..files import now, save
from ..parsing import parse_json
from ..rate_limit import CLIRateController, ControllerError, claude_failure, claude_transport_code, CLAUDE_RATE_DIRECTORY
from ..prompt_layout import FIXED, cache_metrics, prefix_hash


def standalone_cli():
    """Use the official native installation, independent of stale host PATH."""
    executable = Path.home()/'.local'/'bin'/('claude.exe' if os.name=='nt' else 'claude')
    if not executable.is_file():
        raise ValueError('Official standalone Claude CLI is unavailable; install it or supply an explicit cli path')
    return str(executable)


def subscription_environment():
    # Preserve the login location, but remove inherited credentials, endpoints,
    # provider switches and runtime injection. Never copy saved OAuth tokens.
    allowed = {'PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','TEMP','TMP',
               'USERNAME','USERDOMAIN','USERPROFILE','HOME','APPDATA','LOCALAPPDATA'}
    env = {k:v for k,v in os.environ.items() if k.upper() in allowed}
    env.update(CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
               CLAUDE_CODE_MAX_RETRIES='0', CLAUDE_CODE_MAX_OUTPUT_TOKENS='32768')
    return env


@dataclass(frozen=True)
class ClaudeCLI:
    cli: str | None = None
    account_file: str | None = None

    def __call__(self, job):
        body, provider, _key_file, output, timeout, _reserve, context = job
        if provider.slug != 'claude-cli' or body.get('model') not in ('claude-sonnet-4-6','claude-haiku-5-5','claude-sonnet-5-5'):
            raise ValueError('Explicit Claude CLI provider and supported pinned model required')
        if body.get('reasoning_effort', 'low') != 'low':
            raise ValueError('This Claude pilot adapter requires Low effort')
        output = Path(output).resolve()
        folder = output.with_suffix('')
        folder.mkdir(parents=True, exist_ok=False)
        start = time.monotonic()
        result = {**context, 'body':body, 'raw':None, 'backend':'claude_cli',
                  'started_at_utc':now(), 'requested_provider':provider.slug,
                  'worker_pid':os.getpid(), 'http_status':None,
                  'usage':{'cost':0.0, 'cost_basis':'subscription_quota_unreported'},
                  'subscription_quota_delta':None, 'inference_requests':None,
                  'retryable':False, 'fatal_backend':True}
        controller = None
        try:
            env = subscription_environment()
            cli = self.cli or standalone_cli()
            result['cli_executable'] = cli
            controller_dir = context.get('rate_controller_directory',str(CLAUDE_RATE_DIRECTORY))
            controller = CLIRateController(controller_dir,str(folder/'rate_audit.jsonl'))
            account = json.loads(Path(self.account_file or Path.home()/'.claude.json').read_text(encoding='utf-8'))
            if account.get('oauthAccount',{}).get('hasExtraUsageEnabled') is not False:
                raise ValueError('Subscription-only preflight requires paid extra usage disabled')
            with tempfile.TemporaryDirectory(prefix='twits_claude_') as work:
                auth = subprocess.run([cli,'auth','status'], cwd=work, env=env,
                                      capture_output=True, text=True, encoding='utf-8', timeout=30)
                status = json.loads(auth.stdout)
                safe_auth = {k:status.get(k) for k in ('loggedIn','authMethod','apiProvider','subscriptionType')}
                save(folder/'auth_status.json',safe_auth)
                if auth.returncode or not status.get('loggedIn') or status.get('authMethod')!='claude.ai' or status.get('subscriptionType')!='pro' or status.get('apiProvider')!='firstParty':
                    raise ValueError('Expected authenticated first-party Claude Pro subscription')
                result['subscription_preflight'] = {**safe_auth,'cached_extra_usage_enabled':False}
                if 'prompt' in body:
                    prompt = body['prompt']
                    system = 'Process the supplied classification request. Return only the specified JSON. No tools.'
                else:
                    messages = body['messages']
                    system = '\n\n'.join(m['content'] for m in messages if m['role']=='system')
                    prompt = '\n\n'.join(m['content'] for m in messages if m['role']=='user')
                (folder/'prompt.txt').write_text(prompt,encoding='utf-8')
                (folder/'system_prompt.txt').write_text(system,encoding='utf-8')
                if context.get('prompt_layout')==FIXED:
                    result['system_prompt_hash']=prefix_hash(body['messages'])
                system_file = Path(work)/'system.txt'
                system_file.write_text(system,encoding='utf-8')
                command = [cli,'-p','--output-format','json','--model',body['model'],
                           '--effort','low','--tools','','--disable-slash-commands',
                           '--strict-mcp-config','--mcp-config','{"mcpServers":{}}',
                           '--setting-sources','','--settings','{"disableAllHooks":true}',
                           '--no-session-persistence','--system-prompt-file',str(system_file),
                           '--max-turns','1']
                wait_started=time.monotonic()
                slot=controller.acquire()
                result.update(rate_wait_seconds=time.monotonic()-wait_started,
                              cli_started_at_utc=now(),inference_attempts=1)
                proc = subprocess.run(command,input=prompt,cwd=work,env=env,capture_output=True,
                                      text=True,encoding='utf-8',errors='replace',timeout=timeout)
                # Only official structured result is saved, never debug/auth logs.
                reply = json.loads(proc.stdout)
                save(folder/'cli_result.json',reply)
                result.update(exit_code=proc.returncode, stop_reason=reply.get('stop_reason'),
                              model_usage=reply.get('modelUsage',{}),
                              nominal_api_value_usd=reply.get('total_cost_usd'),
                              cli_duration_ms=reply.get('duration_ms'),
                              cli_turns=reply.get('num_turns',0))
                usage = reply.get('usage',{})
                result['cache_metrics']=cache_metrics(usage,shape='anthropic')
                result['usage'].update(prompt_tokens=usage.get('input_tokens',0),
                    completion_tokens=usage.get('output_tokens',0),
                    cached_input_tokens=usage.get('cache_read_input_tokens',0),
                    cache_write_input_tokens=usage.get('cache_creation_input_tokens',0),
                    thinking_tokens=usage.get('output_tokens_details',{}).get('thinking_tokens'))
                if proc.returncode or reply.get('is_error') or reply.get('stop_reason')!='end_turn':
                    code,retryable,delay=claude_failure(reply)
                    result.update(http_status=reply.get('api_error_status'),error_type=code,
                                  retryable=retryable,fatal_backend=not retryable,
                                  retry_after_seconds=delay)
                    if retryable and code=='connection':
                        transport_code=claude_transport_code(reply)
                        exhausted=controller.transport(transport_code)
                        result.update(transport_error_code=transport_code,
                                      retryable=not exhausted,fatal_backend=exhausted)
                        if exhausted:result['error_type']='transport_exhausted'
                    elif retryable:controller.limited(delay)
                    raise ValueError('Claude '+code+'; no inline retry or fallback')
                if set(reply.get('modelUsage',{})) != {body['model']} or reply.get('num_turns')!=1:
                    raise ValueError('Unexpected model or number of turns')
                answer = reply.get('result','').strip()
                (folder/'response_text.txt').write_text(answer,encoding='utf-8')
                controller.success(slot)
                result.update(actual_provider=provider.response_name,http_status=200,fatal_backend=False,completion_confirmed=True)
                try:
                    raw=parse_json(answer,allow_fence=True)
                    if not isinstance(raw,dict):raise ValueError('Expected JSON object')
                except (ValueError,TypeError) as error:
                    raw=None
                    result['local_parse_warning']=type(error).__name__
                result['raw']=raw
        except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as exc:
            result['error'] = str(exc) if isinstance(exc,ValueError) and not isinstance(exc,json.JSONDecodeError) else type(exc).__name__
            if isinstance(exc,subprocess.TimeoutExpired) and result.get('inference_attempts')==1 and controller:
                try:
                    exhausted=controller.transport('ETIMEDOUT')
                    result.update(transport_error_code='ETIMEDOUT',retryable=not exhausted,
                                  fatal_backend=exhausted,error_type='transport_exhausted' if exhausted else 'connection')
                except (OSError,ValueError,subprocess.SubprocessError) as failure:
                    result.update(retryable=False,fatal_backend=True,rate_controller_error=type(failure).__name__)
            if isinstance(exc,ControllerError):result.update(retryable=False,fatal_backend=True)
            if controller and not result.get('retryable'):
                try:controller.fatal(result.get('http_status'),result.get('error_type','cli_failure'))
                except (OSError,ValueError,subprocess.SubprocessError) as failure:
                    result['rate_controller_error']=type(failure).__name__
        result.update(available_at_utc=now(),elapsed_seconds=time.monotonic()-start)
        save(output,result)
        return result
