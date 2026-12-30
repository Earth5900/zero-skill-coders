import hashlib
import json
import os
from functools import wraps
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import abort, current_app, request
from flask_login import current_user
from werkzeug.security import check_password_hash, generate_password_hash
from smg import db
from smg.models import AuditLog


def hash_password(plain: str) -> str:
    return generate_password_hash(plain, method='pbkdf2:sha256')


def verify_password(plain: str, password_hash: str) -> bool:
    return check_password_hash(password_hash, plain)


def _aes_key() -> bytes:
    hex_key = current_app.config['ENCRYPTION_KEY']
    key = bytes.fromhex(hex_key)
    if len(key) != 32:
        raise ValueError('ENCRYPTION_KEY must be a 64-character hex string (32 bytes).')
    return key


def encrypt_text(plain: str) -> str:
    """Encrypt sensitive PII fields using AES-256-GCM."""
    nonce = os.urandom(12)
    aesgcm = AESGCM(_aes_key())
    ct_and_tag = aesgcm.encrypt(nonce, plain.encode('utf-8'), None)
    return f'{nonce.hex()}:{ct_and_tag.hex()}'


def decrypt_text(payload: str) -> str:
    nonce_hex, ct_hex = payload.split(':', 1)
    aesgcm = AESGCM(_aes_key())
    plain = aesgcm.decrypt(bytes.fromhex(nonce_hex), bytes.fromhex(ct_hex), None)
    return plain.decode('utf-8')


def encrypt_bytes(data: bytes) -> tuple[bytes, str, str]:
    """Encrypt uploaded evidence bytes with AES-256-GCM; return (ciphertext, iv_hex, tag_hex)."""
    nonce = os.urandom(12)
    aesgcm = AESGCM(_aes_key())
    combined = aesgcm.encrypt(nonce, data, None)
    ciphertext, tag = combined[:-16], combined[-16:]
    return ciphertext, nonce.hex(), tag.hex()


def decrypt_bytes(ciphertext: bytes, iv_hex: str, tag_hex: str) -> bytes:
    aesgcm = AESGCM(_aes_key())
    return aesgcm.decrypt(bytes.fromhex(iv_hex), ciphertext + bytes.fromhex(tag_hex), None)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def mask_identifier(value: str) -> str:
    clean = (value or '').strip()
    if len(clean) <= 4:
        return 'XXXX'
    return f'XXXX-{clean[-4:]}'


def get_client_ip() -> str:
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.remote_addr or 'unknown'


def write_audit_log(
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    metadata: dict | None = None,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> None:
    if actor_id is None and current_user.is_authenticated:
        actor_id = current_user.id
        actor_role = current_user.role

    entry = AuditLog(
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        ip_address=get_client_ip(),
        metadata_json=json.dumps(metadata or {}),
    )
    db.session.add(entry)
    db.session.commit()


def roles_required(*allowed_roles: str):
    """Decorator enforcing RBAC on Flask views using Flask-Login current_user."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if current_user.role not in allowed_roles:
                abort(403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def can_access_post(user, post_id: str) -> bool:
    """Officers may access only their assigned check post; Supervisors/Admins see all."""
    if not user or not user.is_authenticated:
        return False
    if user.role in ('SUPERVISOR', 'ADMIN'):
        return True
    return user.assigned_post_id == post_id
