"""Resolve the canonical package for installed and legacy src-only consumers."""
import importlib
from pathlib import Path
import sys


def canonical_module(name):
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as error:
        package = name.split('.')[0]
        if error.name != package or package not in ('llm_backend','worldview_judge'):
            raise
        # Older research scripts add only this checkout's src/ to sys.path.
        # An installed wheel resolves normally and never needs this branch.
        checkout = Path(__file__).resolve().parents[2]
        if not (checkout/package/'__init__.py').is_file():
            raise
        if str(checkout) not in sys.path:
            sys.path.insert(0,str(checkout))
        return importlib.import_module(name)
