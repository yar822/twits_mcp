"""Compatibility import and CLI for worldview_judge.harness."""
import sys as _sys
from ._llm_backend_compat import canonical_module as _canonical_module
_implementation = _canonical_module('worldview_judge.harness')
if __name__ == '__main__':
    _implementation.main()
else:
    _sys.modules[__name__] = _implementation
