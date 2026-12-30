import re
import uuid
from datetime import datetime, timedelta, timezone
from flask import current_app
from smg.models import CheckPost, EvidenceItem, Incident, Inspection

IST = timezone(timedelta(hours=5, minutes=30), name='IST')


def to_ist(dt: datetime | None) -> datetime | None:
    """Convert a stored UTC datetime (naive or aware) to IST (Asia/Kolkata)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def format_ist(dt: datetime | None, fmt: str = '%Y-%m-%d %H:%M IST') -> str:
    converted = to_ist(dt)
    return converted.strftime(fmt) if converted else '—'

ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'pdf'}
ALLOWED_MIME_PREFIXES = ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')


def normalize_reg_no(value: str) -> str:
    return re.sub(r'[^A-Z0-9]', '', (value or '').upper())


def next_reference_no(prefix: str, model_cls, field_name: str) -> str:
    year = datetime.now(timezone.utc).year
    count = model_cls.query.count() + 1
    candidate = f'{prefix}-{year}-{count:05d}'
    while model_cls.query.filter(getattr(model_cls, field_name) == candidate).first():
        count += 1
        candidate = f'{prefix}-{year}-{count:05d}'
    return candidate


def validate_upload(file_storage) -> tuple[bytes, str, str]:
    """Validate uploaded file extension, MIME type, size, and return (raw_bytes, safe_name, mime)."""
    if not file_storage or not file_storage.filename:
        raise ValueError('No file selected.')

    filename = file_storage.filename.strip()
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError('Unsupported file type. Allowed: JPG, PNG, WEBP, PDF.')

    mime = (file_storage.mimetype or '').lower()
    if mime not in ALLOWED_MIME_PREFIXES:
        raise ValueError(f'Unsupported MIME type: {mime or "unknown"}.')

    raw = file_storage.read()
    max_bytes = current_app.config.get('MAX_CONTENT_LENGTH', 10 * 1024 * 1024)
    if not raw:
        raise ValueError('Uploaded file is empty.')
    if len(raw) > max_bytes:
        raise ValueError(f'File exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).')

    # Basic magic-byte check to guard against spoofed extensions
    if ext in ('jpg', 'jpeg') and not raw.startswith(b'\xff\xd8\xff'):
        raise ValueError('File content does not match JPEG format.')
    if ext == 'png' and not raw.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('File content does not match PNG format.')
    if ext == 'pdf' and not raw.startswith(b'%PDF'):
        raise ValueError('File content does not match PDF format.')

    return raw, filename[:180], mime


def save_encrypted_file(raw: bytes) -> tuple[str, str, str]:
    """Encrypt bytes with AES-256-GCM and save to VAULT_DIR under a random UUID key."""
    from smg.security import encrypt_bytes

    ciphertext, iv_hex, tag_hex = encrypt_bytes(raw)
    storage_key = f'{uuid.uuid4().hex}.enc'
    vault_path = current_app.config['VAULT_DIR'] / storage_key
    vault_path.write_bytes(ciphertext)
    return storage_key, iv_hex, tag_hex


def read_encrypted_file(storage_key: str, iv_hex: str, tag_hex: str) -> bytes:
    from smg.security import decrypt_bytes

    vault_path = current_app.config['VAULT_DIR'] / storage_key
    if not vault_path.exists():
        raise FileNotFoundError('Encrypted evidence file not found on disk.')
    ciphertext = vault_path.read_bytes()
    return decrypt_bytes(ciphertext, iv_hex, tag_hex)


def scoped_posts_query(user):
    q = CheckPost.query.order_by(CheckPost.code)
    if user.role == 'OFFICER':
        if not user.assigned_post_id:
            return q.filter(CheckPost.id == '__none__')
        return q.filter(CheckPost.id == user.assigned_post_id)
    return q


def scoped_inspections_query(user):
    q = Inspection.query.order_by(Inspection.inspected_at.desc())
    if user.role == 'OFFICER':
        if not user.assigned_post_id:
            return q.filter(Inspection.id == '__none__')
        return q.filter(Inspection.post_id == user.assigned_post_id)
    return q


def scoped_incidents_query(user):
    q = Incident.query.order_by(Incident.reported_at.desc())
    if user.role == 'OFFICER':
        if not user.assigned_post_id:
            return q.filter(Incident.id == '__none__')
        return q.filter(Incident.post_id == user.assigned_post_id)
    return q


def scoped_evidence_query(user):
    q = EvidenceItem.query.join(Inspection).order_by(EvidenceItem.captured_at.desc())
    if user.role == 'OFFICER':
        if not user.assigned_post_id:
            return q.filter(EvidenceItem.id == '__none__')
        return q.filter(Inspection.post_id == user.assigned_post_id)
    return q
