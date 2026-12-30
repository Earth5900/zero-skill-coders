import uuid
from datetime import datetime, timezone
from flask_login import UserMixin
from smg import db


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PoliceStation(db.Model):
    __tablename__ = 'police_stations'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    code = db.Column(db.String(32), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    jurisdiction = db.Column(db.String(120), nullable=False)
    contact_number = db.Column(db.String(30))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)


class CheckPost(db.Model):
    __tablename__ = 'check_posts'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    code = db.Column(db.String(32), unique=True, nullable=False)
    name = db.Column(db.String(140), nullable=False)
    station_id = db.Column(db.String(36), db.ForeignKey('police_stations.id'), nullable=True)
    jurisdiction = db.Column(db.String(120), nullable=False)
    road_name = db.Column(db.String(140))
    status = db.Column(db.String(20), nullable=False, default='ACTIVE')  # ACTIVE/STANDBY/INACTIVE/MAINTENANCE
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    station = db.relationship('PoliceStation', backref='check_posts')


class User(UserMixin, db.Model):
    __tablename__ = 'users'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    badge_number = db.Column(db.String(40), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(20))
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # OFFICER / SUPERVISOR / ADMIN
    station_id = db.Column(db.String(36), db.ForeignKey('police_stations.id'), nullable=True)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    station = db.relationship('PoliceStation', backref='users')

    @property
    def is_active(self) -> bool:
        return self.is_active_account

    @property
    def active_deployment(self):
        return (
            PostDeployment.query.filter_by(officer_id=self.id, is_active=True)
            .order_by(PostDeployment.assigned_from.desc())
            .first()
        )

    @property
    def assigned_post(self):
        dep = self.active_deployment
        return dep.post if dep else None

    @property
    def assigned_post_id(self):
        dep = self.active_deployment
        return dep.post_id if dep else None


class PostDeployment(db.Model):
    __tablename__ = 'post_deployments'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'), nullable=False)
    officer_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    shift_name = db.Column(db.String(20), nullable=False, default='MORNING')
    assigned_from = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)
    assigned_to = db.Column(db.DateTime(timezone=True), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    assigned_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)

    post = db.relationship('CheckPost', backref='deployments')
    officer = db.relationship('User', foreign_keys=[officer_id])


class ElectionCycle(db.Model):
    __tablename__ = 'election_cycles'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    name = db.Column(db.String(140), nullable=False)
    code = db.Column(db.String(40), unique=True, nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    is_active = db.Column(db.Boolean, default=False, nullable=False)


class GisLayer(db.Model):
    __tablename__ = 'gis_layers'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    layer_type = db.Column(db.String(40), nullable=False)  # DISTRICT_BOUNDARY / MAJOR_ROAD / CONNECTING_ROUTE
    name = db.Column(db.String(120), nullable=False)
    geojson_text = db.Column(db.Text, nullable=False)


class Inspection(db.Model):
    __tablename__ = 'inspections'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    reference_no = db.Column(db.String(40), unique=True, nullable=False, index=True)
    election_cycle_id = db.Column(db.String(36), db.ForeignKey('election_cycles.id'))
    post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'), nullable=False)
    officer_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    vehicle_reg_no = db.Column(db.String(32), nullable=False, index=True)
    vehicle_type = db.Column(db.String(30), nullable=False)
    vehicle_make_model = db.Column(db.String(80))
    origin = db.Column(db.String(120))
    destination = db.Column(db.String(120))
    travel_purpose = db.Column(db.String(160))
    route_id = db.Column(db.String(36), db.ForeignKey('routes.id'), nullable=True)
    trip_id = db.Column(db.String(36), db.ForeignKey('trips.id'), nullable=True)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    gps_accuracy_m = db.Column(db.Float)
    gps_captured_at = db.Column(db.DateTime(timezone=True))
    location_source = db.Column(db.String(32), default='UNKNOWN', nullable=False)
    status = db.Column(db.String(20), nullable=False, default='COMPLETED')
    remarks = db.Column(db.Text)
    ai_flags_json = db.Column(db.Text, default='{}')
    inspected_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    post = db.relationship('CheckPost', backref='inspections')
    officer = db.relationship('User', foreign_keys=[officer_id])
    election_cycle = db.relationship('ElectionCycle', backref='inspections')


class InspectionPerson(db.Model):
    __tablename__ = 'inspection_persons'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    inspection_id = db.Column(db.String(36), db.ForeignKey('inspections.id'), nullable=False)
    person_role = db.Column(db.String(20), nullable=False)  # DRIVER / PASSENGER
    full_name = db.Column(db.String(120), nullable=False)
    phone_enc = db.Column(db.Text)
    id_type = db.Column(db.String(30))
    id_number_enc = db.Column(db.Text)
    id_masked = db.Column(db.String(30))
    legal_basis_note = db.Column(db.String(200))
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    inspection = db.relationship('Inspection', backref='persons')


class InspectionDocument(db.Model):
    __tablename__ = 'inspection_documents'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    inspection_id = db.Column(db.String(36), db.ForeignKey('inspections.id'), nullable=False)
    doc_type = db.Column(db.String(20), nullable=False)  # DL/RC/INSURANCE/FITNESS/PERMIT/OTHER
    is_checked = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(20), nullable=False, default='PENDING')
    doc_number_enc = db.Column(db.Text)
    expiry_date = db.Column(db.Date)
    remarks = db.Column(db.Text)
    ai_extracted_json = db.Column(db.Text)
    officer_corrected = db.Column(db.Boolean, nullable=False, default=False)
    evidence_id = db.Column(db.String(36), nullable=True)
    verified_by = db.Column(db.String(36), db.ForeignKey('users.id'))
    verified_at = db.Column(db.DateTime(timezone=True))

    inspection = db.relationship('Inspection', backref='documents')
    verifier = db.relationship('User', foreign_keys=[verified_by])


