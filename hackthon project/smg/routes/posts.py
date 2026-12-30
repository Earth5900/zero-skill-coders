import json
from datetime import datetime, timezone
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError
from smg import db
from smg.helpers import scoped_evidence_query, scoped_incidents_query, scoped_inspections_query, scoped_posts_query
from smg.models import CheckPost, GisLayer, Incident, Inspection, PoliceStation, PostDeployment, User
from smg.security import roles_required, write_audit_log

posts_bp = Blueprint('posts', __name__)

VALID_STATUSES = {'ACTIVE', 'STANDBY', 'INACTIVE', 'MAINTENANCE'}
VALID_SHIFTS = {'MORNING', 'EVENING', 'NIGHT'}


@posts_bp.route('/check-posts')
@login_required
def list_posts():
    posts = scoped_posts_query(current_user).all()
    stations = PoliceStation.query.order_by(PoliceStation.name).all()
    officers = User.query.filter_by(role='OFFICER', is_active_account=True).order_by(User.full_name).all()

    post_stats = {}
    for p in posts:
        active_deps = PostDeployment.query.filter_by(post_id=p.id, is_active=True).all()
        post_stats[p.id] = {
            'deployments': active_deps,
            'inspections': Inspection.query.filter_by(post_id=p.id).count(),
            'incidents': Incident.query.filter_by(post_id=p.id).count(),
            'open_incidents': Incident.query.filter(
                Incident.post_id == p.id, Incident.status != 'CLOSED'
            ).count(),
        }

    return render_template(
        'posts/check_posts.html',
        posts=posts,
        stations=stations,
        officers=officers,
        post_stats=post_stats,
    )


@posts_bp.route('/check-posts/new', methods=['POST'])
@login_required
@roles_required('ADMIN')
def create_post():
    code = (request.form.get('code') or '').strip().upper()
    name = (request.form.get('name') or '').strip()
    jurisdiction = (request.form.get('jurisdiction') or '').strip()
    road_name = (request.form.get('road_name') or '').strip() or None
    station_id = (request.form.get('station_id') or '').strip() or None
    status = (request.form.get('status') or 'ACTIVE').upper()
    try:
        lat = float(request.form.get('latitude') or '')
        lng = float(request.form.get('longitude') or '')
    except ValueError:
        flash('Valid numeric latitude and longitude are required.', 'danger')
        return redirect(url_for('posts.list_posts'))

    if not code or not name or not jurisdiction or status not in VALID_STATUSES:
        flash('Code, name, jurisdiction, and valid status are required.', 'danger')
        return redirect(url_for('posts.list_posts'))
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        flash('Coordinates are out of valid latitude/longitude bounds.', 'danger')
        return redirect(url_for('posts.list_posts'))

    post = CheckPost(
        code=code,
        name=name,
        station_id=station_id,
        jurisdiction=jurisdiction,
        road_name=road_name,
        status=status,
        latitude=lat,
        longitude=lng,
    )
    try:
        db.session.add(post)
        db.session.commit()
        write_audit_log('POST_CREATE', 'CHECK_POST', post.id, {'code': code, 'lat': lat, 'lng': lng})
        flash(f'Created check post {code} — {name}.', 'success')
    except IntegrityError:
        db.session.rollback()
        flash(f'Check post code {code} already exists.', 'danger')
    return redirect(url_for('posts.list_posts'))


@posts_bp.route('/check-posts/<post_id>/update', methods=['POST'])
@login_required
@roles_required('ADMIN')
def update_post(post_id: str):
    post = db.session.get(CheckPost, post_id)
    if not post:
        flash('Check post not found.', 'danger')
        return redirect(url_for('posts.list_posts'))

    status = (request.form.get('status') or post.status).upper()
    if status not in VALID_STATUSES:
        flash('Invalid operational status.', 'danger')
        return redirect(url_for('posts.list_posts'))

    try:
        post.latitude = float(request.form.get('latitude') or post.latitude)
        post.longitude = float(request.form.get('longitude') or post.longitude)
    except ValueError:
        flash('Invalid latitude/longitude value.', 'danger')
        return redirect(url_for('posts.list_posts'))

    post.name = (request.form.get('name') or post.name).strip()
    post.jurisdiction = (request.form.get('jurisdiction') or post.jurisdiction).strip()
    post.road_name = (request.form.get('road_name') or '').strip() or None
    post.station_id = (request.form.get('station_id') or '').strip() or None
    post.status = status
    db.session.commit()

    write_audit_log(
        'POST_UPDATE',
        'CHECK_POST',
        post.id,
        {'code': post.code, 'status': status, 'lat': post.latitude, 'lng': post.longitude},
    )
    flash(f'Updated check post {post.code}.', 'success')
    return redirect(url_for('posts.list_posts'))


