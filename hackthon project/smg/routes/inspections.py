from datetime import date, datetime, timezone
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from smg import db, socketio
from smg.helpers import (
    next_reference_no,
    normalize_reg_no,
    save_encrypted_file,
    scoped_inspections_query,
    scoped_posts_query,
    validate_upload,
)
from smg.models import (
    ElectionCycle,
    EvidenceItem,
    Inspection,
    InspectionDocument,
    InspectionPerson,
    Route,
    TripStatus,
)
from smg.security import can_access_post, encrypt_text, mask_identifier, sha256_hex, write_audit_log

inspections_bp = Blueprint('inspections', __name__)

VEHICLE_TYPES = ['TWO_WHEELER', 'AUTO', 'CAR', 'SUV', 'VAN', 'TRUCK', 'BUS', 'OTHER']
SHIVAMOGGA_PLACES = ['Shivamogga', 'Bhadravati', 'Sagara', 'Thirthahalli', 'Hosanagara', 'Soraba', 'Shikaripura', 'Other']
TRAVEL_PURPOSES = ['Personal', 'Business', 'Goods Transport', 'Medical', 'Family Visit', 'Election Duty', 'Other']
MAKES_BY_TYPE = {
 'CAR': ['Maruti Suzuki', 'Hyundai', 'Honda', 'Toyota', 'Tata', 'Mahindra', 'Other'],
 'SUV': ['Mahindra', 'Toyota', 'Hyundai', 'Tata', 'Kia', 'Other'],
 'TWO_WHEELER': ['Hero', 'Honda', 'Bajaj', 'TVS', 'Yamaha', 'Other'],
 'AUTO': ['Bajaj', 'Piaggio', 'TVS', 'Other'],
 'VAN': ['Maruti Suzuki', 'Force', 'Tata', 'Other'],
 'TRUCK': ['Tata', 'Ashok Leyland', 'Mahindra', 'Other'],
 'BUS': ['Tata', 'Ashok Leyland', 'Volvo', 'Other'],
 'OTHER': ['Other'],
}
STANDARD_DOCS = ['DL', 'RC', 'INSURANCE', 'FITNESS', 'PERMIT']
DOC_STATUSES = ['PENDING', 'VERIFIED', 'MISSING', 'EXPIRED', 'INCONSISTENT']
INSPECTION_STATUSES = ['COMPLETED', 'FLAGGED', 'DETAINED', 'DRAFT']


@inspections_bp.route('/inspections')
@login_required
def list_inspections():
    q = (request.args.get('q') or '').strip()
    status_filter = (request.args.get('status') or '').strip().upper()
    query = scoped_inspections_query(current_user)

    if q:
        norm = normalize_reg_no(q)
        query = query.filter(
            db.or_(
                Inspection.vehicle_reg_no.ilike(f'%{norm or q}%'),
                Inspection.reference_no.ilike(f'%{q}%'),
                Inspection.destination.ilike(f'%{q}%'),
            )
        )
    if status_filter in INSPECTION_STATUSES:
        query = query.filter(Inspection.status == status_filter)

    items = query.limit(100).all()
    posts = scoped_posts_query(current_user).all()
    routes = Route.query.filter_by(is_active=True).order_by(Route.code).all()

    past_regs = (
        db.session.query(Inspection.vehicle_reg_no, Inspection.vehicle_type, Inspection.vehicle_make_model)
        .distinct()
        .order_by(Inspection.vehicle_reg_no)
        .limit(200)
        .all()
    )

    vehicle_history = []
    if q:
        norm = normalize_reg_no(q)
        if norm:
            vehicle_history = (
                scoped_inspections_query(current_user)
                .filter(Inspection.vehicle_reg_no == norm)
                .all()
            )

    return render_template(
        'inspections/list.html',
        inspections=items,
        posts=posts,
        vehicle_types=VEHICLE_TYPES,
        q=q,
        status_filter=status_filter,
        vehicle_history=vehicle_history,
        past_regs=past_regs,
        shivamogga_places=SHIVAMOGGA_PLACES,
        travel_purposes=TRAVEL_PURPOSES,
        makes_by_type=MAKES_BY_TYPE,
        routes=routes,
    )


