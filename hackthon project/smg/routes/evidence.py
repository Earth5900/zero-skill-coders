import io
from datetime import datetime, timezone
from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required
from smg import db
from smg.helpers import (
    format_ist,
    next_reference_no,
    read_encrypted_file,
    save_encrypted_file,
    scoped_evidence_query,
    scoped_inspections_query,
    validate_upload,
)
from smg.models import AuditLog, CashGoodsRecord, EvidenceItem, Inspection
from smg.security import can_access_post, roles_required, sha256_hex, write_audit_log

evidence_bp = Blueprint('evidence', __name__)

ITEM_CATEGORIES = [
    'CASH',
    'LIQUOR',
    'GIFT_FREEBIE',
    'CAMPAIGN_MATERIAL',
    'PRECIOUS_METAL',
    'WEAPON_RESTRICTED',
    'OTHER',
]
SEIZURE_STATUSES = ['DECLARED_CLEARED', 'UNDER_REVIEW', 'DETAINED', 'SEIZED']
EVIDENCE_CATEGORIES = ['VEHICLE', 'DOCUMENT', 'CASH_GOODS', 'FINDING']


@evidence_bp.route('/cash-goods', methods=['GET', 'POST'])
@login_required
def cash_goods():
    if request.method == 'POST':
        inspection_id = (request.form.get('inspection_id') or '').strip()
        insp = db.session.get(Inspection, inspection_id)
        if not insp or not can_access_post(current_user, insp.post_id):
            flash('Invalid inspection or outside your assigned post.', 'danger')
            return redirect(url_for('evidence.cash_goods'))

        category = (request.form.get('category') or 'CASH').upper()
        if category not in ITEM_CATEGORIES:
            category = 'OTHER'
        description = (request.form.get('description') or '').strip()
        if not description:
            flash('Item description is required.', 'danger')
            return redirect(url_for('evidence.cash_goods', inspection_id=insp.id))

        try:
            cash_amount = max(float(request.form.get('cash_amount') or 0), 0.0)
            qty_raw = (request.form.get('quantity') or '').strip()
            quantity = float(qty_raw) if qty_raw else None
        except ValueError:
            flash('Cash amount and quantity must be numeric.', 'danger')
            return redirect(url_for('evidence.cash_goods', inspection_id=insp.id))

        action_status = (request.form.get('action_status') or 'DECLARED_CLEARED').upper()
        if action_status not in SEIZURE_STATUSES:
            action_status = 'DECLARED_CLEARED'

        is_prohibited = request.form.get('is_prohibited') == 'on'
        record = CashGoodsRecord(
            inspection_id=insp.id,
            category=category,
            description=description,
            cash_amount=cash_amount,
            quantity=quantity,
            unit=(request.form.get('unit') or '').strip() or None,
            declared_purpose=(request.form.get('declared_purpose') or '').strip() or None,
            supporting_doc_ref=(request.form.get('supporting_doc_ref') or '').strip() or None,
            is_prohibited=is_prohibited,
            action_status=action_status,
            legal_section_note=(request.form.get('legal_section_note') or '').strip() or None,
            inspecting_officer_id=current_user.id,
        )
        db.session.add(record)
        if action_status in ('DETAINED', 'SEIZED'):
            insp.status = 'DETAINED'
        elif is_prohibited or action_status == 'UNDER_REVIEW':
            if insp.status == 'COMPLETED':
                insp.status = 'FLAGGED'
        db.session.commit()

        write_audit_log(
            'CASH_GOODS_CREATE',
            'CASH_GOODS',
            record.id,
            {'category': category, 'cash_amount': cash_amount, 'status': action_status},
        )
        flash(f'Recorded {category} entry for {insp.vehicle_reg_no}.', 'success')
        return redirect(url_for('evidence.cash_goods', inspection_id=insp.id))

    selected_insp_id = (request.args.get('inspection_id') or '').strip()
    inspections = scoped_inspections_query(current_user).limit(60).all()

    q = CashGoodsRecord.query.join(Inspection).order_by(CashGoodsRecord.created_at.desc())
    if current_user.role == 'OFFICER':
        if not current_user.assigned_post_id:
            q = q.filter(Inspection.id == '__none__')
        else:
            q = q.filter(Inspection.post_id == current_user.assigned_post_id)
    if selected_insp_id:
        q = q.filter(CashGoodsRecord.inspection_id == selected_insp_id)
    records = q.limit(100).all()

    total_cash = sum(r.cash_amount for r in records)
    seized_count = sum(1 for r in records if r.action_status in ('DETAINED', 'SEIZED'))

    return render_template(
        'evidence/cash_goods.html',
        records=records,
        inspections=inspections,
        selected_insp_id=selected_insp_id,
        categories=ITEM_CATEGORIES,
        seizure_statuses=SEIZURE_STATUSES,
        total_cash=total_cash,
        seized_count=seized_count,
    )


