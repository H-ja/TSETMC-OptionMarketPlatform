"""
Django settings for TSETMC Options Tick-Data Platform (Phase 1).
Configured for PostgreSQL relational metadata + read-only DuckDB/Parquet analytics.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

load_dotenv(REPO_ROOT / ".env")


def _env_bool(key: str, default: bool) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


DEBUG = _env_bool("DJANGO_DEBUG", True)
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if DEBUG and not SECRET_KEY:
    # Development-only fallback. Production must supply a unique secret.
    SECRET_KEY = "local-development-only-insecure-secret-do-not-deploy"
elif not SECRET_KEY or SECRET_KEY == "local-development-only-insecure-secret-do-not-deploy":
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set to a unique secret when DJANGO_DEBUG=False")

ALLOWED_HOSTS = [
    h.strip()
    for h in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend").split(",")
    if h.strip()
]
if not DEBUG and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must contain explicit hosts in production")

_HAS_SPECTACULAR = importlib.util.find_spec("drf_spectacular") is not None
_HAS_WHITENOISE = importlib.util.find_spec("whitenoise") is not None

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    *(["drf_spectacular"] if _HAS_SPECTACULAR else []),
    "market.apps.MarketConfig",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    *(["whitenoise.middleware.WhiteNoiseMiddleware"] if _HAS_WHITENOISE else []),
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database configuration (PostgreSQL in Docker; optional SQLite fallback for isolated tests).
if _env_bool("USE_SQLITE_FOR_TESTS", False):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "test_db.sqlite3",
        }
    }
else:
    db_url = os.getenv("DATABASE_URL", "")
    parsed = urlparse(db_url) if db_url.startswith("postgres") else None
    db_password = (parsed.password if parsed else None) or os.getenv("POSTGRES_PASSWORD", "")
    if not DEBUG and (not db_password or db_password in {"postgres", "password", "local-only-not-for-production"}):
        raise ImproperlyConfigured("A strong POSTGRES_PASSWORD is required when DJANGO_DEBUG=False")
    if parsed:
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": parsed.path.lstrip("/") or os.getenv("POSTGRES_DB", "tsetmc_options"),
                "USER": parsed.username or os.getenv("POSTGRES_USER", "tsetmc_user"),
                "PASSWORD": db_password,
                "HOST": parsed.hostname or os.getenv("POSTGRES_HOST", "db"),
                "PORT": str(parsed.port or os.getenv("POSTGRES_PORT", "5432")),
                "CONN_MAX_AGE": 60,
                "CONN_HEALTH_CHECKS": True,
                "OPTIONS": {"connect_timeout": 5},
            }
        }
    else:
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": os.getenv("POSTGRES_DB", "tsetmc_options"),
                "USER": os.getenv("POSTGRES_USER", "tsetmc_user"),
                "PASSWORD": db_password,
                "HOST": os.getenv("POSTGRES_HOST", "db"),
                "PORT": os.getenv("POSTGRES_PORT", "5432"),
                "CONN_MAX_AGE": 60,
                "CONN_HEALTH_CHECKS": True,
                "OPTIONS": {"connect_timeout": 5},
            }
        }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Tehran"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# CORS & CSRF settings for React Vite dev & Nginx production origins
CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173",
    ).split(",")
    if origin.strip()
]
CORS_ALLOW_ALL_ORIGINS = False

_default_csrf_origins = set(CORS_ALLOWED_ORIGINS)
if DEBUG:
    _default_csrf_origins.update({"http://localhost:8000", "http://127.0.0.1:8000"})
_env_csrf_origins = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
CSRF_TRUSTED_ORIGINS = sorted(_default_csrf_origins | set(_env_csrf_origins))

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = _env_bool("SECURE_SSL_REDIRECT", not DEBUG)
SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = _env_bool("CSRF_COOKIE_SECURE", not DEBUG)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
if not DEBUG:
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", True)
    SECURE_HSTS_PRELOAD = _env_bool("SECURE_HSTS_PRELOAD", False)

# Django REST Framework
DRF_BROWSABLE_API = _env_bool("DRF_BROWSABLE_API", DEBUG)
ENABLE_API_DOCS = _env_bool("ENABLE_API_DOCS", DEBUG)

_DRF_RENDERERS = ["rest_framework.renderers.JSONRenderer"]
if DRF_BROWSABLE_API:
    _DRF_RENDERERS.append("rest_framework.renderers.BrowsableAPIRenderer")

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": _DRF_RENDERERS,
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
    **({"DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema"} if _HAS_SPECTACULAR else {}),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "TSETMC Options Analytics API",
    "DESCRIPTION": "Iranian Equity Options (TSETMC) Market Data, Analytics, Strategy & Tick-Data API",
    "VERSION": "1.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.getenv("DJANGO_LOG_LEVEL", "INFO"),
    },
}

# Shared Data Lake Paths
DATA_ROOT = Path(os.getenv("DATA_ROOT", str(REPO_ROOT / "data")))
RAW_DATA_DIR = Path(os.getenv("RAW_DATA_DIR", str(DATA_ROOT / "raw")))
PARQUET_DATA_DIR = Path(os.getenv("PARQUET_DATA_DIR", str(DATA_ROOT / "parquet")))
FIXTURES_DIR = Path(os.getenv("FIXTURES_DIR", str(DATA_ROOT / "fixtures")))
QUALITY_REPORTS_DIR = Path(os.getenv("QUALITY_REPORTS_DIR", str(DATA_ROOT / "quality")))
SNAPSHOT_DIR = Path(os.getenv("SNAPSHOT_DIR", str(DATA_ROOT / "snapshot")))
ML_ARTIFACTS_DIR = Path(os.getenv("ML_ARTIFACTS_DIR", str(DATA_ROOT / "ml")))

# Auto catch-up catchup policy when visitors open/refresh the website
AUTO_CATCHUP_ON_VISIT = _env_bool("AUTO_CATCHUP_ON_VISIT", True)
AUTO_CATCHUP_COOLDOWN_SECONDS = max(30, int(os.getenv("AUTO_CATCHUP_COOLDOWN_SECONDS", "300")))
AUTO_CATCHUP_MAX_DAYS = max(1, int(os.getenv("AUTO_CATCHUP_MAX_DAYS", "14")))
AUTO_RESTORE_SNAPSHOT = _env_bool("AUTO_RESTORE_SNAPSHOT", True)
