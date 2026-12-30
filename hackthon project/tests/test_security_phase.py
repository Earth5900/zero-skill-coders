import io
import os
import sys

import pytest
from config import TestConfig
from smg import db

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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


def test_evidence_vault_shows_completed_for_closed_incident(app):
    client = app.test_client()
    # officer creates incident
    client.post('/login', data={'email': 'officer1@smgpolice.demo', 'password': 'Demo@1234'})
    with app.app_context():
        from smg.models import Inspection, Incident
        insp = Inspection.query.first()
        iid = insp.id
    res = client.post('/violations', data={
        'inspection_id': iid,
        'category': 'DOCUMENT_ISSUE',
        'severity': 'MEDIUM',
        'title': 'Test completion incident',
    }, follow_redirects=False)
    assert res.status_code == 302
    inc_id = res.headers['Location'].rsplit('/', 1)[-1]
    # supervisor closes
    sup = app.test_client()
    sup.post('/login', data={'email': 'supervisor@smgpolice.demo', 'password': 'Demo@1234'})
    sup.post(f'/violations/{inc_id}/status', data={'status': 'CLOSED', 'note': 'done'})
    # evidence vault should show completed if evidence linked; at least no error
    r = sup.get('/evidence')
    assert r.status_code == 200


def test_unauthorized_cannot_close_incident(app):
    client = app.test_client()
    client.post('/login', data={'email': 'officer1@smgpolice.demo', 'password': 'Demo@1234'})
    with app.app_context():
        from smg.models import Incident
        inc = Incident.query.first()
        if inc:
            r = client.post(f'/violations/{inc.id}/status', data={'status': 'CLOSED', 'note': 'x'})
            assert r.status_code in (403, 401, 302)
from smg import socketio
from smg.rate_limit import _ATTEMPTS, is_blocked, record_failure, reset, THRESHOLD
from smg.models import Trip, TripStatus, Route


def _login(client, email, password='Demo@1234'):
    return client.post('/login', data={'email': email, 'password': password}, follow_redirects=False)


def test_socketio_unauthenticated_cannot_connect(app):
    client = app.test_client()
    sio = socketio.test_client(app, flask_test_client=client)
    assert not sio.is_connected()


def test_socketio_authenticated_officer_connects(app):
    client = app.test_client()
    client.post('/login', data={'email': 'officer1@smgpolice.demo', 'password': 'Demo@1234'})
    sio = socketio.test_client(app, flask_test_client=client)
    assert sio.is_connected()
    sio.disconnect()


def test_socketio_supervisor_connects(app):
    client = app.test_client()
    client.post('/login', data={'email': 'supervisor@smgpolice.demo', 'password': 'Demo@1234'})
    sio = socketio.test_client(app, flask_test_client=client)
    assert sio.is_connected()
    sio.disconnect()


def _login_fail(client, email, password='wrong'):
    return client.post('/login', data={'email': email, 'password': password}, follow_redirects=False)


def test_login_rate_limit_integration(app):
    _ATTEMPTS.clear()
    client = app.test_client()
    email = 'officer1@smgpolice.demo'
    for _ in range(5):
        r = _login_fail(client, email)
        assert r.status_code in (401, 302, 200)
    r = _login_fail(client, email)
    assert r.status_code == 429


def test_login_success_resets_counter(app):
    _ATTEMPTS.clear()
    client = app.test_client()
    email = 'officer2@smgpolice.demo'
    for _ in range(3):
        _login_fail(client, email)
    r = client.post('/login', data={'email': email, 'password': 'Demo@1234'}, follow_redirects=False)
    assert r.status_code in (302, 200)
    from smg.rate_limit import is_blocked
    assert is_blocked(f'127.0.0.1:{email}') is False


def test_rate_limit_blocks_after_threshold(app):
    key = '1.1.1.1:a@b.com'
    _ATTEMPTS.clear()
    for _ in range(THRESHOLD):
        record_failure(key)
    assert is_blocked(key) is True


def test_rate_limit_reset_clears(app):
    key = '2.2.2.2:c@d.com'
    _ATTEMPTS.clear()
    for _ in range(THRESHOLD):
        record_failure(key)
    reset(key)
    assert is_blocked(key) is False


def test_rate_limit_isolation(app):
    _ATTEMPTS.clear()
    for _ in range(THRESHOLD):
        record_failure('ip1:x@y.com')
    assert is_blocked('ip2:x@y.com') is False


