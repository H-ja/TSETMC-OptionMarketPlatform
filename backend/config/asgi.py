"""ASGI config for TSETMC Options Platform."""
import os
import sys
from pathlib import Path
from django.core.asgi import get_asgi_application

repo_root = Path(__file__).resolve().parent.parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_asgi_application()
