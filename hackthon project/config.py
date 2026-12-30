import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')


class Config:
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-only-flask-secret-change-in-production')
    ENCRYPTION_KEY = os.getenv(
        'ENCRYPTION_KEY',
        '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
    )
    SQLALCHEMY_DATABASE_URI = os.getenv(
        'DATABASE_URL',
        f"sqlite:///{(BASE_DIR / 'instance' / 'smg_checkpost.db').as_posix()}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Secure session cookie settings (Flask-Login, NO JWT)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true'
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = 'Lax'

    # File upload & secure vault
    VAULT_DIR = Path(os.getenv('VAULT_DIR', str(BASE_DIR / 'storage' / 'vault')))
    MAX_CONTENT_LENGTH = int(os.getenv('MAX_UPLOAD_MB', '10')) * 1024 * 1024

    PORT = int(os.getenv('PORT', '5000'))
    HOST = os.getenv('FLASK_HOST', '127.0.0.1')
    DEBUG = os.getenv('FLASK_DEBUG', 'false').lower() == 'true'
    TLS_CERT_PATH = os.getenv('TLS_CERT_PATH', '')
    TLS_KEY_PATH = os.getenv('TLS_KEY_PATH', '')


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SESSION_COOKIE_SECURE = False
