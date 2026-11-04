"""Shared UTC timestamps and atomic request records; no backend dependency."""
from datetime import datetime, timezone
import hashlib
import json
import os
import time
from pathlib import Path

def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f'.{os.getpid()}.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    # Windows readers/antivirus can briefly deny an otherwise valid rename.
    # Retry the same atomic replacement, never truncate the committed file.
    for attempt in range(9):
        try:
            temp.replace(path)
            break
        except PermissionError:
            if attempt == 8:
                raise
            time.sleep(min(0.025 * 2**attempt, 0.4))

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
