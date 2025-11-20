from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


load_dotenv()


class BaseConfig:
    SECRET_KEY = os.environ.get("VOBA_SHOP_SECRET")
    SQLALCHEMY_DATABASE_URI = os.environ.get("VOBA_SHOP_DB_URI")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = int(os.environ.get("VOBA_SHOP_MAX_UPLOAD_MB", "4")) * 1024 * 1024
    UPLOAD_FOLDER = os.environ.get(
        "VOBA_SHOP_UPLOAD_FOLDER",
        str(Path(__file__).resolve().parent / "static" / "uploads"),
    )
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
    WTF_CSRF_TIME_LIMIT = None
    RATELIMIT_STORAGE_URI = os.environ.get("VOBA_SHOP_RATELIMIT_STORAGE", "memory://")
    ITEMS_PER_PAGE = int(os.environ.get("VOBA_SHOP_ITEMS_PER_PAGE", "12"))
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False
    REGISTRATION_VERIFICATION_CODE = os.environ.get("VOBA_SHOP_REGISTRATION_CODE", "VERIFIED")


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class ProductionConfig(BaseConfig):
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True


class TestingConfig(BaseConfig):
    TESTING = True
    SECRET_KEY = "testing-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False


config_by_name = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
