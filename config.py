import os


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    if not SECRET_KEY and os.getenv("FLASK_ENV") == "production":
        raise RuntimeError("SECRET_KEY must be configured in production.")
    SECRET_KEY = SECRET_KEY or "development-only-change-me"
    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///eventsync.db")
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
    elif DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    SQLALCHEMY_DATABASE_URI = DATABASE_URL
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": DATABASE_URL.startswith("postgresql+psycopg://")
    }
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TOKEN_EXPIRY_MINUTES = int(os.getenv("TOKEN_EXPIRY_MINUTES", "30"))
    WTF_CSRF_ENABLED = os.getenv("WTF_CSRF_ENABLED", "1") == "1"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("FLASK_ENV") == "production"
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")


class TestingConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///test_eventsync.db"
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"check_same_thread": False}
    }
    WTF_CSRF_ENABLED = False
    TOKEN_EXPIRY_MINUTES = 30