@posts_bp.route('/check-posts/<post_id>/deploy', methods=['POST'])
@login_required
@roles_required('ADMIN')
def deploy_officer(post_id: str):
    post = db.session.get(CheckPost, post_id)
    officer_id = (request.form.get('officer_id') or '').strip()
    shift = (request.form.get('shift_name') or 'MORNING').upper()
    officer = db.session.get(User, officer_id) if officer_id else None

    if not post or not officer or officer.role != 'OFFICER' or shift not in VALID_SHIFTS:
        flash('Select a valid officer, post, and shift.', 'danger')
        return redirect(url_for('posts.list_posts'))

    now = datetime.now(timezone.utc)
    previous = PostDeployment.query.filter_by(officer_id=officer.id, is_active=True).all()
    for dep in previous:
        dep.is_active = False
        dep.assigned_to = now

    db.session.add(
        PostDeployment(
            post_id=post.id,
            officer_id=officer.id,
            shift_name=shift,
            is_active=True,
            assigned_by=current_user.id,
        )
    )
    db.session.commit()
    write_audit_log(
        'POST_DEPLOY',
        'CHECK_POST',
        post.id,
        {'officer': officer.email, 'shift': shift},
    )
    flash(f'Deployed {officer.full_name} to {post.code} ({shift} shift).', 'success')
    return redirect(url_for('posts.list_posts'))


@posts_bp.route('/map')
@login_required
def gis_map():
    return render_template('posts/map.html')


@posts_bp.route('/api/map-data')
@login_required
def map_data():
    posts = scoped_posts_query(current_user).all()
    stations = PoliceStation.query.all() if current_user.role in ('SUPERVISOR', 'ADMIN') else []
    incidents = scoped_incidents_query(current_user).limit(50).all()
    evidence = (
        scoped_evidence_query(current_user)
        .filter_by()
        .limit(50)
        .all()
    )
    gps_inspections = (
        scoped_inspections_query(current_user)
        .filter(Inspection.latitude.isnot(None), Inspection.longitude.isnot(None))
        .limit(100)
        .all()
    )
    layers = GisLayer.query.all()

    return jsonify({
        'posts': [
            {
                'id': p.id,
                'code': p.code,
                'name': p.name,
                'status': p.status,
                'jurisdiction': p.jurisdiction,
                'road': p.road_name or '',
                'station': p.station.name if p.station else 'Unassigned',
                'lat': p.latitude,
                'lng': p.longitude,
                'inspections': Inspection.query.filter_by(post_id=p.id).count(),
                'open_incidents': Incident.query.filter(
                    Incident.post_id == p.id, Incident.status != 'CLOSED'
                ).count(),
            }
            for p in posts
        ],
        'stations': [
            {
                'name': s.name,
                'code': s.code,
                'contact': s.contact_number or '',
                'lat': s.latitude,
                'lng': s.longitude,
            }
            for s in stations
            if s.latitude is not None and s.longitude is not None
        ],
        'incidents': [
            {
                'id': i.id,
                'incident_no': i.incident_no,
                'title': i.title,
                'category': i.category,
                'severity': i.severity,
                'status': i.status,
                'vehicle_reg_no': i.vehicle_reg_no,
                'lat': i.latitude if i.latitude is not None else i.post.latitude,
                'lng': i.longitude if i.longitude is not None else i.post.longitude,
            }
            for i in incidents
        ],
        'evidence': [
            {
                'id': e.id,
                'evidence_no': e.evidence_no,
                'category': e.category,
                'description': e.description or '',
                'lat': e.latitude,
                'lng': e.longitude,
            }
            for e in evidence
            if e.latitude is not None and e.longitude is not None
        ],
        'gps_inspections': [
            {
                'id': i.id,
                'reference_no': i.reference_no,
                'vehicle_reg_no': i.vehicle_reg_no,
                'officer': i.officer.full_name,
                'post_code': i.post.code if i.post else '',
                'inspected_at': i.inspected_at.isoformat() if i.inspected_at else '',
                'source': i.location_source or 'UNKNOWN',
                'accuracy': i.gps_accuracy_m,
                'lat': i.latitude,
                'lng': i.longitude,
            }
            for i in gps_inspections
            if i.latitude is not None and i.longitude is not None
        ],
        'layers': [
            {
                'layer_type': l.layer_type,
                'name': l.name,
                'geojson': json.loads(l.geojson_text),
            }
            for l in layers
        ],
    })
