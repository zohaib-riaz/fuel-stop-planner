import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).lower() in ("1", "true", "yes")


DEBUG = env_bool("DEBUG")
SECRET_KEY = os.environ.get("SECRET_KEY", "insecure-local-key")
ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
]
if "127.0.0.1" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("127.0.0.1")  # the container health check calls this address

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "rest_framework",
    "fueldata",
    "planner",
]

MIDDLEWARE = [
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "fuelplanner.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    },
]

WSGI_APPLICATION = "fuelplanner.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("DATABASE_PATH", BASE_DIR / "db.sqlite3"),
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# OpenStreetMap tiles are refused without a Referer.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "planner.errors.handler",
    # Use the socket address; a client-sent X-Forwarded-For must not pick its own identity.
    "NUM_PROXIES": 0,
}

FUEL_TANK_MILES = int(os.environ.get("FUEL_TANK_MILES", 500))
FUEL_MPG = float(os.environ.get("FUEL_MPG", 10))
STOP_PENALTY_USD = float(os.environ.get("STOP_PENALTY_USD", 0))
if not 0 <= STOP_PENALTY_USD <= 100:
    raise ImproperlyConfigured("STOP_PENALTY_USD must be between 0 and 100.")
CORRIDOR_MILES = float(os.environ.get("CORRIDOR_MILES", 10))
# Per client IP, per worker process. Empty turns it off.
PLAN_RATE_LIMIT = os.environ.get("PLAN_RATE_LIMIT", "60/min") or None
OSRM_URL = os.environ.get("OSRM_URL", "https://router.project-osrm.org")
OSRM_TIMEOUT = float(os.environ.get("OSRM_TIMEOUT", 10))
