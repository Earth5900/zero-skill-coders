from flask import Flask, jsonify, render_template, request
from flask_login import LoginManager
from flask_socketio import SocketIO
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlite3 import Connection as SQLite3Connection

db = SQLAlchemy()
login_manager = LoginManager()
import os
socketio = SocketIO(cors_allowed_origins=os.getenv('SOCKETIO_CORS_ORIGINS', 'http://127.0.0.1:5000').split(','))
csrf = CSRFProtect()

login_manager.login_view = 'auth.login'
login_manager.login_message = 'Please sign in to access the Check Post System.'
login_manager.login_message_category = 'warning'


@event.listens_for(Engine, 'connect')
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    if isinstance(dbapi_connection, SQLite3Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.close()


def create_app(config_object=None):
    app = Flask(__name__)
    if config_object is None:
        from config import Config
        config_object = Config
    app.config.from_object(config_object)

    # Ensure required local directories exist
    app.config['VAULT_DIR'].mkdir(parents=True, exist_ok=True)
    (app.instance_path and __import__('pathlib').Path(app.instance_path).mkdir(parents=True, exist_ok=True))

    db.init_app(app)
    login_manager.init_app(app)
    socketio.init_app(app)
    csrf.init_app(app)

    from smg.models import User

    @login_manager.user_loader
    def load_user(user_id: str):
        return db.session.get(User, user_id)

    # Register blueprints
    from smg.routes.auth import auth_bp
    from smg.routes.main import main_bp
    from smg.routes.admin import admin_bp
    from smg.routes.posts import posts_bp
    from smg.routes.inspections import inspections_bp
    from smg.routes.evidence import evidence_bp
    from smg.routes.incidents import handle_socket_connect, incidents_bp
    from smg.routes.reports import reports_bp
    from smg.routes.routes import routes_bp

    socketio.on_event('connect', handle_socket_connect)

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(posts_bp)
    app.register_blueprint(inspections_bp)
    app.register_blueprint(evidence_bp)
    app.register_blueprint(incidents_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(routes_bp)

    # Background NOT_REACHED trip checker (runs every minute)
    import threading, time
    from datetime import datetime, timedelta, timezone as _tz

    def _check_not_reached():
        from smg.security import write_audit_log
        while True:
            time.sleep(60)
            try:
                with app.app_context():
                    from smg.models import Trip, TripStatus
                    now = datetime.now(_tz.utc)
                    due = Trip.query.filter(
                        Trip.status == TripStatus.EXPECTED,
                        Trip.reached_at.is_(None),
                    ).all()
                    for t in due:
                        if t.route:
                            limit = t.started_at + timedelta(minutes=(t.route.expected_minutes + t.route.grace_minutes))
                            if now > limit:
                                t.status = TripStatus.NOT_REACHED
                                t.closed_at = now
                                db.session.add(t)
                                db.session.commit()
                                socketio.emit(
                                    'route_alert',
                                    {
                                        'trip_id': t.id,
                                        'trip_no': t.trip_no,
                                        'vehicle_reg_no': t.vehicle_reg_no,
                                        'driver_name': t.driver_name,
                                        'declared_destination': t.declared_destination,
                                        'alert_type': 'NOT_REACHED',
                                        'message': f'Vehicle {t.vehicle_reg_no} did not reach destination within allowed time.',
                                        'post_code': t.post.code if t.post else '',
                                        'time': now.isoformat(),
                                    },
                                    to='district_supervisors',
                                )
                                socketio.emit(
                                    'route_alert',
                                    {
                                        'trip_id': t.id,
                                        'trip_no': t.trip_no,
                                        'vehicle_reg_no': t.vehicle_reg_no,
                                        'driver_name': t.driver_name,
                                        'declared_destination': t.declared_destination,
                                        'alert_type': 'NOT_REACHED',
                                        'message': f'Vehicle {t.vehicle_reg_no} did not reach destination within allowed time.',
                                        'post_code': t.post.code if t.post else '',
                                        'time': now.isoformat(),
                                    },
                                    to=f'user_{t.officer_id}',
                                )
                                write_audit_log(
                                    'ROUTE_ALERT', 'TRIP', t.id,
                                    {'alert_type': 'NOT_REACHED', 'trip_no': t.trip_no},
                                )
            except Exception:
                pass

    _t = threading.Thread(target=_check_not_reached, daemon=True)
    _t.start()

    from smg.helpers import format_ist

    app.jinja_env.filters['ist'] = lambda dt: format_ist(dt, '%Y-%m-%d %H:%M IST')
    app.jinja_env.filters['ist_sec'] = lambda dt: format_ist(dt, '%Y-%m-%d %H:%M:%S IST')
    app.jinja_env.filters['ist_date'] = lambda dt: format_ist(dt, '%Y-%m-%d')

    @app.context_processor
    def inject_unread_alerts():
        from flask_login import current_user
        from smg.models import Notification
        count = 0
        if current_user.is_authenticated:
            q = Notification.query.filter_by(is_read=False)
            if current_user.role == 'OFFICER':
                q = q.filter(
                    db.or_(
                        Notification.recipient_id == current_user.id,
                        Notification.post_id == current_user.assigned_post_id,
                    )
                )
            count = q.count()
        return {'unread_alerts_count': count}

    def _wants_json() -> bool:
        return (
            request.path.startswith('/scope-check/')
            or request.path.startswith('/api/')
            or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or (
                request.accept_mimetypes.best == 'application/json'
                and request.accept_mimetypes['application/json']
                > request.accept_mimetypes['text/html']
            )
        )

    # Error handlers
    @app.errorhandler(401)
    def unauthorized(_err):
        if _wants_json():
            return jsonify({'allowed': False, 'message': 'Authentication required.'}), 401
        return render_template('errors/403.html'), 401

    @app.errorhandler(403)
    def forbidden(_err):
        if _wants_json():
            return jsonify({
                'allowed': False,
                'message': 'Access denied. Your role does not have permission for this route.',
            }), 403
        return render_template('errors/403.html'), 403

    @app.errorhandler(CSRFError)
    def handle_csrf_error(err):
        from flask import flash, redirect, url_for
        if _wants_json():
            return jsonify({'allowed': False, 'message': f'Security token expired or missing: {err.description}'}), 400
        flash('Form session expired (security token invalid). Please refresh and submit again.', 'warning')
        return redirect(request.referrer or url_for('main.dashboard'))

    @app.errorhandler(404)
    def not_found(_err):
        if _wants_json():
            return jsonify({'error': 'Resource not found.'}), 404
        return render_template('errors/404.html'), 404

    # CLI command: flask init-db
    @app.cli.command('init-db')
    def init_db_command():
        from smg.seed import init_and_seed
        init_and_seed()
        print('Database initialized and seeded with simulated Shivamogga data.')

    # Automatically create tables on startup (idempotent)
    with app.app_context():
        db.create_all()
        # Safe additive migrations for new GPS columns
        try:
            from sqlalchemy import text
            for stmt in [
                "ALTER TABLE inspections ADD COLUMN gps_accuracy_m FLOAT",
                "ALTER TABLE inspections ADD COLUMN gps_captured_at DATETIME",
                "ALTER TABLE inspections ADD COLUMN location_source VARCHAR(32) DEFAULT 'UNKNOWN'",
                "ALTER TABLE inspections ADD COLUMN route_id VARCHAR(36)",
                "ALTER TABLE inspections ADD COLUMN trip_id VARCHAR(36)",
                "ALTER TABLE evidence_items ADD COLUMN location_source VARCHAR(32) DEFAULT 'UNKNOWN'",
            ]:
                try:
                    db.session.execute(text(stmt))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            # Trip verification / sighting migrations
            for stmt in [
                "ALTER TABLE trips ADD COLUMN verified BOOLEAN DEFAULT 0",
                "ALTER TABLE trips ADD COLUMN verification_reason TEXT",
                "ALTER TABLE trips ADD COLUMN verified_at DATETIME",
                "ALTER TABLE trips ADD COLUMN verified_by VARCHAR(36)",
                "ALTER TABLE trips ADD COLUMN reached_late BOOLEAN DEFAULT 0",
                "ALTER TABLE trips ADD COLUMN last_seen_post_id VARCHAR(36)",
                "ALTER TABLE trips ADD COLUMN last_seen_at DATETIME",
            ]:
                try:
                    db.session.execute(text(stmt))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            try:
                db.session.execute(text(
                    "CREATE TABLE IF NOT EXISTS trip_sightings ("
                    "id VARCHAR(36) PRIMARY KEY, "
                    "trip_id VARCHAR(36) NOT NULL, "
                    "check_post_id VARCHAR(36) NOT NULL, "
                    "officer_id VARCHAR(36) NOT NULL, "
                    "vehicle_reg_no VARCHAR(32) NOT NULL, "
                    "seen_at DATETIME NOT NULL, "
                    "notes TEXT, "
                    "FOREIGN KEY(trip_id) REFERENCES trips(id), "
                    "FOREIGN KEY(check_post_id) REFERENCES check_posts(id), "
                    "FOREIGN KEY(officer_id) REFERENCES users(id))"
                ))
                db.session.commit()
            except Exception:
                db.session.rollback()
        except Exception:
            pass

        # Seed one simulated check post + demo officer without re-seeding the DB
        try:
            from smg.models import CheckPost, User, PostDeployment, Route, RouteStop
            from smg.security import hash_password
            ckp = CheckPost.query.filter_by(code='CP-CKM-01').first()
            if not ckp:
                stn = __import__('smg.models', fromlist=['PoliceStation']).PoliceStation.query.filter_by(code='PS-CKM-DEMO').first()
                if not stn:
                    stn = __import__('smg.models', fromlist=['PoliceStation']).PoliceStation(
                        code='PS-CKM-DEMO', name='Chikkamagaluru Demo PS (Simulated)', jurisdiction='Chikkamagaluru (Simulated)',
                        contact_number='08262-000000', latitude=13.32, longitude=75.77,
                    )
                    db.session.add(stn); db.session.flush()
                ckp = CheckPost(
                    code='CP-CKM-01', name='Chikkamagaluru Border Check Post (Simulated)', station_id=stn.id,
                    jurisdiction='Chikkamagaluru (Simulated)', road_name='NH-169 / Border Road (Simulated)', status='ACTIVE',
                    latitude=13.32, longitude=75.77,
                )
                db.session.add(ckp); db.session.flush()
            demo = User.query.filter_by(email='officer3@smgpolice.demo').first()
            if not demo:
                demo = User(
                    badge_number='SMG-OFC-301', full_name='Demo Officer (Chikkamagaluru Border Post - Simulated)',
                    email='officer3@smgpolice.demo', phone='9448000303',
                    password_hash=hash_password('Demo@1234'), role='OFFICER', station_id=ckp.station_id,
                )
                db.session.add(demo); db.session.flush()
            if not PostDeployment.query.filter_by(post_id=ckp.id, officer_id=demo.id, is_active=True).first():
                db.session.add(PostDeployment(
                    post_id=ckp.id, officer_id=demo.id, shift_name='MORNING', is_active=True, assigned_by=demo.id,
                ))
            db.session.commit()
        except Exception:
            db.session.rollback()

    return app
