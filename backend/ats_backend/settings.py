import os
from pathlib import Path
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv(override=True)

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', 'django-insecure-ats-dev-secret-key-123456')

DEBUG = os.getenv('DJANGO_DEBUG', 'True') == 'True'

ALLOWED_HOSTS = ['*']

# Application definition
INSTALLED_APPS = [
    'cloudinary_storage',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',
    'cloudinary',
    
    # Third party apps
    'corsheaders',
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist', # Supports logout blacklisting
    
    # Local apps
    'users',
    'teams',
    'applications',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware', # Placed at the top for CORS compatibility
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'ats_backend.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'ats_backend.wsgi.application'

# Database Setup - Supports local SQLite fallback, connects to Postgres via environment
if os.getenv('DB_NAME'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME'),
            'USER': os.getenv('DB_USER', 'postgres'),
            'PASSWORD': os.getenv('DB_PASSWORD', ''),
            'HOST': os.getenv('DB_HOST', 'localhost'),
            'PORT': os.getenv('DB_PORT', '5432'),
'TEST': {
    'NAME': os.getenv('DJANGO_TEST_DB_NAME') or None,
},
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# Custom User Auth settings
AUTH_USER_MODEL = 'users.User'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = 'static/'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# CORS Config
CORS_ALLOWED_ORIGINS = [
    'https://www.people-prime.com',
    'https://people-prime.com',
    'http://localhost:3000',
    'http://localhost:3001',
    'http://127.0.0.1:3000',
]
CORS_ALLOW_CREDENTIALS = True

# REST Framework Configuration
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'users.authentication.TokenVersionJWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'EXCEPTION_HANDLER': 'ats_backend.exception_handler.custom_exception_handler',
}

# SimpleJWT Settings
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(days=1),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': False,
    'BLACKLIST_AFTER_ROTATION': False,
    'ALGORITHM': 'HS256',
    'SIGNING_KEY': SECRET_KEY,
    'AUTH_HEADER_TYPES': ('Bearer',),
    'USER_ID_FIELD': 'email',
    'USER_ID_CLAIM': 'email',
}

# Email Notification setup
EMAIL_BACKEND = os.getenv('DJANGO_EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.getenv('EMAIL_HOST', 'localhost')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', 25))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True') == 'True'
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'peopleprimeats@gmail.com')

# Celery Settings
CELERY_BROKER_URL = os.getenv('CELERY_BROKER_URL', 'redis://localhost:6379/0')
CELERY_RESULT_BACKEND = os.getenv('CELERY_RESULT_BACKEND', 'redis://localhost:6379/0')
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'

# Celery Routing & Queues
CELERY_TASK_DEFAULT_QUEUE = 'default'
CELERY_TASK_ROUTES = {
    'applications.ai.tasks.score_applicant_resume_task': {'queue': 'ai_queue'},
}

# Worker Configuration (Memory Safety for AI)
CELERY_WORKER_CONCURRENCY = int(os.getenv('CELERY_WORKER_CONCURRENCY', 1))
CELERY_WORKER_MAX_TASKS_PER_CHILD = 50
CELERY_WORKER_PREFETCH_MULTIPLIER = 1

# Celery Beat — Daily scheduled tasks
from celery.schedules import crontab
CELERY_BEAT_SCHEDULE = {
    'auto-close-expired-jobs-daily': {
        'task': 'applications.tasks.auto_close_expired_jobs',
        'schedule': crontab(hour=0, minute=5),  # Runs every day at 00:05 server time
    },
    'sync-all-foundit-jobs-periodic': {
        'task': 'applications.integrations.foundit.tasks.sync_all_foundit_jobs_task',
        'schedule': crontab(minute='*/30'),  # Runs every 30 minutes
    },
    'daily-team-lead-submitted-reminder': {
        'task': 'applications.tasks.send_team_lead_submitted_reminder_task',
        'schedule': crontab(hour=4, minute=30),  # 10:00 AM IST (04:30 UTC)
    },
}
CELERY_TIMEZONE = TIME_ZONE

# Additional eligible TEAM_LEAD / SUB_LEAD reminder recipients mapped by Team ID (JSON)
# Example: '{"23":["lead@example.com"],"38":["sublead@example.com"]}'
TEAM_LEAD_REMINDER_ADDITIONAL_RECIPIENTS_JSON = os.getenv(
    'TEAM_LEAD_REMINDER_ADDITIONAL_RECIPIENTS_JSON',
    '{}',
)

# Cache Configuration (Redis)
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': os.getenv(
            'DJANGO_CACHE_REDIS_URL',
            'redis://localhost:6379/1'
        ),
        'TIMEOUT': 900,
    }
}

# AWS S3 Media Storage Configurations
AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID')
AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY')
AWS_STORAGE_BUCKET_NAME = os.getenv('AWS_STORAGE_BUCKET_NAME', 'ats-resumestorage')
AWS_S3_REGION_NAME = os.getenv('AWS_S3_REGION_NAME', 'ap-south-1')

# Allow direct public view of objects
AWS_QUERYSTRING_AUTH = False

STORAGES = {
    'default': {
        'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage',
    },
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
    },
}

MEDIA_URL = '/media/'
# Local fallback root
MEDIA_ROOT = BASE_DIR / 'media'

# Optional Diagnostic Memory Profiling (Disabled by default in production)
ENABLE_PROFILING = os.getenv('ATS_ENABLE_PROFILING', 'False') == 'True'
PROFILING_USE_TRACEMALLOC = os.getenv('ATS_PROFILING_TRACEMALLOC', 'False') == 'True'
if ENABLE_PROFILING:
    MIDDLEWARE.insert(0, 'ats_backend.profiling_middleware.MemoryProfilingMiddleware')
    LOGGING = {
        'version': 1,
        'disable_existing_loggers': False,
        'handlers': {
            'console': {
                'class': 'logging.StreamHandler',
            },
        },
        'loggers': {
            'ats.profiling': {
                'handlers': ['console'],
                'level': 'INFO',
                'propagate': False,
            },
        },
    }

