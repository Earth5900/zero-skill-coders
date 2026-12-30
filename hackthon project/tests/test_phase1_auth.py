import pytest
from config import TestConfig
from smg import create_app, db
from smg.models import AuditLog, CheckPost, User
from smg.security import decrypt_bytes, decrypt_text, encrypt_bytes, encrypt_text, mask_identifier, sha256_hex
from smg.seed import init_and_seed


@pytest.fixture()
def app(tmp_path):
    class TmpTestConfig(TestConfig):
        VAULT_DIR = tmp_path / 'vault'

    app = create_app(TmpTestConfig)
    with app.app_context():
        init_and_seed()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _login(client, email: str, password: str = 'Demo@1234'):
    return client.post('/login', data={'email': email, 'password': password}, follow_redirects=False)


def test_unauthenticated_redirects_to_login(client):
    res = client.get('/')
    assert res.status_code == 302
    assert '/login' in res.headers['Location']


def test_invalid_password_fails_and_logs_audit(app, client):
    res = _login(client, 'officer1@smgpolice.demo', 'WrongPassword')
    assert res.status_code == 401
    with app.app_context():
        log = AuditLog.query.filter_by(action='LOGIN_FAILED').first()
        assert log is not None


def test_login_session_dashboard_and_logout_no_jwt(app, client):
    res = _login(client, 'officer1@smgpolice.demo')
    assert res.status_code == 302
    assert res.headers['Location'].endswith('/')
    # Confirm session cookie is set (Flask-Login), NOT an Authorization JWT header
    assert 'Authorization' not in res.headers

    dash = client.get('/')
    assert dash.status_code == 200
    assert b'Mahesh Gowda' in dash.data

    out = client.post('/logout', follow_redirects=False)
    assert out.status_code == 302
    assert '/login' in out.headers['Location']

    with app.app_context():
        actions = {row.action for row in AuditLog.query.all()}
        assert 'LOGIN_SUCCESS' in actions
        assert 'LOGOUT' in actions


def test_officer_post_scope_vs_supervisor_district_scope(app, client):
    with app.app_context():
        cp1 = CheckPost.query.filter_by(code='CP-SMG-01').first()
        cp2 = CheckPost.query.filter_by(code='CP-SMG-02').first()
        assert cp1 and cp2
        cp1_id, cp2_id = cp1.id, cp2.id

    _login(client, 'officer1@smgpolice.demo')
    assert client.get(f'/scope-check/post/{cp1_id}').status_code == 200
    assert client.get(f'/scope-check/post/{cp2_id}').status_code == 403
    sup_res = client.get('/scope-check/supervisor')
    assert sup_res.status_code == 403
    assert sup_res.is_json
    assert sup_res.get_json()['allowed'] is False
    adm_res = client.get('/scope-check/admin')
    assert adm_res.status_code == 403
    assert adm_res.is_json
    assert adm_res.get_json()['allowed'] is False
    client.post('/logout')

    _login(client, 'supervisor@smgpolice.demo')
    assert client.get(f'/scope-check/post/{cp2_id}').status_code == 200
    assert client.get('/scope-check/supervisor').status_code == 200
    assert client.get('/scope-check/admin').status_code == 403


def test_admin_only_users_and_create_user(app, client):
    _login(client, 'supervisor@smgpolice.demo')
    assert client.get('/admin/users').status_code == 403
    assert client.get('/admin/audit-logs').status_code == 403
    client.post('/logout')

    _login(client, 'admin@smgpolice.demo')
    assert client.get('/admin/users').status_code == 200
    create = client.post(
        '/admin/users',
        data={
            'badge_number': 'SMG-OFC-299',
            'full_name': 'Suresh Bhat',
            'email': 'suresh@smgpolice.demo',
            'password': 'StrongPassword1',
            'role': 'OFFICER',
        },
        follow_redirects=False,
    )
    assert create.status_code == 302

    with app.app_context():
        u = User.query.filter_by(email='suresh@smgpolice.demo').first()
        assert u is not None
        assert u.role == 'OFFICER'
        assert AuditLog.query.filter_by(action='USER_CREATE').first() is not None


def test_aes_encryption_masking_and_sha256(app):
    with app.app_context():
        sample = 'KA1420240012345'
        enc = encrypt_text(sample)
        assert enc != sample
        assert decrypt_text(enc) == sample
        assert mask_identifier(sample) == 'XXXX-2345'

        raw = b'simulated-evidence-photo-bytes'
        ct, iv, tag = encrypt_bytes(raw)
        assert ct != raw
        assert decrypt_bytes(ct, iv, tag) == raw
        assert sha256_hex(raw) == sha256_hex(b'simulated-evidence-photo-bytes')
        assert sha256_hex(raw) != sha256_hex(b'tampered-bytes')