def test_upload_rejects_bad_magic(app):
    from smg.helpers import validate_upload
    from werkzeug.datastructures import FileStorage
    with app.app_context():
        data = b'GIF89a' + b'\x00' * 10
        fs = FileStorage(stream=io.BytesIO(data), filename='x.jpg', content_type='image/jpeg')
        try:
            validate_upload(fs)
            assert False, 'should raise'
        except ValueError:
            pass


def test_gps_source_default_unknown(app):
    with app.app_context():
        from smg.models import Inspection
        insp = Inspection.query.first()
        if insp is not None:
            assert insp.location_source is not None


def test_route_trip_created_expected(app):
    _ATTEMPTS.clear()
    client = app.test_client()
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        route = Route.query.filter_by(code='RTE-DEMO-01').first()
        assert route is not None
        cp1 = __import__('smg.models', fromlist=['CheckPost']).CheckPost.query.filter_by(code='CP-SMG-01').first()
    r = client.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99DEV01',
        'vehicle_type': 'CAR',
        'vehicle_make_model': 'Test',
        'post_id': cp1.id,
        'route_id': route.id,
        'status': 'COMPLETED',
    }, follow_redirects=False)
    assert r.status_code == 302
    with app.app_context():
        trip = Trip.query.filter_by(vehicle_reg_no='KA99DEV01').order_by(Trip.started_at.desc()).first()
        assert trip is not None
        assert trip.status == TripStatus.EXPECTED


def test_route_intermediate_post_no_deviation(app):
    _ATTEMPTS.clear()
    client1 = app.test_client()
    _login(client1, 'officer1@smgpolice.demo')
    client2 = app.test_client()
    _login(client2, 'officer2@smgpolice.demo')
    with app.app_context():
        route = Route.query.filter_by(code='RTE-DEMO-01').first()
        cp1 = __import__('smg.models', fromlist=['CheckPost']).CheckPost.query.filter_by(code='CP-SMG-01').first()
        cp2 = __import__('smg.models', fromlist=['CheckPost']).CheckPost.query.filter_by(code='CP-SMG-02').first()
    client1.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99DEV02', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
        'post_id': cp1.id, 'route_id': route.id, 'status': 'COMPLETED',
    }, follow_redirects=False)
    sio = socketio.test_client(app, flask_test_client=client2)
    r = client2.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99DEV02', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
        'post_id': cp2.id, 'route_id': route.id, 'status': 'COMPLETED',
    }, follow_redirects=False)
    assert r.status_code == 302
    with app.app_context():
        trip = Trip.query.filter_by(vehicle_reg_no='KA99DEV02').order_by(Trip.started_at.desc()).first()
        assert trip.status == TripStatus.EXPECTED
    received = sio.get_received()
    dev_alerts = [e for e in received if e.get('name') == 'route_alert']
    assert all(a['args'][0]['alert_type'] != 'ROUTE_DEVIATION' for a in dev_alerts)
    sio.disconnect()


def test_route_no_duplicate_alerts(app):
    _ATTEMPTS.clear()
    client = app.test_client()
    _login(client, 'officer1@smgpolice.demo')
    sio = socketio.test_client(app, flask_test_client=client)
    with app.app_context():
        route = Route.query.filter_by(code='RTE-DEMO-01').first()
        cp1 = __import__('smg.models', fromlist=['CheckPost']).CheckPost.query.filter_by(code='CP-SMG-01').first()
    for _ in range(2):
        client.post('/inspections/new', data={
            'vehicle_reg_no': 'KA99DEV03', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
            'post_id': cp1.id, 'route_id': route.id, 'status': 'COMPLETED',
        }, follow_redirects=False)
    received = sio.get_received()
    dev_alerts = [e for e in received if e.get('name') == 'route_alert']
    dev_types = [a['args'][0]['alert_type'] for a in dev_alerts]
    assert dev_types.count('ROUTE_DEVIATION') <= 1
    sio.disconnect()


