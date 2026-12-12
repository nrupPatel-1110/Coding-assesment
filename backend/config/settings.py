"""Django settings. Everything environment-specific comes from env vars (see .env.example)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key" if DEBUG else "")
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off")

ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# The API is stateless (no users, sessions or models), so no database is needed.
DATABASES: dict = {}

# Behind Render's TLS-terminating proxy.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if not DEBUG:
    SECURE_CONTENT_TYPE_NOSNIFF = True
    # OSM's public tile service requires a Referer header. Send only this site's
    # origin on cross-origin requests, rather than suppressing Referer entirely.
    SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

USE_TZ = True
TIME_ZONE = "UTC"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# WhiteNoise serves the built React app from the site root, so the whole thing deploys as one service.
FRONTEND_DIST = Path(os.environ.get("FRONTEND_DIST", BASE_DIR.parent / "frontend" / "dist"))
if FRONTEND_DIST.is_dir():
    WHITENOISE_ROOT = FRONTEND_DIST
    WHITENOISE_INDEX_FILE = True
    # Vite puts a content hash in everything under /assets/, so those files can be cached for good.
    WHITENOISE_IMMUTABLE_FILE_TEST = lambda path, url: url.startswith("/assets/")

# Per-process memory cache. One trip touches a few hundred weather grid cells, so raise the default cap of 300.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "OPTIONS": {"MAX_ENTRIES": 5000, "CULL_FREQUENCY": 4},
    }
}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "geocode": os.environ.get("GEOCODE_THROTTLE_RATE", "120/min"),  # typeahead fires on every pause in typing
        "plan": os.environ.get("PLAN_THROTTLE_RATE", "20/min"),  # trip analysis and heatmap, both hit the weather API
    },
    # Number of reverse proxies in front of the app (Render has one) so throttling sees the real client IP.
    "NUM_PROXIES": int(os.environ.get("NUM_PROXIES", "1")),
}

# Routing uses the public OSRM demo server by default. Point this at your own instance for real traffic.
OSRM_BASE_URL = os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org")
# OSRM's public profile models cars; trucks are slower. Durations are multiplied by this.
TRUCK_DURATION_FACTOR = float(os.environ.get("TRUCK_DURATION_FACTOR", "1.15"))

# Weather: Open-Meteo. Set an API key to use their commercial endpoint.
OPEN_METEO_API_KEY = os.environ.get("OPEN_METEO_API_KEY", "")
WEATHER_CACHE_SECONDS = int(os.environ.get("WEATHER_CACHE_SECONDS", "1800"))

# Geocoding: Photon for typeahead. The public Nominatim service forbids autocomplete, so a Nominatim
# endpoint is only used (on submit) if you configure one yourself. Both want a descriptive User-Agent.
HTTP_USER_AGENT = os.environ.get("HTTP_USER_AGENT", "truck-weather-router/1.0 (assessment project)")
NOMINATIM_URL = os.environ.get("NOMINATIM_URL", "").rstrip("/")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
}
