"""Development settings: SQLite by default, no PostgreSQL needed."""
from .base import *  # noqa: F401,F403
from .base import BASE_DIR, env, env_bool, env_list

DEBUG = env_bool("DJANGO_DEBUG", True)
SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-key-do-not-use-in-production")
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver,[::1]")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": env("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
        "OPTIONS": {
            # Take the write lock when a transaction starts so that
            # read-then-write transactions cannot fail halfway with "database is locked".
            "transaction_mode": "IMMEDIATE",
            "timeout": 20,
        },
        # A file-backed test database so threaded concurrency tests really contend for locks.
        "TEST": {"NAME": str(BASE_DIR / "test_db.sqlite3")},
    }
}

# Optional: run the *development* settings against PostgreSQL (used for the
# PostgreSQL concurrency tests) by setting DB_ENGINE=postgresql.
if env("DB_ENGINE", "sqlite").lower().startswith("postgres"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("DB_NAME", "pravarthana"),
            "USER": env("DB_USER", "postgres"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": env("DB_HOST", "localhost"),
            "PORT": env("DB_PORT", "5432"),
        }
    }

BASE_DIR.joinpath("staticfiles").mkdir(exist_ok=True)  # silences the WhiteNoise "no directory" warning

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
