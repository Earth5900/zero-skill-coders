# Digital Election Check Post & Vehicle Inspection Management System
**Shivamogga District Police — Student Hackathon Project**

Mobile-friendly web app built with **Python Flask, Jinja2, Bootstrap 5, JavaScript, SQLite (SQLAlchemy), Leaflet + OpenStreetMap, Chart.js, Flask-SocketIO, Flask-Login (session cookies, no JWT), and AES-256-GCM + SHA-256 encrypted local file storage**.

## Setup & Run (Windows PowerShell)
```powershell
# 1. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 2. (Optional) Copy environment config
Copy-Item .env.example .env

# 3. Initialize / re-seed simulated Shivamogga data
$env:FLASK_APP="app.py"
python -m flask init-db

# 4. Run automated tests
python -m pytest -v

# 5. Start the server (defaults to http://127.0.0.1:5000, DEBUG=False)
python app.py
```

## Simulated Demo Accounts
Password for all demo accounts: `Demo@1234`
- **Admin:** `admin@smgpolice.demo`
- **Supervisor:** `supervisor@smgpolice.demo`
- **Officer 1 (CP-SMG-01):** `officer1@smgpolice.demo`
- **Officer 2 (CP-SMG-02):** `officer2@smgpolice.demo`

## Changing Demo Passwords (without re-seeding)
Activate the venv, then run:
```powershell
$env:FLASK_APP="app.py"
.\.venv\Scripts\python.exe -c "from smg import create_app, db; from smg.models import User; from smg.security import hash_password; app=create_app(); ctx=app.app_context(); ctx.push(); u=User.query.filter_by(email='officer1@smgpolice.demo').first(); u.password_hash=hash_password('NewPassword@123'); db.session.commit(); print('updated')"
```
Replace email and password as needed. Restart the app after changing.
```powershell
# Backup SQLite DB + encrypted evidence vault
.\scripts\backup.ps1

# Restore from a backup folder
.\scripts\restore.ps1 -BackupPath backups\smg_backup_YYYYMMDD_HHMMSS
```

## Optional HTTPS
Set `TLS_CERT_PATH`, `TLS_KEY_PATH`, and `SESSION_COOKIE_SECURE=true` in `.env` to serve over HTTPS.

## Security Notes
- Session auth via Flask-Login (`HttpOnly`, `SameSite=Lax` cookies) — **no JWT**.
- Global CSRF protection (`Flask-WTF`) on all forms.
- Password hashing via `werkzeug` `pbkdf2:sha256`.
- Sensitive PII fields and evidence files encrypted at rest with `AES-256-GCM`.
- Evidence vault is append-only (no file edit/delete) with `SHA-256` verification on every read and audit logging.
- Optional OCR / AI (Phase 7) is intentionally deferred until core features are reviewed.
