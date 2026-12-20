"""One native Claude invocation under a Relay lease; no legacy admission gate."""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from llm_backend.adapters.claude import subscription_environment
from llm_backend.relay_backend_v8 import verify
from llm_backend.relay_backend_v1 import MODELS
from llm_backend.files import now, save
from llm_backend.parsing import parse_json
from llm_backend.prompt_layout import cache_metrics
from llm_backend.rate_limit import claude_failure


@dataclass
class ClaudeCLI:
    binding: dict
    scheduler: object
    scheduler_lease: str
    run_cli: object = subprocess.run
    account_file: object = None

    def __call__(self, job):
        body, provider, _, output, timeout, _, context = job
        if provider.slug != 'claude-cli' or body['model'] != self.binding['model'] or body['reasoning_effort'] != self.binding['reasoning']:
            raise ValueError('Unsupported Claude Relay request')
        output = Path(output); folder = output.with_suffix('')
        folder.mkdir(parents=True, exist_ok=False)
        started = time.monotonic(); stop = threading.Event(); beat = None
        begun = False; launched = False; answer = ''; metadata = {}; reply = None
        result = dict(context, body=body, raw=None, backend='claude_cli',
            actual_transport='claude-cli-relay/v2', cli_executable=self.binding['cli_executable'],
            worker_pid=os.getpid(), started_at_utc=now(), delivery_status='not_sent',
            inference_request_count_basis='native_cli_invocations_not_wire_requests',
            http_status_basis='normalized_native_cli_result',
            http_status=None, code=None, retryable=False, fatal_backend=False,
            inference_requests=0, connection_attempts=0, retry_after_seconds=0,
            usage=dict(cost=0., cost_basis='subscription_quota_unreported'),
            subscription_quota_delta=None)
        outcome = dict(kind='cancelled_before_send')
        def audit(event, **details):
            with (folder/'audit.jsonl').open('a', encoding='utf8') as stream:
                stream.write(json.dumps(dict(atUtc=now(), event=event, **details))+'\n')
        def heartbeat():
            while not stop.wait(10):
                try:self.scheduler.call('heartbeat', self.scheduler_lease, 'claude_cli')
                except Exception:audit('heartbeat_failed')
        try:
            verify(self.binding, account_file=self.account_file)
            env = subscription_environment()
            cli = self.binding['cli_executable']
            with tempfile.TemporaryDirectory(prefix='twits_claude_relay_') as work:
                auth = self.run_cli([cli,'auth','status'], cwd=work, env=env,
                    capture_output=True, text=True, encoding='utf8', timeout=min(30, timeout))
                status = json.loads(auth.stdout)
                if (auth.returncode or status.get('loggedIn') is not True or status.get('authMethod') != 'claude.ai'
                    or status.get('apiProvider') != 'firstParty' or status.get('subscriptionType') != 'pro'):
                    result.update(fatal_backend=True, code='authentication', http_status=401)
                    outcome = dict(kind='protected_stop', httpStatus=401, code='claude_authentication')
                    raise ValueError('Claude subscription authentication failed')
                messages = body['messages']
                if [m['role'] for m in messages] != ['system','user']:
                    raise ValueError('Require explicit system and user messages')
                system = Path(work)/'system.txt'; system.write_text(messages[0]['content'], encoding='utf8')
                command = [cli,'-p','--output-format','json','--model',body['model'],
                    '--effort',body['reasoning_effort'],'--tools','','--disable-slash-commands',
                    '--strict-mcp-config','--mcp-config','{"mcpServers":{}}',
                    '--setting-sources','','--settings','{"disableAllHooks":true}',
                    '--no-session-persistence','--system-prompt-file',str(system),'--max-turns','1']
                admission = self.scheduler.call('begin', self.scheduler_lease, os.getpid())
                if admission['status'] != 'started':
                    result['admission_denied'] = True; audit('admission_denied', status=admission['status'])
                else:
                    begun = True; result['relay'] = admission.get('relay')
                    beat = threading.Thread(target=heartbeat, daemon=True); beat.start()
                    # From this point a crash is uncertain, even if subprocess launch fails.
                    launched = True; result.update(delivery_status='unknown', inference_requests=1, connection_attempts=1)
                    outcome = dict(kind='uncertain_delivery')
                    audit('model_request', model=body['model'], effort=body['reasoning_effort'], relay=admission.get('relay'),
                          schedulerLease=self.scheduler_lease, admissionUnit='cli_invocation')
                    proc = self.run_cli(command, input=messages[1]['content'], cwd=work, env=env,
                        capture_output=True, text=True, encoding='utf8', errors='replace', timeout=timeout)
                    # Persist stdout unchanged before parsing, including malformed CLI envelopes.
                    (folder/'cli_stdout.txt').write_text(proc.stdout, encoding='utf8')
                    reply = json.loads(proc.stdout)
                    save(folder/'cli_result.json', reply)
                    answer = reply.get('result','') if isinstance(reply.get('result',''), str) else ''
                    metadata = dict(stop_reason=reply.get('stop_reason'), usage=reply.get('usage',{}))
                    result['exit_code'] = proc.returncode
                    if (not proc.returncode and not reply.get('is_error') and reply.get('stop_reason') == 'end_turn'
                        and set(reply.get('modelUsage',{})) == {body['model']} and reply.get('num_turns') == 1):
                        result.update(http_status=200, delivery_status='http_response_received', completion_confirmed=True)
                        outcome = dict(kind='http_complete')
                        try:
                            raw = parse_json(answer, allow_fence=True)
                            if isinstance(raw, dict):result['raw'] = raw
                        except (ValueError, TypeError):result['local_parse_warning'] = True
                        # Complete malformed JSON remains a local correction target.
                        result['cache_metrics'] = cache_metrics(reply.get('usage',{}), shape='anthropic')
                        usage=reply.get('usage',{})
                        result['usage'].update(prompt_tokens=usage.get('input_tokens',0),
                            completion_tokens=usage.get('output_tokens',0),cached_input_tokens=usage.get('cache_read_input_tokens',0))
                    else:
                        code, retryable, delay = claude_failure(reply)
                        result.update(code=code, retry_after_seconds=delay)
                        if (code == 'rate_limit' and reply.get('is_error') is True
                            and reply.get('stop_reason') != 'end_turn'
                            and reply.get('usage',{}).get('output_tokens',0) == 0):
                            # Native error diagnostic remains verbatim in cli_result/stdout.
                            answer = ''
                            result.update(http_status=429, code='1302', delivery_status='http_response_received', retryable=True)
                            outcome = dict(kind='rate_limited', retryAfterMs=delay*1000)
                        elif code in ('quota','backend_failure') and (code == 'quota' or reply.get('api_error_status') in (401,402,403)):
                            result.update(http_status=reply.get('api_error_status') or 429, fatal_backend=True,
                                          delivery_status='http_response_received')
                            outcome = dict(kind='protected_stop', httpStatus=result['http_status'], code=code)
                        elif reply.get('api_error_status') == 400:
                            result.update(http_status=400, delivery_status='http_response_received', code='claude_request_rejected')
                            outcome = dict(kind='http_complete', httpStatus=400)
                        elif isinstance(reply.get('api_error_status'),int) and reply['api_error_status'] >= 500:
                            try:delay=float(reply.get('retry_after_seconds',reply.get('retry_after',0)))
                            except (TypeError,ValueError):delay=0
                            if not math.isfinite(delay) or not 0<=delay<=86400:delay=0
                            result.update(http_status=reply['api_error_status'], delivery_status='http_response_received')
                            result['retry_after_seconds']=delay
                            outcome = dict(kind='server_cooldown', retryAfterMs=delay*1000)
                        # Unknown errors and partial/native timeouts have no unsent proof.
                    if result['delivery_status'] == 'http_response_received':
                        audit('model_response', status=result['http_status'], code=result['code'])
                        audit('response_finished')
        except Exception as exc:
            result['error'] = type(exc).__name__
            if not launched:
                # Local executable/account validation is a job preflight failure,
                # not evidence of network delivery or a new provider quota stop.
                result.update(preflight_failed=True, fatal_backend=True,
                              http_status=result.get('http_status') or 403,
                              code=result.get('code') or 'claude_preflight')
            if isinstance(exc, subprocess.TimeoutExpired):
                result['timed_out'] = True
                if launched and exc.stdout:
                    partial = exc.stdout.decode('utf8',errors='replace') if isinstance(exc.stdout,bytes) else exc.stdout
                    (folder/'cli_stdout.partial.txt').write_text(partial, encoding='utf8')
            audit('cli_failure', error_type=type(exc).__name__, safePreSend=not launched)
        finally:
            stop.set()
            if beat:beat.join(timeout=36)
            # Release even preflight-failed reservations; protected auth stops are account scoped.
            try:self.scheduler.call('release', self.scheduler_lease, outcome)
            except Exception:result['relay_release_pending'] = True; audit('release_unconfirmed')
            (folder/'response_text.txt').write_text(answer, encoding='utf8')
            save(folder/'response_metadata.json', metadata)
            (folder/'stderr.redacted.txt').write_text('Native Claude CLI; stderr not exported.\n', encoding='utf8')
        result.update(relay_outcome=outcome, available_at_utc=now(), elapsed_seconds=time.monotonic()-started)
        save(output, result)
        return result
