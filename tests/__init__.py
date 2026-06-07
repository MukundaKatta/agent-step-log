"""Test package bootstrap.

This project uses a ``src/`` layout. When the suite is run directly from a
checkout with::

    python3 -m unittest discover -s tests

the ``src`` directory is not on ``sys.path``, so importing ``agent_step_log``
would fail unless the package has been installed (e.g. ``pip install -e .``).

To keep the tests runnable straight from a clone with zero install steps and
no third-party dependencies, prepend the repository's ``src`` directory to
``sys.path`` here. If the package is already importable (because it was
installed), this is harmless.
"""

import os
import sys

_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