@evidence_bp.route('/cash-goods/<record_id>/approve', methods=['POST'])
@login_required
@roles_required('SUPERVISOR', 'ADMIN')
def approve_cash_goods(record_id: str):
    rec = db.session.get(CashGoodsRecord, record_id)
    if not rec:
        abort(404)
    rec.supervising_officer_id = current_user.id
    rec.approved_at = datetime.now(timezone.utc)
    new_status = (request.form.get('action_status') or rec.action_status).upper()
    if new_status in SEIZURE_STATUSES:
        rec.action_status = new_status
    db.session.commit()
    write_audit_log(
        'CASH_GOODS_APPROVE',
        'CASH_GOODS',
        rec.id,
        {'status': rec.action_status, 'inspection': rec.inspection.reference_no},
    )
    flash(f'Supervisor approval recorded for {rec.category} entry.', 'success')
    return redirect(request.referrer or url_for('evidence.cash_goods'))


@evidence_bp.route('/evidence/capture', methods=['GET', 'POST'])
@login_required
def capture():
    if request.method == 'POST':
        inspection_id = (request.form.get('inspection_id') or '').strip()
        insp = db.session.get(Inspection, inspection_id)
        if not insp or not can_access_post(current_user, insp.post_id):
            flash('Invalid inspection or outside your assigned check post.', 'danger')
            return redirect(url_for('evidence.capture'))

        category = (request.form.get('category') or 'VEHICLE').upper()
        if category not in EVIDENCE_CATEGORIES:
            category = 'FINDING'

        upload = request.files.get('evidence_file')
        try:
            raw, safe_name, mime = validate_upload(upload)
        except ValueError as err:
            flash(f'Evidence upload rejected: {err}', 'danger')
            return redirect(url_for('evidence.capture', inspection_id=insp.id))

        lat_str = (request.form.get('latitude') or '').strip()
        lng_str = (request.form.get('longitude') or '').strip()
        acc_str = (request.form.get('gps_accuracy_m') or '').strip()
        try:
            lat = float(lat_str) if lat_str else insp.latitude
            lng = float(lng_str) if lng_str else insp.longitude
            acc = float(acc_str) if acc_str else None
        except ValueError:
            lat, lng, acc = insp.latitude, insp.longitude, None

        digest = sha256_hex(raw)
        storage_key, iv_hex, tag_hex = save_encrypted_file(raw)
        evd_no = next_reference_no('EVD', EvidenceItem, 'evidence_no')

        evd = EvidenceItem(
            evidence_no=evd_no,
            inspection_id=insp.id,
            category=category,
            description=(request.form.get('description') or '').strip() or None,
            remarks=(request.form.get('remarks') or '').strip() or None,
            original_filename=safe_name,
            storage_key=storage_key,
            mime_type=mime,
            file_size_bytes=len(raw),
            sha256_hash=digest,
            encryption_iv=iv_hex,
            encryption_tag=tag_hex,
            latitude=lat,
            longitude=lng,
            gps_accuracy_m=acc,
            uploaded_by=current_user.id,
        )
        db.session.add(evd)
        db.session.commit()
        write_audit_log(
            'EVIDENCE_UPLOAD',
            'EVIDENCE',
            evd.id,
            {'evidence_no': evd_no, 'sha256': digest[:16], 'category': category},
        )
        flash(f'Evidence {evd_no} encrypted, hashed (SHA-256), and stored safely.', 'success')
        return redirect(url_for('evidence.repository'))

    selected_insp_id = (request.args.get('inspection_id') or '').strip()
    inspections = scoped_inspections_query(current_user).limit(60).all()
    return render_template(
        'evidence/capture.html',
        inspections=inspections,
        selected_insp_id=selected_insp_id,
        categories=EVIDENCE_CATEGORIES,
    )