@inspections_bp.route('/inspections/new', methods=['POST'])
@login_required
def create_inspection():
    reg_no = normalize_reg_no(request.form.get('vehicle_reg_no') or '')
    vehicle_type = (request.form.get('vehicle_type') or 'CAR').upper()
    if vehicle_type not in VEHICLE_TYPES:
        vehicle_type = 'OTHER'

    post_id = (request.form.get('post_id') or current_user.assigned_post_id or '').strip()
    if not reg_no or len(reg_no) < 4:
        flash('Enter a valid vehicle registration number (e.g., KA14AB1234).', 'danger')
        return redirect(url_for('inspections.list_inspections'))

    if not post_id or not can_access_post(current_user, post_id):
        flash('You can only record inspections at your assigned check post.', 'danger')
        return redirect(url_for('inspections.list_inspections'))

    from smg.models import CheckPost
    post = db.session.get(CheckPost, post_id)
    if not post:
        flash('Selected check post not found.', 'danger')
        return redirect(url_for('inspections.list_inspections'))

    active_cycle = ElectionCycle.query.filter_by(is_active=True).first()
    ref_no = next_reference_no('SMG', Inspection, 'reference_no')

    insp = Inspection(
        reference_no=ref_no,
        election_cycle_id=active_cycle.id if active_cycle else None,
        post_id=post.id,
        officer_id=current_user.id,
        vehicle_reg_no=reg_no,
        vehicle_type=vehicle_type,
        vehicle_make_model=((request.form.get('vehicle_make_model_other') if request.form.get('vehicle_make_model')=='OTHER' else request.form.get('vehicle_make_model')) or '').strip() or None,
        origin=((request.form.get('origin_other') if request.form.get('origin')=='OTHER' else request.form.get('origin')) or '').strip() or None,
        destination=((request.form.get('destination_other') if request.form.get('destination')=='OTHER' else request.form.get('destination')) or '').strip() or None,
        travel_purpose=((request.form.get('travel_purpose_other') if request.form.get('travel_purpose')=='OTHER' else request.form.get('travel_purpose')) or '').strip() or None,
        latitude=(float(request.form.get('latitude')) if request.form.get('latitude') else post.latitude),
        longitude=(float(request.form.get('longitude')) if request.form.get('longitude') else post.longitude),
        gps_accuracy_m=(float(request.form.get('gps_accuracy_m')) if request.form.get('gps_accuracy_m') else None),
        gps_captured_at=(datetime.now(timezone.utc) if request.form.get('latitude') else None),
        location_source=('GPS_CAPTURED' if request.form.get('latitude') else 'CHECK_POST_FALLBACK'),
        status=(request.form.get('status') or 'COMPLETED').upper()
        if (request.form.get('status') or '').upper() in INSPECTION_STATUSES
        else 'COMPLETED',
        remarks=(request.form.get('remarks') or '').strip() or None,
    )
    db.session.add(insp)
    db.session.flush()

    # ---- Route / trip detection ----
    from smg.models import Route, RouteAlert, RouteStop, Trip, TripAction, TripSighting
    import json

    def _alert_sent(trip, alert_type, post_id=None):
        try:
            sent = json.loads(trip.alert_sent or '[]')
        except Exception:
            sent = []
        key = f'{alert_type}:{post_id or "global"}'
        return key in sent

    def _mark_alert_sent(trip, alert_type, post_id=None):
        try:
            sent = json.loads(trip.alert_sent or '[]')
        except Exception:
            sent = []
        key = f'{alert_type}:{post_id or "global"}'
        if key not in sent:
            sent.append(key)
            trip.alert_sent = json.dumps(sent)

    def _send_alert(trip, alert_type, message, post=None, actor=None):
        if _alert_sent(trip, alert_type, post.id if post else None):
            return
        _mark_alert_sent(trip, alert_type, post.id if post else None)
        db.session.add(RouteAlert(trip_id=trip.id, alert_type=alert_type, alerted_to_officer_id=(actor or current_user).id))
        db.session.commit()
        payload = {
            'trip_id': trip.id,
            'trip_no': trip.trip_no,
            'vehicle_reg_no': trip.vehicle_reg_no,
            'driver_name': trip.driver_name,
            'declared_destination': trip.declared_destination,
            'declared_route': trip.route.name if trip.route else '',
            'alert_type': alert_type,
            'message': message,
            'post_code': post.code if post else '',
            'last_seen_post': post.code if post else '',
            'time': datetime.now(timezone.utc).isoformat(),
        }
        socketio.emit('route_alert', payload, to=f'user_{trip.officer_id}')
        if post:
            socketio.emit('route_alert', payload, to=f'post_{post.id}')
        socketio.emit('route_alert', payload, to='district_supervisors')
        write_audit_log('ROUTE_ALERT', 'TRIP', trip.id, {'alert_type': alert_type, 'trip_no': trip.trip_no})

    route_id = (request.form.get('route_id') or '').strip() or None
    insp.route_id = route_id

    def _post_on_route(route, post_id):
        return any(s.check_post_id == post_id for s in route.stops)

    def _route_position(route, post_id):
        for s in route.stops:
            if s.check_post_id == post_id:
                return s
        return None

    active_trip = (
        Trip.query.filter_by(vehicle_reg_no=reg_no, verified=False)
        .filter(Trip.status.in_([TripStatus.EXPECTED, TripStatus.DEVIATED, TripStatus.NOT_REACHED]))
        .order_by(Trip.started_at.desc())
        .first()
    )

    # Record sighting at ANY check post for any active unverified trip
    if active_trip:
        sighting = TripSighting(
            trip_id=active_trip.id,
            check_post_id=post.id,
            officer_id=current_user.id,
            vehicle_reg_no=reg_no,
            seen_at=datetime.now(timezone.utc),
            notes=f'Seen at {post.code}',
        )
        db.session.add(sighting)
        active_trip.last_seen_post_id = post.id
        active_trip.last_seen_at = datetime.now(timezone.utc)
        route = active_trip.route
        cur_stop = _route_position(route, post_id)
        dest_stop = next((s for s in route.stops if s.is_destination), None)
        now = datetime.now(timezone.utc)
        late = False
        if dest_stop and route and active_trip.started_at:
            started = active_trip.started_at
            if started.tzinfo is not None:
                started = started.replace(tzinfo=None)
            limit = started + __import__('datetime').timedelta(
                minutes=(route.expected_minutes + route.grace_minutes)
            )
            late = now.replace(tzinfo=None) > limit
        if cur_stop and cur_stop.is_destination:
            active_trip.status = TripStatus.REACHED
            active_trip.reached_at = now
            if late:
                active_trip.reached_late = True
            _send_alert(active_trip, 'REACHED', f'Vehicle {reg_no} reached {post.code}.' + (' LATE' if late else ''), post, actor=current_user)
        elif not cur_stop:
            active_trip.status = TripStatus.DEVIATED
            _send_alert(active_trip, 'ROUTE_DEVIATION', f'Vehicle {reg_no} seen at {post.code}, off declared route.', post, actor=current_user)
        else:
            # intermediate on-route post: keep status until verified
            if active_trip.status == TripStatus.EXPECTED:
                active_trip.status = TripStatus.EXPECTED
        active_trip.post_id = post.id
        db.session.add(active_trip)

    # Create a new trip only when a route is chosen and no active unverified trip exists
    if route_id and not active_trip:
        route = db.session.get(Route, route_id)
        if route and route.is_active and can_access_post(current_user, post_id):
            trip_no = next_reference_no('TRP', Trip, 'trip_no')
            trip = Trip(
                trip_no=trip_no,
                route_id=route.id,
                vehicle_reg_no=reg_no,
                driver_name=(request.form.get('driver_name') or '').strip() or None,
                driver_phone_enc=encrypt_text((request.form.get('driver_phone') or '').strip()) if (request.form.get('driver_phone') or '').strip() else None,
                declared_destination=(request.form.get('destination') or '').strip() or None,
                purpose=(request.form.get('travel_purpose') or '').strip() or None,
                status=TripStatus.EXPECTED,
                post_id=post.id,
                officer_id=current_user.id,
                started_at=datetime.now(timezone.utc),
            )
            db.session.add(trip)
            db.session.flush()
            insp.trip_id = trip.id
            active_trip = trip
            # record initial sighting at creation post
            db.session.add(TripSighting(
                trip_id=trip.id, check_post_id=post.id, officer_id=current_user.id,
                vehicle_reg_no=reg_no, seen_at=datetime.now(timezone.utc),
                notes=f'Started at {post.code}',
            ))

    db.session.commit()
    driver_name = (request.form.get('driver_name') or '').strip()
    if driver_name:
        phone = (request.form.get('driver_phone') or '').strip()
        id_num = (request.form.get('driver_id_number') or '').strip()
        db.session.add(
            InspectionPerson(
                inspection_id=insp.id,
                person_role='DRIVER',
                full_name=driver_name,
                phone_enc=encrypt_text(phone) if phone else None,
                id_type=(request.form.get('driver_id_type') or 'DL').upper(),
                id_number_enc=encrypt_text(id_num) if id_num else None,
                id_masked=mask_identifier(id_num) if id_num else None,
                legal_basis_note='Election check post verification',
            )
        )

    # Create standard 5-document checklist
    for doc_type in STANDARD_DOCS:
        db.session.add(
            InspectionDocument(
                inspection_id=insp.id,
                doc_type=doc_type,
                is_checked=False,
                status='PENDING',
            )
        )

    db.session.commit()
    write_audit_log(
        'INSPECTION_CREATE',
        'INSPECTION',
        insp.id,
        {'reference_no': ref_no, 'vehicle': reg_no, 'post': post.code},
    )
    flash(f'Inspection {ref_no} recorded for {reg_no}.', 'success')
    if active_trip and not active_trip.verified and active_trip.status in (
        TripStatus.DEVIATED, TripStatus.NOT_REACHED
    ):
        flash(
            f'ROUTE ALERT: Vehicle {reg_no} is {active_trip.status.lower()} on route {active_trip.route.name if active_trip.route else ""}. '
            f'Re-check this vehicle. Declared destination: {active_trip.declared_destination or "—"}.',
            'route_banner',
        )
    return redirect(url_for('inspections.detail', inspection_id=insp.id))


