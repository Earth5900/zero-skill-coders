from datetime import datetime, timezone
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from smg import db, socketio
from smg.helpers import next_reference_no
from smg.models import (CheckPost, Incident, IncidentTimeline, Inspection, Notification, Route, RouteAlert, RouteStop, Trip, TripAction, TripStatus, User)
from smg.security import can_access_post, encrypt_text, roles_required, write_audit_log

routes_bp = Blueprint('routes', __name__)

TRIP_STATUSES = ['EXPECTED', 'DEVIATED', 'REACHED', 'NOT_REACHED']
ALERT_TYPES = ['ROUTE_DEVIATION', 'REACHED', 'NOT_REACHED']


def _alert_sent(trip, alert_type):
    import json
    try:
        return alert_type in (json.loads(trip.alert_sent or '[]'))
    except Exception:
        return False


def _mark_alert_sent(trip, alert_type):
    import json
    try:
        sent = json.loads(trip.alert_sent or '[]')
    except Exception:
        sent = []
    if alert_type not in sent:
        sent.append(alert_type)
        trip.alert_sent = json.dumps(sent)


def _send_alert(trip, alert_type, message, post=None):
    if _alert_sent(trip, alert_type):
        return
    _mark_alert_sent(trip, alert_type)
    db.session.add(RouteAlert(trip_id=trip.id, alert_type=alert_type, alerted_to_officer_id=current_user.id if current_user.is_authenticated else None))
    db.session.commit()
    payload = {
        'trip_id': trip.id,
        'trip_no': trip.trip_no,
        'vehicle_reg_no': trip.vehicle_reg_no,
        'driver_name': trip.driver_name,
        'declared_destination': trip.declared_destination,
        'alert_type': alert_type,
        'message': message,
        'post_code': post.code if post else '',
        'time': datetime.now(timezone.utc).isoformat(),
    }
    # recording officer
    socketio.emit('route_alert', payload, to=f'user_{trip.officer_id}')
    # officers at the post where seen
    if post:
        socketio.emit('route_alert', payload, to=f'post_{post.id}')
    # supervisors
    socketio.emit('route_alert', payload, to='district_supervisors')
    write_audit_log('ROUTE_ALERT', 'TRIP', trip.id, {'alert_type': alert_type, 'trip_no': trip.trip_no})


@routes_bp.route('/routes')
@login_required
@roles_required('ADMIN')
def list_routes():
    routes = Route.query.order_by(Route.code).all()
    return render_template('routes/list.html', routes=routes)


@routes_bp.route('/routes/new', methods=['GET', 'POST'])
@login_required
@roles_required('ADMIN')
def new_route():
    posts = CheckPost.query.order_by(CheckPost.code).all()
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        expected = int(request.form.get('expected_minutes') or 60)
        grace = int(request.form.get('grace_minutes') or 15)
        if not name:
            flash('Route name is required.', 'danger')
            return redirect(url_for('routes.new_route'))
        code = next_reference_no('RTE', Route, 'code')
        route = Route(code=code, name=name, expected_minutes=expected, grace_minutes=grace, is_active=True)
        db.session.add(route)
        db.session.flush()
        order = 0
        for cp_id in request.form.getlist('check_post_id'):
            is_dest = (request.form.get('destination_post_id') == cp_id)
            order += 1
            db.session.add(RouteStop(route_id=route.id, check_post_id=cp_id, stop_order=order, is_destination=is_dest))
        db.session.commit()
        flash(f'Route {code} created.', 'success')
        return redirect(url_for('routes.list_routes'))
    return render_template('routes/new.html', posts=posts)


@routes_bp.route('/trips')
@login_required
def list_trips():
    q = Trip.query.order_by(Trip.started_at.desc())
    if current_user.role == 'OFFICER':
        q = q.filter_by(officer_id=current_user.id)
    trips = q.limit(100).all()
    return render_template('routes/trips.html', trips=trips)


@routes_bp.route('/trips/<trip_id>')
@login_required
def trip_detail(trip_id):
    trip = db.session.get(Trip, trip_id)
    if not trip:
        abort(404)
    if current_user.role == 'OFFICER' and trip.officer_id != current_user.id:
        abort(403)
    return render_template('routes/trip_detail.html', trip=trip)


@routes_bp.route('/trips/<trip_id>/action', methods=['POST'])
@login_required
def trip_action(trip_id):
    trip = db.session.get(Trip, trip_id)
    if not trip:
        abort(404)
    action = (request.form.get('action') or '').upper()
    reason = (request.form.get('reason') or '').strip()
    if action not in ('CALLED', 'REMARK', 'VERIFIED', 'INCIDENT'):
        flash('Invalid action.', 'danger')
        return redirect(url_for('routes.trip_detail', trip_id=trip.id))
    if action in ('CALLED', 'REMARK', 'INCIDENT'):
        if current_user.role == 'OFFICER' and trip.officer_id != current_user.id:
            abort(403)
    if action == 'VERIFIED' and not reason:
        flash('A reason is required to mark verified.', 'danger')
        return redirect(url_for('routes.trip_detail', trip_id=trip.id))
    if action == 'VERIFIED':
        trip.verified = True
        trip.verification_reason = reason
        trip.verified_at = datetime.now(timezone.utc)
        trip.verified_by = current_user.id
        db.session.add(trip)
    db.session.add(TripAction(trip_id=trip.id, actor_id=current_user.id, action=action, reason=reason or None))
    db.session.commit()
    write_audit_log('TRIP_ACTION', 'TRIP', trip.id, {'action': action, 'trip_no': trip.trip_no})
    flash(f'Trip action recorded: {action}.', 'success')
    return redirect(url_for('routes.trip_detail', trip_id=trip.id))


@routes_bp.route('/trips/<trip_id>/incident', methods=['POST'])
@login_required
def trip_incident(trip_id):
    trip = db.session.get(Trip, trip_id)
    if not trip:
        abort(404)
    if current_user.role == 'OFFICER' and trip.officer_id != current_user.id:
        abort(403)
    title = (request.form.get('title') or '').strip()
    category = (request.form.get('category') or 'OTHER').upper()
    severity = (request.form.get('severity') or 'MEDIUM').upper()
    if not title:
        flash('Incident title is required.', 'danger')
        return redirect(url_for('routes.trip_detail', trip_id=trip.id))
    inc_no = next_reference_no('INC', Incident, 'incident_no')
    inc = Incident(
        incident_no=inc_no,
        inspection_id=None,
        post_id=trip.post_id,
        vehicle_reg_no=trip.vehicle_reg_no,
        category=category,
        severity=severity,
        title=title,
        description=f'Linked to route trip {trip.trip_no}.',
        status='REPORTED',
        reported_by=current_user.id,
        assigned_to=None,
        latitude=None,
        longitude=None,
    )
    db.session.add(inc)
    db.session.commit()
    write_audit_log('TRIP_INCIDENT', 'TRIP', trip.id, {'incident_no': inc_no, 'trip_no': trip.trip_no})
    flash(f'Incident {inc_no} created for trip {trip.trip_no}.', 'success')
    return redirect(url_for('routes.trip_detail', trip_id=trip.id))
