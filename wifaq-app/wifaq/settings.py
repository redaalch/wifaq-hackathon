import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
ON_VERCEL = os.environ.get("VERCEL") == "1"
HOSTED_DEMO = os.environ.get("WIFAQ_HOSTED_DEMO") == "1"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
DEBUG = not (ON_VERCEL or HOSTED_DEMO) and os.environ.get("WIFAQ_DEBUG", "1") == "1"
DEMO_MODE = DEBUG or HOSTED_DEMO
DEMO_BANKING = DEMO_MODE and os.environ.get("WIFAQ_DEMO_BANKING", "1") == "1"
DEMO_DISPUTES = DEMO_MODE
DEMO_VERIFICATION_DOCUMENTS = DEMO_MODE
BUSINESS_VERIFICATION = os.environ.get("WIFAQ_BUSINESS_VERIFICATION", "1" if DEMO_MODE else "0") == "1"
REQUIRE_BUSINESS_VERIFICATION = BUSINESS_VERIFICATION and os.environ.get(
    "WIFAQ_REQUIRE_BUSINESS_VERIFICATION", "1" if HOSTED_DEMO else "0",
) == "1"
SECRET_KEY = (
    os.environ.get("WIFAQ_SECRET_KEY", "wifaq-local-development-only")
    if DEBUG else os.environ["WIFAQ_SECRET_KEY"]
)
ALLOWED_HOSTS = [
    host.strip() for host in os.environ.get("WIFAQ_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]").split(",")
    if host.strip()
]
if ON_VERCEL:
    ALLOWED_HOSTS.extend(
        os.environ[name] for name in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL")
        if os.environ.get(name)
    )
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
ROOT_URLCONF = "wifaq.urls"
WSGI_APPLICATION = "wifaq.wsgi.application"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "accounts",
    "marketplace",
    "orders",
    "banking",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
            "wifaq.context_processors.hosted_demo",
    ]},
}]
database_url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
if database_url:
    import dj_database_url

    database = dj_database_url.parse(database_url, conn_max_age=0)
    if database["ENGINE"] != "django.db.backends.postgresql":
        raise ImproperlyConfigured("DATABASE_URL must use PostgreSQL.")
    database["DISABLE_SERVER_SIDE_CURSORS"] = True
    if ON_VERCEL or HOSTED_DEMO:
        database.setdefault("OPTIONS", {}).setdefault("sslmode", "require")
elif ON_VERCEL or HOSTED_DEMO:
    raise ImproperlyConfigured("Connect a PostgreSQL database before deploying Wifaq.")
else:
    database = {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("WIFAQ_DB_PATH", BASE_DIR / "wifaq.sqlite3"),
    }
DATABASES = {"default": database}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{validator}"}
    for validator in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "workspace"
LOGOUT_REDIRECT_URL = "home"
if HOSTED_DEMO:
    default_email_backend = "django.core.mail.backends.dummy.EmailBackend"
elif DEBUG:
    default_email_backend = "django.core.mail.backends.console.EmailBackend"
else:
    default_email_backend = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_BACKEND = os.environ.get("WIFAQ_EMAIL_BACKEND", default_email_backend)
EMAIL_HOST = os.environ.get("WIFAQ_EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("WIFAQ_EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("WIFAQ_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("WIFAQ_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("WIFAQ_EMAIL_USE_TLS", "0") == "1"
DEFAULT_FROM_EMAIL = os.environ.get("WIFAQ_DEFAULT_FROM_EMAIL", "wifaq@example.invalid")
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
LANGUAGE_CODE = "en"
TIME_ZONE = "Africa/Casablanca"
USE_TZ = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
X_FRAME_OPTIONS = "DENY"