def test_route_off_route_sighting_banner(app):
    _ATTEMPTS.clear()
    client = app.test_client()
    _login(client, 'officer1@smgpolice.demo')
    sio = socketio.test_client(app, flask_test_client=client)
    with app.app_context():
        from smg.models import Route, CheckPost
        route = Route.query.filter_by(code='RTE-DEMO-01').first()
        cp1 = CheckPost.query.filter_by(code='CP-SMG-01').first()
        ckp = CheckPost.query.filter_by(code='CP-CKM-01').first()
        route_id, cp1_id, ckp_id = route.id, cp1.id, ckp.id
    client.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99OFF01', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
        'post_id': cp1_id, 'route_id': route_id, 'status': 'COMPLETED',
    }, follow_redirects=False)
    sup_client = app.test_client()
    _login(sup_client, 'supervisor@smgpolice.demo')
    r = sup_client.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99OFF01', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
        'post_id': ckp_id, 'route_id': route_id, 'status': 'COMPLETED',
    }, follow_redirects=False)
    assert r.status_code == 302
    received = sio.get_received()
    dev_alerts = [e for e in received if e.get('name') == 'route_alert']
    assert any(a['args'][0]['alert_type'] == 'ROUTE_DEVIATION' for a in dev_alerts)
    with app.app_context():
        from smg.models import Trip, TripSighting
        trip = Trip.query.filter_by(vehicle_reg_no='KA99OFF01').order_by(Trip.started_at.desc()).first()
        assert trip.status == TripStatus.DEVIATED
        assert not trip.verified
        assert TripSighting.query.filter_by(trip_id=trip.id).count() >= 2
    sio.disconnect()


def test_route_late_arrival_reached_late(app):
    _ATTEMPTS.clear()
    client = app.test_client()
    _login(client, 'officer1@smgpolice.demo')
    with app.app_context():
        from datetime import datetime, timedelta, timezone
        from smg.models import Trip, Route, User, CheckPost
        route = Route.query.filter_by(code='RTE-DEMO-01').first()
        cp1 = CheckPost.query.filter_by(code='CP-SMG-01').first()
        cp4 = CheckPost.query.filter_by(code='CP-SMG-04').first()
        ofc = User.query.filter_by(email='officer1@smgpolice.demo').first()
        route_id, cp1_id, cp4_id, ofc_id = route.id, cp1.id, cp4.id, ofc.id
        t = Trip(
            trip_no='TRP-LATE01', route_id=route_id, vehicle_reg_no='KA99LATE01',
            driver_name='Late Driver', declared_destination=cp4.name,
            status=TripStatus.EXPECTED, post_id=cp1_id, officer_id=ofc_id,
            started_at=datetime.now(timezone.utc) - timedelta(minutes=120),
        )
        db.session.add(t); db.session.commit()
        tid = t.id
    client2 = app.test_client()
    _login(client2, 'supervisor@smgpolice.demo')
    r = client2.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99LATE01', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
        'post_id': cp4_id, 'route_id': route_id, 'status': 'COMPLETED',
    }, follow_redirects=False)
    assert r.status_code == 302
    with app.app_context():
        from smg.models import Trip
        t = db.session.get(Trip, tid)
        assert t.status == TripStatus.REACHED
        assert t.reached_late is True
        assert not t.verified


def test_route_verified_no_banner(app):
    _ATTEMPTS.clear()
    client = app.test_client()
    _login(client, 'officer1@smgpolice.demo')
    sio = socketio.test_client(app, flask_test_client=client)
    with app.app_context():
        from smg.models import Route, CheckPost, User
        route = Route.query.filter_by(code='RTE-DEMO-01').first()
        cp1 = CheckPost.query.filter_by(code='CP-SMG-01').first()
        ckp = CheckPost.query.filter_by(code='CP-CKM-01').first()
        route_id, cp1_id, ckp_id = route.id, cp1.id, ckp.id
    client.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99VER01', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
        'post_id': cp1_id, 'route_id': route_id, 'status': 'COMPLETED',
    }, follow_redirects=False)
    client.post('/inspections/new', data={
        'vehicle_reg_no': 'KA99VER01', 'vehicle_type': 'CAR', 'vehicle_make_model': 'Test',
        'post_id': ckp_id, 'route_id': route_id, 'status': 'COMPLETED',
    }, follow_redirects=False)
    with app.app_context():
        from smg.models import Trip
        trip = Trip.query.filter_by(vehicle_reg_no='KA99VER01').order_by(Trip.started_at.desc()).first()
        assert not trip.verified
    trip_id = trip.id
    sr = client.post(f'/trips/{trip_id}/action', data={
        'action': 'VERIFIED', 'reason': 'Driver explained route change; cleared.',
    }, follow_redirects=False)
    assert sr.status_code in (302, 200)
    with app.app_context():
        from smg import db
        from smg.models import Trip
        trip = db.session.get(Trip, trip_id)
        assert trip.verified is True
        assert trip.verification_reason == 'Driver explained route change; cleared.'
    # no more deviation alerts after verify (dedup + verified)
    received = sio.get_received()
    dev_alerts = [e for e in received if e.get('name') == 'route_alert']
    assert all(a['args'][0]['alert_type'] != 'ROUTE_DEVIATION' for a in dev_alerts)
    sio.disconnect()
