import io
import pytest
from config import TestConfig
from smg import create_app, db
from smg.models import (
    AuditLog,
    CashGoodsRecord,
    CheckPost,
    EvidenceItem,
    Incident,
    Inspection,
    InspectionDocument,
    Notification,
)
from smg.seed import _SAMPLE_JPEG_1, init_and_seed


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


def test_phase2_check_posts_and_gis_map(app, client):
    _login(client, 'officer1@smgpolice.demo')
    res = client.get('/check-posts')
    assert res.status_code == 200
    assert b'CP-SMG-01' in res.data
    assert b'CP-SMG-02' not in res.data  # officer sees only assigned post

    assert client.post('/check-posts/new', data={'code': 'CP-SMG-99'}).status_code == 403
    map_page = client.get('/map')
    assert map_page.status_code == 200
    mdata = client.get('/api/map-data').get_json()
    assert len(mdata['posts']) == 1
    assert len(mdata['layers']) >= 3
    client.post('/logout')

    _login(client, 'admin@smgpolice.demo')
    add = client.post(
        '/check-posts/new',
        data={
            'code': 'CP-SMG-99',
            'name': 'Test Border Post',
            'jurisdiction': 'Shimoga',
            'road_name': 'NH-Test',
            'status': 'ACTIVE',
            'latitude': '13.95',
            'longitude': '75.55',
        },
        follow_redirects=False,
    )
    assert add.status_code == 302
    assert len(client.get('/api/map-data').get_json()['posts']) == 8  # 7 real + 1 simulated Chikkamagaluru Border Post


