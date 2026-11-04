"""Publish cached SI/USD-RUB judgments without inference or Telegram access."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .mx_worldview_publish import publish as publish_multisource


def publish(source: Path, output: Path, project_root: Path):
    return publish_multisource(source, output, project_root, instrument='USDRUB')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--project-root', type=Path, default=Path.cwd())
    args = parser.parse_args()
    print(json.dumps(publish(args.source, args.output, args.project_root), indent=2))
