from config.settings import *  # noqa: F401, F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Disable whitenoise manifest strictness in isolated test runs
CRAWLER_AUTO_SEED_FIXTURE = False
LIVE_SYNC_ON_STARTUP = False