class CashGoodsRecord(db.Model):
    __tablename__ = 'cash_goods_records'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    inspection_id = db.Column(db.String(36), db.ForeignKey('inspections.id'), nullable=False)
    category = db.Column(db.String(30), nullable=False)
    description = db.Column(db.Text, nullable=False)
    cash_amount = db.Column(db.Float, nullable=False, default=0.0)
    quantity = db.Column(db.Float)
    unit = db.Column(db.String(30))
    declared_purpose = db.Column(db.String(200))
    supporting_doc_ref = db.Column(db.String(120))
    is_prohibited = db.Column(db.Boolean, nullable=False, default=False)
    action_status = db.Column(db.String(24), nullable=False, default='DECLARED_CLEARED')
    legal_section_note = db.Column(db.String(200))
    inspecting_officer_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    supervising_officer_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    approved_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    inspection = db.relationship('Inspection', backref='cash_goods')
    inspecting_officer = db.relationship('User', foreign_keys=[inspecting_officer_id])
    supervising_officer = db.relationship('User', foreign_keys=[supervising_officer_id])


class EvidenceItem(db.Model):
    __tablename__ = 'evidence_items'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    evidence_no = db.Column(db.String(40), unique=True, nullable=False, index=True)
    inspection_id = db.Column(db.String(36), db.ForeignKey('inspections.id'), nullable=False)
    category = db.Column(db.String(30), nullable=False)  # VEHICLE/DOCUMENT/CASH_GOODS/FINDING
    description = db.Column(db.Text)
    remarks = db.Column(db.Text)
    original_filename = db.Column(db.String(200), nullable=False)
    storage_key = db.Column(db.String(80), unique=True, nullable=False)
    mime_type = db.Column(db.String(80), nullable=False)
    file_size_bytes = db.Column(db.Integer, nullable=False)
    sha256_hash = db.Column(db.String(64), nullable=False)
    encryption_iv = db.Column(db.String(32), nullable=False)
    encryption_tag = db.Column(db.String(32), nullable=False)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    gps_accuracy_m = db.Column(db.Float)
    location_source = db.Column(db.String(32), default='UNKNOWN', nullable=False)
    captured_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)
    uploaded_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    inspection = db.relationship('Inspection', backref='evidence_items')
    uploader = db.relationship('User', foreign_keys=[uploaded_by])


class Incident(db.Model):
    __tablename__ = 'incidents'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    incident_no = db.Column(db.String(40), unique=True, nullable=False, index=True)
    inspection_id = db.Column(db.String(36), db.ForeignKey('inspections.id'), nullable=False)
    post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'), nullable=False)
    vehicle_reg_no = db.Column(db.String(32), nullable=False)
    category = db.Column(db.String(40), nullable=False)
    severity = db.Column(db.String(20), nullable=False, default='MEDIUM')
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(24), nullable=False, default='REPORTED')
    reported_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    assigned_to = db.Column(db.String(36), db.ForeignKey('users.id'))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    ai_suggested_cat = db.Column(db.String(40))
    reported_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    inspection = db.relationship('Inspection', backref='incidents')
    post = db.relationship('CheckPost', backref='incidents')
    reporter = db.relationship('User', foreign_keys=[reported_by])
    assignee = db.relationship('User', foreign_keys=[assigned_to])


class IncidentTimeline(db.Model):
    __tablename__ = 'incident_timeline'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    incident_id = db.Column(db.String(36), db.ForeignKey('incidents.id'), nullable=False)
    from_status = db.Column(db.String(24))
    to_status = db.Column(db.String(24), nullable=False)
    note = db.Column(db.Text, nullable=False)
    acted_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    acted_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    incident = db.relationship('Incident', backref='timeline')
    actor = db.relationship('User', foreign_keys=[acted_by])


class Notification(db.Model):
    __tablename__ = 'notifications'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    recipient_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    recipient_role = db.Column(db.String(20))
    incident_id = db.Column(db.String(36), db.ForeignKey('incidents.id'))
    post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'))
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    severity = db.Column(db.String(20), nullable=False, default='MEDIUM')
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    channel = db.Column(db.String(20), nullable=False, default='IN_APP')
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    incident = db.relationship('Incident', foreign_keys=[incident_id])
    post = db.relationship('CheckPost', foreign_keys=[post_id])


