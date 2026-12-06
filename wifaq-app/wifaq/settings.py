import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("WIFAQ_DEBUG", "1") == "1"
DEMO_BANKING = DEBUG and os.environ.get("WIFAQ_DEMO_BANKING", "1") == "1"
DEMO_DISPUTES = DEBUG
DEMO_VERIFICATION_DOCUMENTS = DEBUG
BUSINESS_VERIFICATION = os.environ.get("WIFAQ_BUSINESS_VERIFICATION", "1" if DEBUG else "0") == "1"
REQUIRE_BUSINESS_VERIFICATION = BUSINESS_VERIFICATION and os.environ.get("WIFAQ_REQUIRE_BUSINESS_VERIFICATION", "0") == "1"
SECRET_KEY = (
    os.environ.get("WIFAQ_SECRET_KEY", "wifaq-local-development-only")
    if DEBUG else os.environ["WIFAQ_SECRET_KEY"]
)
ALLOWED_HOSTS = os.environ.get("WIFAQ_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]").split(",")
ROOT_URLCONF = "wifaq.urls"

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
    ]},
}]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("WIFAQ_DB_PATH", BASE_DIR / "wifaq.sqlite3"),
    },
}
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
EMAIL_BACKEND = os.environ.get(
    "WIFAQ_EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.environ.get("WIFAQ_EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("WIFAQ_EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("WIFAQ_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("WIFAQ_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("WIFAQ_EMAIL_USE_TLS", "0") == "1"
DEFAULT_FROM_EMAIL = os.environ.get("WIFAQ_DEFAULT_FROM_EMAIL", "wifaq@example.invalid")
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
LANGUAGE_CODE = "en"
TIME_ZONE = "Africa/Casablanca"
USE_TZ = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
X_FRAME_OPTIONS = "DENY"
