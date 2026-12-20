"""Run a fresh, subscription-authenticated Codex turn under Relay admission."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from llm_backend.files import save
from llm_backend.relay.client import Scheduler

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / 'llm_backend/config/codex_luna_low_v2.json'
MODELS = ('gpt-6-luna', 'gpt-6.1-terra', 'gpt-6.1-sol')


def command(cli, model, effort="low"):
    from llm_backend.efforts_v1 import validate
    validate("codex_cli", model, effort)
    if model not in MODELS:
        raise ValueError('Unsupported Codex Relay model')
    return [str(cli), '-a', 'never', 'exec', '--ignore-user-config',
            '--skip-git-repo-check', '--ephemeral', '--sandbox', 'read-only',
            '-c', 'model_provider="openai"', '-c', f'model_reasoning_effort="{effort}"',
            '-c', 'web_search="disabled"', '--model', model, '--json', '-']


def environment():
    # Use the local ChatGPT login and omit inherited API credentials and overrides.
    allowed = {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP',
               'USERNAME', 'USERDOMAIN', 'USERPROFILE', 'HOME', 'APPDATA', 'LOCALAPPDATA'}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def parse_events(events):
    terminal = [event for event in events if event['type'] in ('turn.completed', 'turn.failed')]
    if len(terminal) != 1 or terminal[0]['type'] != 'turn.completed':
        return None, None
    messages = [event['item']['text'] for event in events
                if event['type'] == 'item.completed' and event['item']['type'] == 'agent_message']
    return (messages[-1] if messages else None), terminal[0].get('usage')


def failure_outcome(events):
    for event in reversed(events):
        if event.get('type') != 'turn.failed':
            continue
        message = str(event.get('error', {}).get('message', '')).lower()
        if 'usage limit' in message or 'insufficient_quota' in message:
            return dict(kind='protected_stop', httpStatus=429, code='codex_quota')
        if re.search(r'\b(?:status|status code)\s*401\b', message):
            return dict(kind='protected_stop', httpStatus=401, code='codex_authentication')
        if re.search(r'\b(?:status|status code)\s*429\b', message):
            return dict(kind='rate_limited')
    return dict(kind='uncertain_delivery')


def run(prompt, output, *, model=None, timeout=300, admission_timeout=300,
        scheduler=None, run_cli=subprocess.run, effort=None):
    profile_bytes = PROFILE.read_bytes()
    profile = json.loads(profile_bytes)
    cli = Path(profile['cli_executable'])
    model = model or profile['model']
    effort = effort or profile["reasoning"]
    argv = command(cli, model, effort)
    if profile['backend'] != 'codex_cli' or profile['reasoning'] != 'low':
        raise ValueError('Invalid Codex Relay profile')
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    folder = output.with_name(output.name + '.audit')
    folder.mkdir(exist_ok=False)

    # This installation uses one local ChatGPT login. Both models and all
    # invocations on this workspace share the same admission gate.
    if scheduler is None:
        runtime = ROOT / 'llm_backend/runtime'
        gate = runtime / 'codex_cli/accounts' / hashlib.sha256(b'local-chatgpt-login').hexdigest()
        gate.mkdir(parents=True, exist_ok=True)
        scheduler = Scheduler(gate, endpoint=runtime / 'relay/endpoint.json')
    task = uuid.uuid4().hex
    result = dict(backend='codex_cli', model=model, reasoning=effort, task_id=task,
                  cli_executable=str(cli), profile_sha256=hashlib.sha256(profile_bytes).hexdigest(),
                  prompt_sha256=hashlib.sha256(prompt.encode('utf8')).hexdigest(),
                  delivery_status='not_sent', response=None)
    lease = None
    enqueue_attempted = False
    outcome = dict(kind='cancelled_before_send')
    stop = threading.Event()
    heartbeat_thread = None

    def heartbeat():
        while not stop.wait(10):
            try:
                scheduler.call('heartbeat', lease, 'codex_cli')
            except (ValueError, RuntimeError):
                (folder / 'heartbeat_failed').touch()

    try:
        if not cli.is_file():
            raise FileNotFoundError('Configured desktop Codex executable is unavailable')
        env = environment()
        with tempfile.TemporaryDirectory(prefix='twits_codex_') as work:
            auth = run_cli([str(cli), 'login', 'status'], cwd=work, env=env,
                           capture_output=True, text=True, encoding='utf8', timeout=30)
            if auth.returncode or 'Logged in using ChatGPT' not in auth.stdout + auth.stderr:
                raise ValueError('Codex requires a local ChatGPT login')
            scheduler.call('register', task, os.getpid(), 1)
            enqueue_attempted = True
            scheduler.call('enqueue', dict(id=task, jobId=task, eligibleAt=0))
            deadline = time.monotonic() + admission_timeout
            while time.monotonic() < deadline:
                admission = scheduler.call('admit', task)
                if admission['status'] == 'admitted':
                    lease = admission['lease']['id']
                    break
                if admission['status'] == 'protected_stop':
                    raise ValueError('Relay reports a protected Codex account stop')
                if admission['status'] == 'waiting_service_drain':
                    raise ValueError('Relay is draining')
                time.sleep(.2)
            if lease is None:
                raise TimeoutError('Codex Relay admission deadline')
            begun = scheduler.call('begin', lease, os.getpid())
            if begun['status'] != 'started':
                raise ValueError('Relay denied Codex lease start')
            result.update(relay=begun.get('relay'), lease_id=lease)
            save(folder / 'admission.json', result)
            heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
            heartbeat_thread.start()
            result['delivery_status'] = 'unknown'
            outcome = dict(kind='uncertain_delivery')
            proc = run_cli(argv, cwd=work, env=env, input=prompt, capture_output=True,
                           text=True, encoding='utf8', errors='replace', timeout=timeout)
            (folder / 'events.jsonl').write_text(proc.stdout, encoding='utf8')
            result['exit_code'] = proc.returncode
            events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
            if proc.returncode == 0:
                response, usage = parse_events(events)
                if response is not None:
                    result.update(delivery_status='completed', response=response, usage=usage)
                    outcome = dict(kind='http_complete')
                    try:
                        scheduler.call('healthy', lease)
                    except (OSError, ValueError, RuntimeError):
                        result['relay_health_unconfirmed'] = True
            if result['delivery_status'] == 'unknown':
                outcome = failure_outcome(events)
                if outcome['kind'] in ('protected_stop', 'rate_limited'):
                    result.update(delivery_status='provider_rejected',
                                  code=outcome.get('code', 'codex_rate_limit'))
                result['error'] = 'Codex CLI did not produce a confirmed final answer'
    except subprocess.TimeoutExpired as exc:
        result['error'] = 'Codex CLI timed out'
        if result['delivery_status'] == 'unknown' and exc.stdout:
            data = exc.stdout if isinstance(exc.stdout, bytes) else exc.stdout.encode('utf8')
            (folder / 'events.partial.jsonl').write_bytes(data)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        result['error'] = str(exc) if result['delivery_status'] == 'not_sent' else type(exc).__name__
    finally:
        stop.set()
        if heartbeat_thread:
            heartbeat_thread.join(timeout=36)
        try:
            if lease:
                scheduler.call('release', lease, outcome)
            elif enqueue_attempted:
                scheduler.call('cancel', task)
        except (OSError, ValueError, RuntimeError):
            result['relay_cleanup_unconfirmed'] = True
        result['relay_outcome'] = outcome
        save(output, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=MODELS, help='Defaults to gpt-6-luna at Low reasoning.')
    parser.add_argument('--effort', default=None)
    parser.add_argument('--output', required=True)
    parser.add_argument('--timeout', type=int, default=300)
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error('--timeout must be positive')
    prompt = sys.stdin.read()
    if not prompt.strip():
        parser.error('Supply a prompt on stdin')
    result = run(prompt, args.output, model=args.model, effort=args.effort, timeout=args.timeout)
    if result['delivery_status'] != 'completed':
        print(result.get('error', 'Codex turn failed'), file=sys.stderr)
        return 1
    print(result['response'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
