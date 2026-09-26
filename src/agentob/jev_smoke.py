"""Live JevEditorial smoke entrypoint.

From the repo root, with ``TYPESAFE_API_KEY`` set in the environment (do not
commit the key)::

    python -m agentob.jev_smoke
"""

from __future__ import annotations

from agentob.engines.jev_editorial import main

if __name__ == "__main__":
    raise SystemExit(main())
