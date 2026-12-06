"""Django settings for the Fuel Route Optimizer API.

Configuration comes from environment variables so the same code runs locally,
in tests and inside Docker. Every variable has a sensible local default.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "fuel_routes",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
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
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("SQLITE_PATH", BASE_DIR / "db.sqlite3"),
    }
}

# Redis when REDIS_URL is set (docker-compose sets it), in-process memory otherwise.
REDIS_URL = os.environ.get("REDIS_URL")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "TIMEOUT": 60 * 60 * 24,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "TIMEOUT": 60 * 60 * 24,
        }
    }

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

# Django's default ("same-origin") sends no Referer to other sites. OpenStreetMap's tile
# servers require one and answer "Access blocked" without it, which breaks the map page.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"fuel_routes": {"handlers": ["console"], "level": "INFO"}},
}

# --- Fuel route settings -----------------------------------------------------

FUEL_ROUTE = {
    # Vehicle model given by the assessment.
    "MAX_RANGE_MILES": float(os.environ.get("MAX_RANGE_MILES", 500)),
    "MILES_PER_GALLON": float(os.environ.get("MILES_PER_GALLON", 10)),
    # How far from the route a station may be and still count as "on the route".
    # Station coordinates are town centroids, so this is a few miles wide on purpose.
    "CORRIDOR_MILES": float(os.environ.get("CORRIDOR_MILES", 10)),
    # The tank starts empty: the first fill-up must be within this many miles of the start.
    "FIRST_STOP_WINDOW_MILES": float(os.environ.get("FIRST_STOP_WINDOW_MILES", 30)),
    # Ignore a station if a cheaper one is within this many miles along the route
    # (avoids stopping to buy a gallon to save one cent). 0 disables it.
    "STOP_CLUSTER_MILES": float(os.environ.get("STOP_CLUSTER_MILES", 25)),
    # Free routing API (OSRM public demo server by default, no API key needed).
    "OSRM_BASE_URL": os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org"),
    # Free geocoder, only used for free-text addresses not found in the local place list.
    "NOMINATIM_BASE_URL": os.environ.get(
        "NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org"
    ),
    "HTTP_USER_AGENT": os.environ.get("HTTP_USER_AGENT", "fuel-route-optimizer-api/1.0"),
    "HTTP_TIMEOUT_SECONDS": float(os.environ.get("HTTP_TIMEOUT_SECONDS", 15)),
    "CACHE_SECONDS": int(os.environ.get("ROUTE_CACHE_SECONDS", 60 * 60 * 24)),
    "STATIONS_CSV": BASE_DIR / "data" / "fuel_stations_geocoded.csv",
    "PLACES_CSV": BASE_DIR / "data" / "us_places.csv",
}
