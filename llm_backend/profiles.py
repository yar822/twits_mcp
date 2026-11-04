"""Explicit packaged policy profiles. No profile is selected on import."""
import json
from pathlib import Path

CONFIG = Path(__file__).parent / 'config'


def load_profile(path, *, backend=None):
    path = Path(path).resolve()
    value = json.loads(path.read_text(encoding='utf8'))
    selected = value.get('backend')
    # Historical OpenRouter policy copies omitted the backend field.
    if selected is None and path.name == 'worldview_harness_policy.json':
        selected = 'openrouter'
    if selected not in ('openrouter', 'zcode_cli', 'claude_cli'):
        raise ValueError('Policy must explicitly identify its backend')
    if backend is not None and selected != backend:
        raise ValueError('Backend differs from explicit policy; no fallback')
    return {**value, 'backend': selected}
