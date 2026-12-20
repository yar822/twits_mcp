"""Execute one frozen Judge request using its existing Codex Relay lease."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from .codex_relay_v1 import command, environment, failure_outcome, parse_events
from ..files import now, save
from ..parsing import parse_json
from ..prompt_layout import cache_metrics
from ..relay_backend_v7 import verify


@dataclass
class CodexConstruction:
    binding: dict
    scheduler: object
    scheduler_lease: str
    run_cli: object = subprocess.run

    def __call__(self, job):
        body, provider, _, output, timeout, _, context = job
        if (provider.slug != 'codex-cli' or body['model'] != self.binding['model']
                or body['reasoning_effort'] != 'medium'):
            raise ValueError('Request differs from the frozen Sol Medium binding')
        output = Path(output)
        folder = output.with_suffix('')
        folder.mkdir(parents=True, exist_ok=False)
        started = time.monotonic()
        stop = threading.Event()
        beat = None
        launched = False
        answer = ''
        metadata = {}
        outcome = dict(kind='cancelled_before_send')
        result = dict(context, body=body, backend='codex_cli', raw=None,
                      actual_transport='codex-construction-relay/v1', model=body['model'],
                      reasoning='medium', cli_executable=self.binding['cli_executable'],
                      worker_pid=os.getpid(), started_at_utc=now(), delivery_status='not_sent',
                      http_status=None, http_status_basis='normalized_native_cli_result',
                      code=None, retryable=False, fatal_backend=False, inference_requests=0,
                      connection_attempts=0, usage=dict(cost_basis='subscription_quota_unreported'))

        def audit(event, **details):
            with (folder / 'audit.jsonl').open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(dict(atUtc=now(), event=event, **details)) + '\n')

        def heartbeat():
            while not stop.wait(10):
                try:
                    self.scheduler.call('heartbeat', self.scheduler_lease, 'codex_cli')
                except Exception:
                    audit('heartbeat_failed')

        try:
            verify(self.binding)
            cli = self.binding['cli_executable']
            with tempfile.TemporaryDirectory(prefix='twits_judge_terra_') as work:
                auth = self.run_cli([cli, 'login', 'status'], cwd=work, env=environment(),
                                    capture_output=True, text=True, encoding='utf-8', timeout=30)
                if auth.returncode or 'Logged in using ChatGPT' not in auth.stdout + auth.stderr:
                    result.update(http_status=401, code='codex_authentication', fatal_backend=True)
                    outcome = dict(kind='protected_stop', httpStatus=401, code='codex_authentication')
                    raise ValueError('Codex subscription login unavailable')
                begun = self.scheduler.call('begin', self.scheduler_lease, os.getpid())
                if begun['status'] != 'started':
                    raise ValueError('Relay denied the reserved Codex lease')
                result['relay'] = begun.get('relay')
                beat = threading.Thread(target=heartbeat, daemon=True)
                beat.start()
                messages = body['messages']
                prompt = (context['request_preamble'] + '\n\nSYSTEM INSTRUCTIONS\n'
                          + messages[0]['content'] + '\n\nHEADLINE INPUT\n' + messages[1]['content'])
                argv = command(cli, body['model'])
                argv[argv.index('model_reasoning_effort="low"')] = 'model_reasoning_effort="medium"'
                launched = True
                result.update(delivery_status='unknown', inference_requests=1, connection_attempts=1)
                outcome = dict(kind='uncertain_delivery')
                audit('model_request', model=body['model'], effort='medium', relay=result['relay'],
                      schedulerLease=self.scheduler_lease, admissionUnit='cli_invocation')
                proc = self.run_cli(argv, input=prompt, cwd=work, env=environment(),
                                    capture_output=True, text=True, encoding='utf-8',
                                    errors='replace', timeout=timeout)
                (folder / 'events.jsonl').write_text(proc.stdout, encoding='utf-8')
                result['exit_code'] = proc.returncode
                events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
                answer, usage = parse_events(events) if proc.returncode == 0 else (None, None)
                if answer is not None:
                    result.update(http_status=200, delivery_status='http_response_received',
                                  completion_confirmed=True)
                    outcome = dict(kind='http_complete')
                    metadata = dict(stop_reason='end_turn', usage=usage)
                    result['cache_metrics'] = cache_metrics(dict(
                        prompt_tokens=(usage or {}).get('input_tokens'),
                        prompt_tokens_details={'cached_tokens': (usage or {}).get('cached_input_tokens')}
                    ), shape='openrouter')
                    result['usage'].update(prompt_tokens=(usage or {}).get('input_tokens'),
                                           completion_tokens=(usage or {}).get('output_tokens'),
                                           cached_input_tokens=(usage or {}).get('cached_input_tokens'))
                    try:
                        parsed = parse_json(answer, allow_fence=True)
                        if isinstance(parsed, dict):
                            result['raw'] = parsed
                    except (ValueError, TypeError):
                        result['local_parse_warning'] = True
                    audit('model_response', status=200, code=None)
                    audit('response_finished')
                else:
                    answer = ''
                    outcome = failure_outcome(events)
                    if outcome['kind'] == 'protected_stop':
                        result.update(http_status=outcome['httpStatus'], code=outcome['code'],
                                      fatal_backend=True, delivery_status='http_response_received')
                    elif outcome['kind'] == 'rate_limited':
                        result.update(http_status=429, code='1302', retryable=True,
                                      delivery_status='http_response_received')
                        outcome['retryAfterMs'] = 10000
                    audit('model_response', status=result['http_status'], code=result['code'])
        except Exception as exc:
            result['error'] = type(exc).__name__
            if not launched:
                result.update(preflight_failed=True, fatal_backend=True,
                              http_status=result['http_status'] or 403,
                              code=result['code'] or 'codex_preflight')
            if isinstance(exc, subprocess.TimeoutExpired):
                result['timed_out'] = True
                if exc.stdout:
                    partial = exc.stdout.decode('utf-8', errors='replace') if isinstance(exc.stdout, bytes) else exc.stdout
                    (folder / 'events.partial.jsonl').write_text(partial, encoding='utf-8')
            audit('cli_failure', error_type=type(exc).__name__, safePreSend=not launched)
        finally:
            stop.set()
            if beat:
                beat.join(timeout=36)
            try:
                self.scheduler.call('release', self.scheduler_lease, outcome)
            except Exception:
                result['relay_release_pending'] = True
            (folder / 'response_text.txt').write_text(answer, encoding='utf-8')
            save(folder / 'response_metadata.json', metadata)
            (folder / 'stderr.redacted.txt').write_text('Native Codex CLI.\n', encoding='utf-8')
        result.update(relay_outcome=outcome, available_at_utc=now(), elapsed_seconds=time.monotonic() - started)
        save(output, result)
        return result
