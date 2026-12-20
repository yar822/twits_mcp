"""Isolated frozen construction bootstrap. Verify all copied code before imports."""
import hashlib
import json
from pathlib import Path
import sys


def main():
    run = Path(sys.argv[1]).resolve()
    action = sys.argv[2]
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = run / 'preparation_manifest.json'
    if sha(manifest) != (run / 'preparation_manifest.sha256').read_text().strip():
        raise ValueError('Preparation manifest hash mismatch')
    for name, expected in json.loads(manifest.read_text(encoding='utf-8'))['files'].items():
        path = (run / name).resolve()
        if not path.is_relative_to(run) or sha(path) != expected:
            raise ValueError('Frozen construction file changed: ' + name)
    sys.path[:0] = [str(run / 'runtime'), str(run / 'runtime/src')]
    from worldview_create import construction_oil_v1 as runner
    if action in ('verify', 'status'):
        result = runner.verify(run)
        if action == 'status':
            out = run / 'outputs'
            result['stages'] = {stage: (out / (stage + '_intent.json')).is_file() for stage in ('construct','refine')}
            result['worldview_saved'] = (out / 'worldview.json').is_file()
    elif action == 'finalize':
        result = runner.finalize(run)
    else:
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument('--key-file')
        parser.add_argument('--resume', action='store_true')
        args = parser.parse_args(sys.argv[3:])
        if action not in ('construct', 'refine'):
            raise ValueError('Unknown construction action')
        result = runner.process(run, action, Path(args.key_file).resolve() if args.key_file else None, resume=args.resume)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
