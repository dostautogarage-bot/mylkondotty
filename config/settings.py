"""All project settings, in one file.

ONE FLAG switches everything - put it in a ".env" file next to manage.py (the file is git-ignored):

    PRODUCTION=false  (default, laptop)  -> SQLite, debug on, plain http
    PRODUCTION=true   (server)           -> PostgreSQL, debug off, https

On the server the .env file needs  DJANGO_SECRET_KEY  and  DB_PASSWORD;  DB_NAME / DB_USER / DB_HOST / DB_PORT
are optional (defaults: pravarthana / pravarthana / 127.0.0.1 / 5432).
"""
import os
from pathlib import Path

from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent

try:  # python-dotenv reads .env (installed from requirements.txt)
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:  # pragma: no cover
    pass

PRODUCTION = os.environ.get("PRODUCTION", "false").strip().lower() in {"1", "true", "yes", "on"}

# ---------------------------------------------------------------- Server details (used when PRODUCTION=true)
DOMAIN = "mylkondottyconstituency.com"
# Database: defaults below, each can be overridden in .env (DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT).
DB_NAME = os.environ.get("DB_NAME", "pravarthana")
DB_USER = os.environ.get("DB_USER", "pravarthana")
DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = os.environ.get("DB_PORT", "5432")

# Android TWA / APK (Digital Asset Links at /.well-known/assetlinks.json)
ANDROID_PACKAGE_NAME = os.environ.get("ANDROID_PACKAGE_NAME", "com.mylkondottyconstituency.twa")
ANDROID_SHA256_FINGERPRINTS = [
    fp.strip()
    for fp in os.environ.get("ANDROID_SHA256_FINGERPRINTS", "").split(",")
    if fp.strip()
]

# ---------------------------------------------------------------- Core
DEBUG = not PRODUCTION
if PRODUCTION:
    SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]  # required on the server (KeyError = not set in .env)
    ALLOWED_HOSTS = [DOMAIN, f"www.{DOMAIN}"]
    CSRF_TRUSTED_ORIGINS = [f"https://{DOMAIN}", f"https://www.{DOMAIN}"]
else:
    SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver", "[::1]"]
    CSRF_TRUSTED_ORIGINS = []

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "accounts",
    "tickets",
    "collection",
    "notifications",
    "dashboard",
    "search",
    "reports",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.NoCacheHTMLMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.i18n",
                "core.context_processors.site",
                "notifications.context_processors.unread_notifications",
            ],
        },
    },
]

# ---------------------------------------------------------------- Database
if PRODUCTION:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": DB_NAME,
            "USER": DB_USER,
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": DB_HOST,
            "PORT": DB_PORT,
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            # Take the write lock when a transaction starts, so read-then-write transactions
            # cannot fail halfway with "database is locked".
            "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20},
            # A file-backed test database so the threaded concurrency tests really contend for locks.
            "TEST": {"NAME": BASE_DIR / "test_db.sqlite3"},
        }
    }

# ---------------------------------------------------------------- Users / login
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
AUTH_PASSWORD_VALIDATORS = []  # no password restrictions (a password is still required)
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "accounts:login"

# Users stay logged in on several devices; a one-year cookie refreshed on every request.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 365
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "core.views.csrf_failure"

# ---------------------------------------------------------------- Language / time
LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("ml", "മലയാളം")]
LOCALE_PATHS = [BASE_DIR / "locale"]
LANGUAGE_COOKIE_NAME = "pf_language"
LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = False

# ---------------------------------------------------------------- Static & media files
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"  # filled on the server by `manage.py collectstatic`
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        if PRODUCTION
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}
if not PRODUCTION:
    STATIC_ROOT.mkdir(exist_ok=True)  # silences the WhiteNoise "no directory" warning
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------- Security (server only)
if PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # nginx sends X-Forwarded-Proto
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    X_FRAME_OPTIONS = "DENY"
    LOGGING = {
        "version": 1,
        "disable_existing_loggers": False,
        "handlers": {"console": {"class": "logging.StreamHandler"}},
        "root": {"handlers": ["console"], "level": "INFO"},
    }

# ---------------------------------------------------------------- App
# Default number of coupons for a fresh install; the live value is ``SiteSettings.total_coupons``.
TOTAL_TICKETS = 30000
TICKET_NUMBER_WIDTH = 5
PAGE_SIZE = 25

MESSAGE_TAGS = {
    40: "danger",  # messages.ERROR -> bootstrap "danger"
}
