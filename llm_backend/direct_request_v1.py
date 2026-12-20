"""One explicitly selected direct Z.ai request through the shared Relay gate."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import uuid

from .execution_v7 import ExecutionConfig, execute
from .files import save
from .relay_backend_v9 import freeze, key_path
from .relay_stage_transport_v9 import ZCodeCLI
from .relay_transport import resolve_transport
from .relay.provider_policy import resolve

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True, choices=('GLM-5.3', 'GLM-5.3-Flash', 'GLM-5.4'))
    parser.add_argument('--reasoning', default='low', choices=('low', 'high', 'max'))
    parser.add_argument('--transport', choices=('python_api', 'zcode_node'))
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--timeout', type=int, default=120)
    args = parser.parse_args()
    prompt = sys.stdin.read()
    if not prompt.strip():
        parser.error('Supply a prompt on stdin')
    config = ExecutionConfig(backend='zcode_cli', model=args.model, provider_slug='zcode-cli',
        provider_response_name='Z.ai via ZCode CLI', reasoning_effort=args.reasoning,
        timeout_seconds=args.timeout)
    binding = freeze(dict(backend='zcode_cli', model=args.model, reasoning=args.reasoning))
    transport = resolve_transport(args.transport)
    policy = resolve(ROOT, 'zcode_cli')
    messages = [dict(role='system', content='Follow the user instructions and return the requested JSON.'),
                dict(role='user', content=prompt)]
    run = args.run.resolve()
    run.mkdir(parents=True, exist_ok=False)
    job_id = 'direct-' + uuid.uuid4().hex
    # Freeze the selected transport and evidence before admission. Credentials remain external.
    protocol = dict(model=args.model, reasoning=args.reasoning, transport=transport,
        binding=binding, policy=policy, timeout_seconds=args.timeout, messages=messages,
        modules={name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                 for name in ('execution_v7.py', 'relay_backend_v9.py', 'relay_transport_v9.py',
                              'relay_stage_transport_v9.py', 'efforts_v2.py')})
    save(run / 'protocol.json', protocol)
    adapter = ZCodeCLI(binding=binding, runtime=str(ROOT / 'llm_backend/runtime'),
        scheduler_policy=policy, job_id=job_id, transport=transport, max_connect_attempts=1)
    try:
        result = execute(config, messages, root=run, provenance=dict(job_id=job_id),
            key_file=key_path(binding, ROOT), transport=adapter)
    except Exception as exc:
        # Keep provider details in the request audit, never print credential-bearing exceptions.
        print(type(exc).__name__ + '; inspect the run audit.', file=sys.stderr)
        return 1
    save(run / 'result.json', result.record)
    print(json.dumps(result.record['attempt'].get('raw'), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
