from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError
from smg import db
from smg.models import AuditLog, PoliceStation, User
from smg.security import hash_password, roles_required, write_audit_log

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

VALID_ROLES = {'OFFICER', 'SUPERVISOR', 'ADMIN'}


@admin_bp.route('/users', methods=['GET', 'POST'])
@login_required
@roles_required('ADMIN')
def users():
    if request.method == 'POST':
        badge_number = (request.form.get('badge_number') or '').strip()
        full_name = (request.form.get('full_name') or '').strip()
        email = (request.form.get('email') or '').strip().lower()
        phone = (request.form.get('phone') or '').strip() or None
        password = request.form.get('password') or ''
        role = (request.form.get('role') or 'OFFICER').upper()
        station_id = (request.form.get('station_id') or '').strip() or None

        if not badge_number or not full_name or not email or len(password) < 8:
            flash('Badge number, name, email, and password (min 8 chars) are required.', 'danger')
        elif role not in VALID_ROLES:
            flash('Invalid role selected.', 'danger')
        else:
            new_user = User(
                badge_number=badge_number,
                full_name=full_name,
                email=email,
                phone=phone,
                password_hash=hash_password(password),
                role=role,
                station_id=station_id,
            )
            try:
                db.session.add(new_user)
                db.session.commit()
                write_audit_log(
                    action='USER_CREATE',
                    entity_type='USER',
                    entity_id=new_user.id,
                    metadata={'email': email, 'role': role},
                )
                flash(f'Created {role} account for {full_name}.', 'success')
                return redirect(url_for('admin.users'))
            except IntegrityError:
                db.session.rollback()
                flash('Email or badge number already exists.', 'danger')

    all_users = User.query.order_by(User.role, User.full_name).all()
    stations = PoliceStation.query.order_by(PoliceStation.name).all()
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(20).all()
    return render_template('admin/users.html', users=all_users, stations=stations, logs=logs)


@admin_bp.route('/users/<user_id>/toggle', methods=['POST'])
@login_required
@roles_required('ADMIN')
def toggle_user(user_id: str):
    target = db.session.get(User, user_id)
    if not target:
        flash('User not found.', 'danger')
        return redirect(url_for('admin.users'))
    if target.id == current_user.id:
        flash('You cannot deactivate your own admin account.', 'warning')
        return redirect(url_for('admin.users'))

    target.is_active_account = not target.is_active_account
    db.session.commit()
    write_audit_log(
        'USER_TOGGLE_ACTIVE',
        'USER',
        target.id,
        {'email': target.email, 'is_active': target.is_active_account},
    )
    flash(f'Updated {target.full_name} active status to {target.is_active_account}.', 'info')
    return redirect(url_for('admin.users'))


@admin_bp.route('/audit-logs')
@login_required
@roles_required('ADMIN')
def audit_logs():
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(100).all()
    return render_template('admin/audit_logs.html', logs=logs)
