"""Compatibility alias for llm_backend.rate_limit."""
import sys as _sys
from ._llm_backend_compat import canonical_module as _canonical_module
_sys.modules[__name__] = _canonical_module("llm_backend.rate_limit")
