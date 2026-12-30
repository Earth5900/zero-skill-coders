from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from flask_socketio import join_room
from smg import db, socketio
from smg.helpers import next_reference_no, scoped_incidents_query, scoped_inspections_query
from smg.models import CheckPost, Incident, IncidentTimeline, Inspection, Notification, User
from smg.security import can_access_post, roles_required, write_audit_log

incidents_bp = Blueprint('incidents', __name__)

VIOLATION_CATEGORIES = [
    'UNACCOUNTED_CASH',
    'LIQUOR_SUSPECTED',
    'GIFT_FREEBIES',
    'CAMPAIGN_VIOLATION',
    'DOCUMENT_ISSUE',
    'PROHIBITED_ITEM',
    'SUSPICIOUS_MOVEMENT',
    'OTHER',
]
SEVERITIES = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL']
STATUS_FLOW = ['REPORTED', 'ACKNOWLEDGED', 'INVESTIGATING', 'CLOSED']


def handle_socket_connect():
    if not current_user.is_authenticated:
        return False
    if current_user.role in ('SUPERVISOR', 'ADMIN'):
        join_room('district_supervisors')
    if current_user.assigned_post_id:
        join_room(f'post_{current_user.assigned_post_id}')
    join_room(f'user_{current_user.id}')


def _emit_alert(notif: Notification, incident: Incident) -> bool:
    payload = {
        'id': notif.id,
        'title': notif.title,
        'message': notif.message,
        'severity': notif.severity,
        'incident_id': incident.id,
        'incident_no': incident.incident_no,
        'post_code': incident.post.code if incident.post else '',
        'vehicle_reg_no': incident.vehicle_reg_no,
        'status': incident.status,
    }
    try:
        socketio.emit('new_alert', payload, to='district_supervisors')
        socketio.emit('monitoring_update', payload, to='district_supervisors')
        if incident.post_id:
            socketio.emit('post_alert', payload, to=f'post_{incident.post_id}')
        return True
    except Exception:
        return False


@incidents_bp.route('/violations', methods=['GET', 'POST'])
@login_required
def list_incidents():
    if request.method == 'POST':
        inspection_id = (request.form.get('inspection_id') or '').strip()
        insp = db.session.get(Inspection, inspection_id)
        if not insp or not can_access_post(current_user, insp.post_id):
            flash('Invalid inspection or outside your assigned check post.', 'danger')
            return redirect(url_for('incidents.list_incidents'))

        category = (request.form.get('category') or 'OTHER').upper()
        if category not in VIOLATION_CATEGORIES:
            category = 'OTHER'
        severity = (request.form.get('severity') or 'MEDIUM').upper()
        if severity not in SEVERITIES:
            severity = 'MEDIUM'
        title = (request.form.get('title') or '').strip()
        if not title:
            flash('Incident title is required.', 'danger')
            return redirect(url_for('incidents.list_incidents', inspection_id=insp.id))

        # Auto-forward and assign to an active Supervisor
        supervisor = User.query.filter_by(role='SUPERVISOR', is_active_account=True).first()
        inc_no = next_reference_no('INC', Incident, 'incident_no')

        inc = Incident(
            incident_no=inc_no,
            inspection_id=insp.id,
            post_id=insp.post_id,
            vehicle_reg_no=insp.vehicle_reg_no,
            category=category,
            severity=severity,
            title=title,
            description=(request.form.get('description') or '').strip() or None,
            status='REPORTED',
            reported_by=current_user.id,
            assigned_to=supervisor.id if supervisor else None,
            latitude=insp.latitude,
            longitude=insp.longitude,
        )
        db.session.add(inc)
        db.session.flush()

        db.session.add(
            IncidentTimeline(
                incident_id=inc.id,
                from_status=None,
                to_status='REPORTED',
                note=f'Violation reported by {current_user.full_name} and auto-forwarded to supervisor.',
                acted_by=current_user.id,
            )
        )

        if insp.status == 'COMPLETED':
            insp.status = 'FLAGGED'

        notif = Notification(
            recipient_id=supervisor.id if supervisor else None,
            recipient_role='SUPERVISOR',
            incident_id=inc.id,
            post_id=insp.post_id,
            title=f'[{severity}] {inc_no}: {title}',
            message=f'Vehicle {insp.vehicle_reg_no} at {insp.post.code} — {category.replace("_", " ")}.',
            severity=severity,
            channel='IN_APP',
        )
        db.session.add(notif)
        try:
            db.session.commit()
        except Exception as err:
            db.session.rollback()
            flash(f'Could not save violation due to a database error: {err}', 'danger')
            return redirect(url_for('incidents.list_incidents', inspection_id=insp.id))

        write_audit_log(
            'INCIDENT_REPORT',
            'INCIDENT',
            inc.id,
            {'incident_no': inc_no, 'severity': severity, 'category': category},
        )
        emitted = _emit_alert(notif, inc)
        if emitted:
            flash(f'Incident {inc_no} reported and live alert sent to Supervisors.', 'warning')
        else:
            flash(
                f'Incident {inc_no} saved and queued in Supervisor Alerts (live push unavailable).',
                'warning',
            )
        return redirect(url_for('incidents.detail', incident_id=inc.id))

    selected_insp_id = (request.args.get('inspection_id') or '').strip()
    status_filter = (request.args.get('status') or '').strip().upper()
    query = scoped_incidents_query(current_user)
    if status_filter in STATUS_FLOW:
        query = query.filter(Incident.status == status_filter)
    items = query.limit(100).all()
    inspections = scoped_inspections_query(current_user).limit(60).all()

    return render_template(
        'incidents/list.html',
        incidents=items,
        inspections=inspections,
        selected_insp_id=selected_insp_id,
        categories=VIOLATION_CATEGORIES,
        severities=SEVERITIES,
        status_flow=STATUS_FLOW,
        status_filter=status_filter,
    )


