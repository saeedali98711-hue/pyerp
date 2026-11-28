"""PyERP addons package."""
import os
import sys

# ensure project root on path so `import modules.<name>` works
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)