class TripStatus:
    EXPECTED = 'EXPECTED'
    DEVIATED = 'DEVIATED'
    REACHED = 'REACHED'
    NOT_REACHED = 'NOT_REACHED'


class Route(db.Model):
    __tablename__ = 'routes'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    name = db.Column(db.String(140), nullable=False)
    expected_minutes = db.Column(db.Integer, nullable=False, default=60)
    grace_minutes = db.Column(db.Integer, nullable=False, default=15)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    stops = db.relationship('RouteStop', backref='route', order_by='RouteStop.stop_order', cascade='all, delete-orphan')
    trips = db.relationship('Trip', cascade='all, delete-orphan')


class RouteStop(db.Model):
    __tablename__ = 'route_stops'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    route_id = db.Column(db.String(36), db.ForeignKey('routes.id'), nullable=False)
    check_post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'), nullable=False)
    stop_order = db.Column(db.Integer, nullable=False)
    is_destination = db.Column(db.Boolean, nullable=False, default=False)

    check_post = db.relationship('CheckPost')


class Trip(db.Model):
    __tablename__ = 'trips'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    trip_no = db.Column(db.String(40), unique=True, nullable=False, index=True)
    route_id = db.Column(db.String(36), db.ForeignKey('routes.id'), nullable=False)
    vehicle_reg_no = db.Column(db.String(32), nullable=False, index=True)
    driver_name = db.Column(db.String(120))
    driver_phone_enc = db.Column(db.Text)
    declared_destination = db.Column(db.String(120))
    purpose = db.Column(db.String(160))
    status = db.Column(db.String(20), nullable=False, default=TripStatus.EXPECTED)
    post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'))
    officer_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    started_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)
    reached_at = db.Column(db.DateTime(timezone=True))
    closed_at = db.Column(db.DateTime(timezone=True))

    alert_sent = db.Column(db.Text, default='[]', nullable=False)

    route = db.relationship('Route', foreign_keys=[route_id], overlaps="trips")
    post = db.relationship('CheckPost', foreign_keys=[post_id])
    officer = db.relationship('User', foreign_keys=[officer_id])
    inspections = db.relationship('Inspection', backref='trip')
    sightings = db.relationship('TripSighting', backref='trip', order_by='TripSighting.seen_at.desc()')
    verified = db.Column(db.Boolean, nullable=False, default=False)
    verification_reason = db.Column(db.Text)
    verified_at = db.Column(db.DateTime(timezone=True))
    verified_by = db.Column(db.String(36), db.ForeignKey('users.id'))
    reached_late = db.Column(db.Boolean, nullable=False, default=False)
    last_seen_post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'))
    last_seen_at = db.Column(db.DateTime(timezone=True))

    verifier = db.relationship('User', foreign_keys=[verified_by])
    last_seen_post = db.relationship('CheckPost', foreign_keys=[last_seen_post_id])


class TripSighting(db.Model):
    __tablename__ = 'trip_sightings'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    trip_id = db.Column(db.String(36), db.ForeignKey('trips.id'), nullable=False)
    check_post_id = db.Column(db.String(36), db.ForeignKey('check_posts.id'), nullable=False)
    officer_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    vehicle_reg_no = db.Column(db.String(32), nullable=False)
    seen_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)
    notes = db.Column(db.Text)

    check_post = db.relationship('CheckPost')
    officer = db.relationship('User')


class RouteAlert(db.Model):
    __tablename__ = 'route_alerts'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    trip_id = db.Column(db.String(36), db.ForeignKey('trips.id'), nullable=False)
    alert_type = db.Column(db.String(20), nullable=False)  # ROUTE_DEVIATION / REACHED / NOT_REACHED
    alerted_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)
    alerted_to_officer_id = db.Column(db.String(36), db.ForeignKey('users.id'))

    trip = db.relationship('Trip', backref='alerts')


class TripAction(db.Model):
    __tablename__ = 'trip_actions'

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    trip_id = db.Column(db.String(36), db.ForeignKey('trips.id'), nullable=False)
    actor_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    action = db.Column(db.String(40), nullable=False)  # CALLED / REMARK / VERIFIED / INCIDENT
    reason = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    trip = db.relationship('Trip', backref='actions')


class AuditLog(db.Model):
    __tablename__ = 'audit_logs'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    actor_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    actor_role = db.Column(db.String(20))
    action = db.Column(db.String(60), nullable=False, index=True)
    entity_type = db.Column(db.String(40), nullable=False)
    entity_id = db.Column(db.String(80))
    ip_address = db.Column(db.String(60))
    metadata_json = db.Column(db.Text, nullable=False, default='{}')
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False, index=True)

    actor = db.relationship('User', foreign_keys=[actor_id])