@inspections_bp.route('/inspections/<inspection_id>')
@login_required
def detail(inspection_id: str):
    insp = db.session.get(Inspection, inspection_id)
    if not insp:
        abort(404)
    if not can_access_post(current_user, insp.post_id):
        abort(403)

    history = (
        scoped_inspections_query(current_user)
        .filter(Inspection.vehicle_reg_no == insp.vehicle_reg_no, Inspection.id != insp.id)
        .limit(10)
        .all()
    )
    return render_template(
        'inspections/detail.html',
        insp=insp,
        doc_statuses=DOC_STATUSES,
        inspection_statuses=INSPECTION_STATUSES,
        history=history,
    )


@inspections_bp.route('/inspections/<inspection_id>/status', methods=['POST'])
@login_required
def update_status(inspection_id: str):
    insp = db.session.get(Inspection, inspection_id)
    if not insp:
        abort(404)
    if not can_access_post(current_user, insp.post_id):
        abort(403)

    new_status = (request.form.get('status') or '').upper()
    if new_status not in INSPECTION_STATUSES:
        flash('Invalid inspection status.', 'danger')
        return redirect(url_for('inspections.detail', inspection_id=insp.id))

    old_status = insp.status
    insp.status = new_status
    remarks = (request.form.get('remarks') or '').strip()
    if remarks:
        insp.remarks = remarks
    db.session.commit()
    write_audit_log(
        'INSPECTION_STATUS_UPDATE',
        'INSPECTION',
        insp.id,
        {'from': old_status, 'to': new_status},
    )
    flash(f'Inspection status updated to {new_status}.', 'success')
    return redirect(url_for('inspections.detail', inspection_id=insp.id))


