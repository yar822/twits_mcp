"""The two user-editable duplicate-filter parameters; all other rules are code."""
import json
import math
from pathlib import Path


SETTINGS_PATH = Path(__file__).resolve().parents[2] / 'config' / 'filter_duplicate.json'


def load_duplicate_settings(path=None):
    path = Path(path) if path is not None else SETTINGS_PATH
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'Duplicate setting: {key}')
            result[key] = value
        return result
    data = json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique_pairs)
    if not isinstance(data, dict) or set(data) != {'threshold_percent', 'window_minutes'}:
        raise ValueError('filter_duplicate.json requires only threshold_percent and window_minutes')
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f'{key} must be a finite number')
    if not 0 < data['threshold_percent'] <= 100 or data['window_minutes'] <= 0:
        raise ValueError('threshold_percent must be in (0,100]; window_minutes must be positive')
    return {'threshold': data['threshold_percent'] / 100,
            'window_minutes': data['window_minutes']}
