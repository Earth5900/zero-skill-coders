import io
import os
import sys
from datetime import date, timedelta
from werkzeug.datastructures import FileStorage

import pytest
from config import TestConfig

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from smg.helpers import normalize_reg_no, validate_upload


@pytest.fixture()
def app(tmp_path):
    from smg import create_app, db
    cfg = type('Cfg', (TestConfig,), {})()
    cfg.SQLALCHEMY_DATABASE_URI = f'sqlite:///{tmp_path / "t.db"}'
    cfg.VAULT_DIR = tmp_path / 'vault'
    cfg.VAULT_DIR.mkdir(exist_ok=True)
    a = create_app(cfg)
    with a.app_context():
        db.create_all()
        from smg.seed import init_and_seed
        init_and_seed()
    yield a


@pytest.fixture()
def client(app):
    return app.test_client()


def _login(client, email, password='Demo@1234'):
    return client.post('/login', data={'email': email, 'password': password}, follow_redirects=False)


def _jpeg_bytes():
    return b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00' + b'\x00' * 500


def test_inspection_create_persists_and_reloads(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        from smg.models import CheckPost
        post = CheckPost.query.filter_by(code='CP-SMG-01').first()
        assert post is not None
        pid = post.id
    res = client.post('/inspections/new', data={
        'vehicle_reg_no': 'ka14 md 2026',   # lowercase + spaces → normalized
        'vehicle_type': 'SUV',
        'vehicle_make_model': 'Mahindra',
        'post_id': pid,
        'origin': 'Shivamogga',
        'destination': 'Bhadravati',
        'travel_purpose': 'Business',
        'driver_name': 'Ramesh Kumar',
        'driver_phone': '9448000101',
        'driver_id_number': 'KA14 2026 0001234',
        'driver_id_type': 'DL',
        'status': 'COMPLETED',
    }, follow_redirects=False)
    assert res.status_code == 302
    with app.app_context():
        from smg.models import Inspection
        insp = Inspection.query.filter_by(vehicle_reg_no='KA14MD2026').order_by(Inspection.inspected_at.desc()).first()
        assert insp is not None
        assert insp.vehicle_make_model == 'Mahindra'
        assert insp.origin == 'Shivamogga'
        assert insp.destination == 'Bhadravati'
        assert insp.travel_purpose == 'Business'
        assert insp.latitude is not None  # fallback to post coords
        assert insp.longitude is not None
        insp_id = insp.id
    res = client.get(f'/inspections/{insp_id}')
    assert res.status_code == 200
    assert b'KA14MD2026' in res.data
    assert b'Mahindra' in res.data


def test_driver_passenger_record_masked(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        from smg.models import CheckPost, Inspection, InspectionPerson, User
        post = CheckPost.query.filter_by(code='CP-SMG-01').first()
        ofc = User.query.filter_by(email='officer1@smgpolice.demo').first()
        insp = Inspection(
            reference_no='SMG-2026-00099', election_cycle_id=None, post_id=post.id,
            officer_id=ofc.id, vehicle_reg_no='KA99DRV01', vehicle_type='CAR', status='COMPLETED',
        )
        from smg import db
        db.session.add(insp); db.session.flush()
        dbpers = InspectionPerson(
            inspection_id=insp.id, person_role='DRIVER', full_name='Ramesh Kumar',
            phone_enc='enc-phone', id_type='DL', id_number_enc='enc-dl',
            id_masked='KA14****1234', legal_basis_note='Election check post verification',
        )
        db.session.add(dbpers); db.session.commit()
        insp_id = insp.id
    res = client.get(f'/inspections/{insp_id}')
    assert res.status_code == 200
    assert b'Ramesh Kumar' in res.data
    assert b'KA14****1234' in res.data  # masked, not raw


def test_document_verification_expired_and_missing(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        from smg.models import CheckPost, Inspection, InspectionDocument, User
        post = CheckPost.query.filter_by(code='CP-SMG-01').first()
        ofc = User.query.filter_by(email='officer1@smgpolice.demo').first()
        insp = Inspection(
            reference_no='SMG-2026-00098', election_cycle_id=None, post_id=post.id,
            officer_id=ofc.id, vehicle_reg_no='KA99DOC01', vehicle_type='CAR', status='COMPLETED',
        )
        from smg import db
        db.session.add(insp); db.session.flush()
        dl = InspectionDocument(inspection_id=insp.id, doc_type='DL', status='PENDING',
                                expiry_date=date.today() - timedelta(days=10))
        rc = InspectionDocument(inspection_id=insp.id, doc_type='RC', status='MISSING')
        db.session.add_all([dl, rc]); db.session.commit()
        dl_id, rc_id = dl.id, rc.id
    res = client.post(f'/documents/{dl_id}/verify', data={
        'status': 'VERIFIED', 'expiry_date': (date.today() - timedelta(days=10)).isoformat(),
        'remarks': 'Expired licence', 'doc_number': 'KA14DL999',
    }, follow_redirects=False)
    assert res.status_code in (200, 302)
    res = client.post(f'/documents/{rc_id}/verify', data={
        'status': 'MISSING', 'remarks': 'Not carried',
    }, follow_redirects=False)
    assert res.status_code in (200, 302)
    with app.app_context():
        from smg import db
        from smg.models import InspectionDocument
        dl = db.session.get(InspectionDocument, dl_id)
        rc = db.session.get(InspectionDocument, rc_id)
        assert dl.status == 'EXPIRED'  # auto-flagged
        assert rc.status == 'MISSING'


def test_document_scan_upload_rejects_fake_image(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        from smg.models import CheckPost, Inspection, InspectionDocument, User
        post = CheckPost.query.filter_by(code='CP-SMG-01').first()
        ofc = User.query.filter_by(email='officer1@smgpolice.demo').first()
        insp = Inspection(
            reference_no='SMG-2026-00097', election_cycle_id=None, post_id=post.id,
            officer_id=ofc.id, vehicle_reg_no='KA99SCN01', vehicle_type='CAR', status='COMPLETED',
        )
        from smg import db
        db.session.add(insp); db.session.flush()
        doc = InspectionDocument(inspection_id=insp.id, doc_type='DL', status='PENDING')
        db.session.add(doc); db.session.commit()
        doc_id = doc.id
    data = b'GIF89a' + b'\x00' * 20
    fs = FileStorage(stream=io.BytesIO(data), filename='fake.jpg', content_type='image/jpeg')
    res = client.post(f'/documents/{doc_id}/verify', data={
        'status': 'VERIFIED', 'remarks': 'fake scan',
        'scan_file': (fs, 'fake.jpg'),
    }, content_type='multipart/form-data', follow_redirects=False)
    assert res.status_code == 302  # redirect back with flash error


def test_evidence_upload_integrity_and_view(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        from smg.models import CheckPost, Inspection, User
        post = CheckPost.query.filter_by(code='CP-SMG-01').first()
        ofc = User.query.filter_by(email='officer1@smgpolice.demo').first()
        insp = Inspection(
            reference_no='SMG-2026-00096', election_cycle_id=None, post_id=post.id,
            officer_id=ofc.id, vehicle_reg_no='KA99EVD01', vehicle_type='CAR', status='COMPLETED',
        )
        from smg import db
        db.session.add(insp); db.session.commit()
        insp_id = insp.id
    raw = _jpeg_bytes()
    fs = FileStorage(stream=io.BytesIO(raw), filename='plate.jpg', content_type='image/jpeg')
    res = client.post('/evidence/capture', data={
        'inspection_id': insp_id,
        'category': 'VEHICLE',
        'evidence_file': fs,
        'description': 'Front number plate',
        'remarks': 'Clear plate',
    }, content_type='multipart/form-data', follow_redirects=False)
    assert res.status_code in (200, 302)
    with app.app_context():
        from smg import db
        from smg.models import EvidenceItem
        evd = EvidenceItem.query.filter_by(inspection_id=insp_id).order_by(EvidenceItem.captured_at.desc()).first()
        assert evd is not None
        assert evd.sha256_hash is not None
        assert evd.encryption_iv and evd.encryption_tag
        evd_id = evd.id
    res = client.get(f'/evidence/{evd_id}/verify')
    assert res.status_code == 200
    assert res.get_json()['ok'] is True
    res = client.get(f'/evidence/{evd_id}/file')
    assert res.status_code == 200
    assert res.headers.get('X-Evidence-SHA256') == evd.sha256_hash


def test_unauthorized_officer_cannot_access_other_post_document(app, client):
    _login(client, 'officer2@smgpolice.demo')
    with app.app_context():
        from smg.models import CheckPost, Inspection, InspectionDocument, User
        post1 = CheckPost.query.filter_by(code='CP-SMG-01').first()
        ofc2 = User.query.filter_by(email='officer2@smgpolice.demo').first()
        insp = Inspection(
            reference_no='SMG-2026-00095', election_cycle_id=None, post_id=post1.id,
            officer_id=ofc2.id, vehicle_reg_no='KA99UNA01', vehicle_type='CAR', status='COMPLETED',
        )
        from smg import db
        db.session.add(insp); db.session.flush()
        doc = InspectionDocument(inspection_id=insp.id, doc_type='DL', status='PENDING')
        db.session.add(doc); db.session.commit()
        doc_id = doc.id
    res = client.post(f'/documents/{doc_id}/verify', data={
        'status': 'VERIFIED', 'remarks': 'x',
    }, follow_redirects=False)
    assert res.status_code == 403


def test_normalize_reg_no_matching_and_mismatch():
    assert normalize_reg_no('ka14 md 2026') == 'KA14MD2026'
    assert normalize_reg_no('KA-14-MD-2026') == 'KA14MD2026'
    assert normalize_reg_no('  KA14MD2026  ') == 'KA14MD2026'
    assert normalize_reg_no('KA14MD2026') != 'KA14MD2027'


def test_dashboard_gis_incidents_reports_accessible(app, client):
    _login(client, 'supervisor@smgpolice.demo')
    for path in ['/', '/map', '/violations', '/reports']:
        res = client.get(path)
        assert res.status_code in (200, 302), f'{path} returned {res.status_code}'