@inspections_bp.route('/inspections/<inspection_id>/persons', methods=['GET', 'POST'])
@login_required
def persons(inspection_id: str):
    insp = db.session.get(Inspection, inspection_id)
    if not insp:
        abort(404)
    if not can_access_post(current_user, insp.post_id):
        abort(403)

    if request.method == 'POST':
        full_name = (request.form.get('full_name') or '').strip()
        role = (request.form.get('person_role') or 'PASSENGER').upper()
        if role not in ('DRIVER', 'PASSENGER') or not full_name:
            flash('Name and role (DRIVER or PASSENGER) are required.', 'danger')
            return redirect(url_for('inspections.persons', inspection_id=insp.id))

        phone = (request.form.get('phone') or '').strip()
        id_num = (request.form.get('id_number') or '').strip()
        id_type = (request.form.get('id_type') or 'NONE').upper()
        legal_note = (request.form.get('legal_basis_note') or 'Legally permitted check post verification').strip()

        person = InspectionPerson(
            inspection_id=insp.id,
            person_role=role,
            full_name=full_name,
            phone_enc=encrypt_text(phone) if phone else None,
            id_type=id_type,
            id_number_enc=encrypt_text(id_num) if id_num else None,
            id_masked=mask_identifier(id_num) if id_num else None,
            legal_basis_note=legal_note,
        )
        db.session.add(person)
        db.session.commit()
        write_audit_log(
            'PERSON_RECORD_ADD',
            'INSPECTION',
            insp.id,
            {'person_role': role, 'id_masked': person.id_masked},
        )
        flash(f'Added {role.title()} record (sensitive ID encrypted).', 'success')
        return redirect(url_for('inspections.persons', inspection_id=insp.id))

    return render_template('inspections/persons.html', insp=insp)


