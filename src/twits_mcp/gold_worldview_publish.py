"""Publish completed cached USD Gold judgments; no inference or Telegram access."""
import argparse
import json
from pathlib import Path

from .mx_worldview_publish import publish as publish_cached


def publish(source: Path, output: Path, project_root: Path):
    return publish_cached(source,output,project_root,instrument='GC1!')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--project-root',type=Path,default=Path.cwd())
    args=parser.parse_args()
    print(json.dumps(publish(args.source,args.output,args.project_root),indent=2))
