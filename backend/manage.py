#!/usr/bin/env python
"""Django administrative utility for the TSETMC Options Tick-Data Platform."""
import os
import sys
from pathlib import Path


def main() -> None:
    """Run administrative tasks."""
    # Ensure repository root (/app) is importable so `crawler` and `etl` packages resolve
    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