@inspections_bp.route('/documents')
@login_required
def documents_queue():
    status_filter = (request.args.get('status') or '').strip().upper()
    query = (
        InspectionDocument.query.join(Inspection)
        .order_by(Inspection.inspected_at.desc(), InspectionDocument.doc_type)
    )
    if current_user.role == 'OFFICER':
        if not current_user.assigned_post_id:
            query = query.filter(Inspection.id == '__none__')
        else:
            query = query.filter(Inspection.post_id == current_user.assigned_post_id)

    if status_filter in DOC_STATUSES:
        query = query.filter(InspectionDocument.status == status_filter)

    docs = query.limit(120).all()
    summary = {
        'PENDING': sum(1 for d in docs if d.status == 'PENDING'),
        'VERIFIED': sum(1 for d in docs if d.status == 'VERIFIED'),
        'MISSING': sum(1 for d in docs if d.status == 'MISSING'),
        'EXPIRED': sum(1 for d in docs if d.status == 'EXPIRED'),
        'INCONSISTENT': sum(1 for d in docs if d.status == 'INCONSISTENT'),
    }
    return render_template(
        'inspections/documents.html',
        docs=docs,
        summary=summary,
        doc_statuses=DOC_STATUSES,
        status_filter=status_filter,
    )


@inspections_bp.route('/documents/<doc_id>/verify', methods=['POST'])
@login_required
def verify_document(doc_id: str):
    doc = db.session.get(InspectionDocument, doc_id)
    if not doc:
        abort(404)
    insp = doc.inspection
    if not can_access_post(current_user, insp.post_id):
        abort(403)

    status = (request.form.get('status') or doc.status).upper()
    if status not in DOC_STATUSES:
        flash('Invalid document status.', 'danger')
        return redirect(request.referrer or url_for('inspections.detail', inspection_id=insp.id))

    doc.status = status
    doc.is_checked = True
    doc.remarks = (request.form.get('remarks') or '').strip() or None
    doc_num = (request.form.get('doc_number') or '').strip()
    if doc_num:
        doc.doc_number_enc = encrypt_text(doc_num)

    expiry_str = (request.form.get('expiry_date') or '').strip()
    if expiry_str:
        try:
            doc.expiry_date = date.fromisoformat(expiry_str)
            # Flag automatically if expiry date is in the past and officer marked VERIFIED
            if doc.expiry_date < date.today() and status == 'VERIFIED':
                doc.status = 'EXPIRED'
                flash('Expiry date is in the past — flagged automatically as EXPIRED.', 'warning')
        except ValueError:
            pass

    # Optional document scan upload stored in encrypted evidence vault
    upload = request.files.get('scan_file')
    if upload and upload.filename:
        try:
            raw, safe_name, mime = validate_upload(upload)
            storage_key, iv_hex, tag_hex = save_encrypted_file(raw)
            evd_no = next_reference_no('EVD', EvidenceItem, 'evidence_no')
            evd = EvidenceItem(
                evidence_no=evd_no,
                inspection_id=insp.id,
                category='DOCUMENT',
                description=f'{doc.doc_type} scan for {insp.vehicle_reg_no}',
                remarks=doc.remarks,
                original_filename=safe_name,
                storage_key=storage_key,
                mime_type=mime,
                file_size_bytes=len(raw),
                sha256_hash=sha256_hex(raw),
                encryption_iv=iv_hex,
                encryption_tag=tag_hex,
                latitude=insp.latitude,
                longitude=insp.longitude,
                uploaded_by=current_user.id,
            )
            db.session.add(evd)
            db.session.flush()
            doc.evidence_id = evd.id
        except ValueError as err:
            flash(f'Scan upload rejected: {err}', 'danger')
            return redirect(request.referrer or url_for('inspections.detail', inspection_id=insp.id))

    doc.verified_by = current_user.id
    doc.verified_at = datetime.now(timezone.utc)
    if doc.status in ('MISSING', 'EXPIRED', 'INCONSISTENT') and insp.status == 'COMPLETED':
        insp.status = 'FLAGGED'

    db.session.commit()
    write_audit_log(
        'DOCUMENT_VERIFY',
        'DOCUMENT',
        doc.id,
        {'doc_type': doc.doc_type, 'status': doc.status, 'inspection': insp.reference_no},
    )
    flash(f'{doc.doc_type} updated to {doc.status}.', 'success')
    return redirect(request.referrer or url_for('inspections.detail', inspection_id=insp.id))