@evidence_bp.route('/evidence')
@login_required
def repository():
    q = (request.args.get('q') or '').strip()
    cat = (request.args.get('category') or '').strip().upper()
    query = scoped_evidence_query(current_user)
    if q:
        query = query.filter(
            db.or_(
                EvidenceItem.evidence_no.ilike(f'%{q}%'),
                EvidenceItem.description.ilike(f'%{q}%'),
                Inspection.vehicle_reg_no.ilike(f'%{q}%'),
            )
        )
    if cat in EVIDENCE_CATEGORIES:
        query = query.filter(EvidenceItem.category == cat)

    items = query.limit(100).all()
    recent_access = (
        AuditLog.query.filter(AuditLog.entity_type == 'EVIDENCE')
        .order_by(AuditLog.created_at.desc())
        .limit(15)
        .all()
    )
    return render_template(
        'evidence/repository.html',
        items=items,
        categories=EVIDENCE_CATEGORIES,
        q=q,
        cat=cat,
        recent_access=recent_access,
    )


@evidence_bp.route('/evidence/<evidence_id>/file')
@login_required
def view_file(evidence_id: str):
    evd = db.session.get(EvidenceItem, evidence_id)
    if not evd:
        abort(404)
    if not can_access_post(current_user, evd.inspection.post_id):
        abort(403)

    try:
        plain = read_encrypted_file(evd.storage_key, evd.encryption_iv, evd.encryption_tag)
    except FileNotFoundError:
        abort(404)
    except Exception:
        write_audit_log('EVIDENCE_TAMPER_ALERT', 'EVIDENCE', evd.id, {'reason': 'DECRYPT_FAILED'})
        abort(500)

    actual_hash = sha256_hex(plain)
    if actual_hash != evd.sha256_hash:
        write_audit_log(
            'EVIDENCE_TAMPER_ALERT',
            'EVIDENCE',
            evd.id,
            {'expected': evd.sha256_hash[:16], 'actual': actual_hash[:16]},
        )
        return jsonify({'error': 'Integrity check failed! SHA-256 hash mismatch.'}), 500

    write_audit_log('EVIDENCE_VIEW', 'EVIDENCE', evd.id, {'evidence_no': evd.evidence_no})
    resp = send_file(
        io.BytesIO(plain),
        mimetype=evd.mime_type,
        as_attachment=False,
        download_name=evd.original_filename,
    )
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['X-Evidence-SHA256'] = actual_hash
    return resp


@evidence_bp.route('/evidence/<evidence_id>/verify')
@login_required
def verify_hash(evidence_id: str):
    evd = db.session.get(EvidenceItem, evidence_id)
    if not evd:
        return jsonify({'ok': False, 'message': 'Evidence not found.'}), 404
    if not can_access_post(current_user, evd.inspection.post_id):
        return jsonify({'ok': False, 'message': 'Access denied.'}), 403

    try:
        plain = read_encrypted_file(evd.storage_key, evd.encryption_iv, evd.encryption_tag)
        actual = sha256_hex(plain)
        matched = actual == evd.sha256_hash
        write_audit_log(
            'EVIDENCE_HASH_VERIFY' if matched else 'EVIDENCE_TAMPER_ALERT',
            'EVIDENCE',
            evd.id,
            {'matched': matched},
        )
        return jsonify({
            'ok': matched,
            'evidence_no': evd.evidence_no,
            'stored_hash': evd.sha256_hash,
            'actual_hash': actual,
            'message': 'SHA-256 hash verified intact.' if matched else 'WARNING: Hash mismatch detected!',
        })
    except FileNotFoundError:
        return jsonify({'ok': False, 'message': 'Encrypted file missing from vault.'}), 404
    except Exception:
        return jsonify({'ok': False, 'message': 'Decryption integrity check failed!'}), 500


@evidence_bp.route('/evidence/<evidence_id>/remark', methods=['POST'])
@login_required
def append_remark(evidence_id: str):
    """Evidence is append-only (no delete/file overwrite); only remarks may be appended."""
    evd = db.session.get(EvidenceItem, evidence_id)
    if not evd:
        abort(404)
    if not can_access_post(current_user, evd.inspection.post_id):
        abort(403)

    note = (request.form.get('remark') or '').strip()
    if not note:
        flash('Remark text cannot be empty.', 'warning')
        return redirect(url_for('evidence.repository'))

    stamp = format_ist(datetime.now(timezone.utc), '%Y-%m-%d %H:%M IST')
    addition = f'[{stamp} — {current_user.full_name}]: {note}'
    evd.remarks = f'{evd.remarks}\n{addition}' if evd.remarks else addition
    db.session.commit()
    write_audit_log('EVIDENCE_REMARK_APPEND', 'EVIDENCE', evd.id, {'evidence_no': evd.evidence_no})
    flash(f'Appended remark to {evd.evidence_no} (original file unchanged).', 'success')
    return redirect(url_for('evidence.repository'))
