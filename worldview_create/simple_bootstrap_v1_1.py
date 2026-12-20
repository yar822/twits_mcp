"""Isolated frozen entry point for the one-call constructor."""
import hashlib,json,sys
from pathlib import Path
def main():
    run=Path(sys.argv[1]).resolve();action=sys.argv[2];sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    manifest=run/'preparation_manifest.json'
    if sha(manifest)!=(run/'preparation_manifest.sha256').read_text().strip():raise ValueError('Manifest mismatch')
    for name,want in json.loads(manifest.read_text(encoding='utf-8'))['files'].items():
        path=(run/name).resolve()
        if not path.is_relative_to(run)or sha(path)!=want:raise ValueError('Frozen file changed: '+name)
    sys.path[:0]=[str(run/'runtime'),str(run/'runtime/src')]
    from worldview_create import simple_constructor_v1_1 as runner
    if action in ('verify','status'):result=runner.verify(run)
    elif action=='finalize':result=runner.finalize(run)
    else:
        import argparse
        p=argparse.ArgumentParser();p.add_argument('--key-file');p.add_argument('--resume',action='store_true');args=p.parse_args(sys.argv[3:])
        result=runner.process(run,action,Path(args.key_file).resolve()if args.key_file else None,resume=args.resume)
    print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