@incidents_bp.route('/violations/<incident_id>')
@login_required
def detail(incident_id: str):
    inc = db.session.get(Incident, incident_id)
    if not inc:
        abort(404)
    if not can_access_post(current_user, inc.post_id):
        abort(403)

    timeline = (
        IncidentTimeline.query.filter_by(incident_id=inc.id)
        .order_by(IncidentTimeline.acted_at.asc())
        .all()
    )
    return render_template(
        'incidents/detail.html',
        inc=inc,
        timeline=timeline,
        status_flow=STATUS_FLOW,
    )


@incidents_bp.route('/violations/<incident_id>/status', methods=['POST'])
@login_required
@roles_required('SUPERVISOR', 'ADMIN')
def update_status(incident_id: str):
    inc = db.session.get(Incident, incident_id)
    if not inc:
        abort(404)

    new_status = (request.form.get('status') or '').upper()
    note = (request.form.get('note') or '').strip()
    if new_status not in STATUS_FLOW or not note:
        flash('Valid status and an action note are required.', 'danger')
        return redirect(url_for('incidents.detail', incident_id=inc.id))

    old_status = inc.status
    inc.status = new_status
    inc.assigned_to = current_user.id

    db.session.add(
        IncidentTimeline(
            incident_id=inc.id,
            from_status=old_status,
            to_status=new_status,
            note=note,
            acted_by=current_user.id,
        )
    )

    notif = Notification(
        recipient_id=inc.reported_by,
        recipient_role='OFFICER',
        incident_id=inc.id,
        post_id=inc.post_id,
        title=f'{inc.incident_no} updated: {new_status}',
        message=f'{current_user.full_name}: {note}',
        severity=inc.severity,
        channel='IN_APP',
    )
    db.session.add(notif)
    db.session.commit()

    write_audit_log(
        'INCIDENT_STATUS_UPDATE',
        'INCIDENT',
        inc.id,
        {'from': old_status, 'to': new_status, 'incident_no': inc.incident_no},
    )
    socketio.emit(
        'new_alert',
        {
            'id': notif.id,
            'title': notif.title,
            'message': notif.message,
            'severity': notif.severity,
            'incident_id': inc.id,
            'incident_no': inc.incident_no,
            'status': new_status,
        },
        to=f'user_{inc.reported_by}',
    )
    socketio.emit('monitoring_update', {'incident_no': inc.incident_no, 'status': new_status}, to='district_supervisors')

    flash(f'Incident {inc.incident_no} moved from {old_status} to {new_status}.', 'success')
    return redirect(url_for('incidents.detail', incident_id=inc.id))


@incidents_bp.route('/monitoring')
@login_required
@roles_required('SUPERVISOR', 'ADMIN')
def monitoring():
    posts = CheckPost.query.order_by(CheckPost.code).all()
    post_cards = []
    for p in posts:
        total_insp = Inspection.query.filter_by(post_id=p.id).count()
        completed = Inspection.query.filter_by(post_id=p.id, status='COMPLETED').count()
        pending_or_flagged = Inspection.query.filter(
            Inspection.post_id == p.id,
            Inspection.status.in_(['DRAFT', 'FLAGGED', 'DETAINED']),
        ).count()
        violations = Incident.query.filter_by(post_id=p.id).count()
        open_violations = Incident.query.filter(
            Incident.post_id == p.id, Incident.status != 'CLOSED'
        ).count()
        post_cards.append({
            'post': p,
            'total_insp': total_insp,
            'completed': completed,
            'pending_or_flagged': pending_or_flagged,
            'violations': violations,
            'open_violations': open_violations,
        })

    recent_incidents = Incident.query.order_by(Incident.reported_at.desc()).limit(10).all()
    totals = {
        'active_posts': sum(1 for c in post_cards if c['post'].status == 'ACTIVE'),
        'total_insp': sum(c['total_insp'] for c in post_cards),
        'open_violations': sum(c['open_violations'] for c in post_cards),
    }
    return render_template(
        'incidents/monitoring.html',
        post_cards=post_cards,
        recent_incidents=recent_incidents,
        totals=totals,
    )


@incidents_bp.route('/notifications')
@login_required
def notifications():
    q = Notification.query.order_by(Notification.created_at.desc())
    if current_user.role == 'OFFICER':
        q = q.filter(
            db.or_(
                Notification.recipient_id == current_user.id,
                Notification.post_id == current_user.assigned_post_id,
            )
        )
    items = q.limit(60).all()
    return render_template('incidents/notifications.html', notifications=items)


@incidents_bp.route('/notifications/<notif_id>/read', methods=['POST'])
@login_required
def mark_read(notif_id: str):
    notif = db.session.get(Notification, notif_id)
    if notif:
        notif.is_read = True
        db.session.commit()
    return redirect(url_for('incidents.notifications'))


@incidents_bp.route('/notifications/read-all', methods=['POST'])
@login_required
def mark_all_read():
    q = Notification.query.filter_by(is_read=False)
    if current_user.role == 'OFFICER':
        q = q.filter(
            db.or_(
                Notification.recipient_id == current_user.id,
                Notification.post_id == current_user.assigned_post_id,
            )
        )
    q.update({'is_read': True}, synchronize_session=False)
    db.session.commit()
    flash('All alerts marked as read.', 'info')
    return redirect(url_for('incidents.notifications'))