def test_phase3_inspection_persons_and_documents(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        cp1 = CheckPost.query.filter_by(code='CP-SMG-01').first()
        cp1_id = cp1.id

    res = client.post(
        '/inspections/new',
        data={
            'vehicle_reg_no': 'ka 14 zz 9999',
            'vehicle_type': 'SUV',
            'vehicle_make_model': 'Innova Crysta',
            'post_id': cp1_id,
            'origin': 'Sagara',
            'destination': 'Shivamogga',
            'driver_name': 'Demo Driver',
            'driver_id_number': 'KA142026000777',
        },
        follow_redirects=False,
    )
    assert res.status_code == 302
    with app.app_context():
        insp = Inspection.query.filter_by(vehicle_reg_no='KA14ZZ9999').first()
        assert insp is not None
        assert len(insp.documents) == 5
        assert len(insp.persons) == 1
        assert insp.persons[0].id_masked == 'XXXX-0777'
        insp_id = insp.id
        doc_id = insp.documents[0].id

    assert client.get(f'/inspections/{insp_id}').status_code == 200
    assert client.get(f'/inspections/{insp_id}/persons').status_code == 200
    assert client.get('/documents').status_code == 200

    v = client.post(
        f'/documents/{doc_id}/verify',
        data={'status': 'EXPIRED', 'remarks': 'Expired last month'},
        follow_redirects=False,
    )
    assert v.status_code == 302
    with app.app_context():
        d = db.session.get(InspectionDocument, doc_id)
        assert d.status == 'EXPIRED'


def test_phase4_cash_goods_evidence_encryption_and_integrity(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        insp = Inspection.query.filter_by(reference_no='SMG-2026-00001').first()
        insp_id = insp.id

    # Cash & goods declaration
    cg = client.post(
        '/cash-goods',
        data={
            'inspection_id': insp_id,
            'category': 'CASH',
            'description': 'Test demo cash bundle',
            'cash_amount': '75000',
            'action_status': 'UNDER_REVIEW',
        },
        follow_redirects=False,
    )
    assert cg.status_code == 302

    # Upload evidence photo
    up = client.post(
        '/evidence/capture',
        data={
            'inspection_id': insp_id,
            'category': 'CASH_GOODS',
            'description': 'Cash bundle photo',
            'latitude': '13.982',
            'longitude': '75.495',
            'evidence_file': (io.BytesIO(_SAMPLE_JPEG_1), 'test_cash.jpg', 'image/jpeg'),
        },
        content_type='multipart/form-data',
        follow_redirects=False,
    )
    assert up.status_code == 302

    with app.app_context():
        evd = EvidenceItem.query.filter_by(description='Cash bundle photo').first()
        assert evd is not None
        evd_id = evd.id

    # Verify SHA-256 intact and file downloads with nosniff + audit log
    verify = client.get(f'/evidence/{evd_id}/verify').get_json()
    assert verify['ok'] is True
    dl = client.get(f'/evidence/{evd_id}/file')
    assert dl.status_code == 200
    assert dl.headers.get('X-Content-Type-Options') == 'nosniff'
    assert dl.data == _SAMPLE_JPEG_1

    # Append remark (immutable file unchanged)
    rm = client.post(f'/evidence/{evd_id}/remark', data={'remark': 'Sealed in envelope A'}, follow_redirects=False)
    assert rm.status_code == 302

    with app.app_context():
        assert AuditLog.query.filter_by(action='EVIDENCE_VIEW').first() is not None
        assert CashGoodsRecord.query.filter_by(description='Test demo cash bundle').first() is not None


def test_phase5_end_to_end_violation_alert_and_supervisor_workflow(app, client):
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        insp = Inspection.query.filter_by(reference_no='SMG-2026-00001').first()
        insp_id = insp.id

    rep = client.post(
        '/violations',
        data={
            'inspection_id': insp_id,
            'category': 'UNACCOUNTED_CASH',
            'severity': 'CRITICAL',
            'title': 'Demo unaccounted cash alert',
            'description': 'Found during full demo flow test',
        },
        follow_redirects=False,
    )
    assert rep.status_code == 302
    with app.app_context():
        inc = Incident.query.filter_by(title='Demo unaccounted cash alert').first()
        assert inc is not None
        assert inc.status == 'REPORTED'
        assert Notification.query.filter_by(incident_id=inc.id, recipient_role='SUPERVISOR').first() is not None
        inc_id = inc.id

    # Officer cannot view supervisor monitoring or change incident status
    assert client.get('/monitoring').status_code == 403
    assert client.post(f'/violations/{inc_id}/status', data={'status': 'CLOSED', 'note': 'x'}).status_code == 403
    client.post('/logout')

    # Supervisor sees monitoring, notifications, and updates status
    _login(client, 'supervisor@smgpolice.demo')
    assert client.get('/monitoring').status_code == 200
    assert client.get('/notifications').status_code == 200
    upd = client.post(
        f'/violations/{inc_id}/status',
        data={'status': 'INVESTIGATING', 'note': 'Flying squad dispatched.'},
        follow_redirects=False,
    )
    assert upd.status_code == 302
    with app.app_context():
        assert db.session.get(Incident, inc_id).status == 'INVESTIGATING'


def test_phase6_dashboard_reports_csv_and_admin_toggle(app, client):
    _login(client, 'officer1@smgpolice.demo')
    assert client.get('/').status_code == 200
    assert client.get('/reports').status_code == 403
    client.post('/logout')

    _login(client, 'supervisor@smgpolice.demo')
    assert client.get('/').status_code == 200
    assert client.get('/reports').status_code == 200
    for kind in ('posts', 'vehicles', 'violations'):
        csv_res = client.get(f'/reports/export/{kind}')
        assert csv_res.status_code == 200
        assert 'text/csv' in csv_res.content_type
    client.post('/logout')

    _login(client, 'admin@smgpolice.demo')
    assert client.get('/admin/users').status_code == 200
    assert client.get('/admin/audit-logs').status_code == 200


def test_multiple_high_priority_violations_same_and_different_inspections(app):
    from smg import socketio

    sup_client = app.test_client()
    _login(sup_client, 'supervisor@smgpolice.demo')
    sio_sup = socketio.test_client(app, flask_test_client=sup_client)
    assert sio_sup.is_connected()

    ofc_client = app.test_client()
    _login(ofc_client, 'officer1@smgpolice.demo')

    with app.app_context():
        insp1 = Inspection.query.filter_by(reference_no='SMG-2026-00001').first()
        insp2 = Inspection.query.filter_by(reference_no='SMG-2026-00002').first()
        assert insp1 and insp2
        id1, id2 = insp1.id, insp2.id
        before_count = Incident.query.count()

    cases = [
        (id1, 'High cash bundle #1'),
        (id1, 'High cash bundle #2 same inspection'),
        (id2, 'High liquor suspicion different inspection'),
    ]
    for iid, title in cases:
        res = ofc_client.post(
            '/violations',
            data={
                'inspection_id': iid,
                'category': 'UNACCOUNTED_CASH',
                'severity': 'HIGH',
                'title': title,
                'description': 'Multiple high-priority violation regression test',
            },
            follow_redirects=False,
        )
        assert res.status_code == 302
        assert '/violations/' in res.headers['Location']

    with app.app_context():
        assert Incident.query.count() == before_count + 3
        for _iid, title in cases:
            inc = Incident.query.filter_by(title=title).first()
            assert inc is not None
            assert inc.severity == 'HIGH'
            assert Notification.query.filter_by(incident_id=inc.id, recipient_role='SUPERVISOR').first() is not None

    received = sio_sup.get_received()
    new_alerts = [ev for ev in received if ev['name'] == 'new_alert']
    assert len(new_alerts) == 3
    sio_sup.disconnect()
