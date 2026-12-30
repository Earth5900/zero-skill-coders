from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from smg.models import User
from smg.rate_limit import is_blocked, record_failure, reset
from smg.security import can_access_post, roles_required, verify_password, write_audit_log

auth_bp = Blueprint('auth', __name__)


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.dashboard'))

    if request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        password = request.form.get('password') or ''
        ip = request.remote_addr or 'unknown'
        key = f'{ip}:{email}'
        if is_blocked(key):
            flash('Too many failed attempts. Try again later.', 'danger')
            return render_template('auth/login.html', email=email), 429

        user = User.query.filter_by(email=email).first()
        if not user or not user.is_active_account:
            record_failure(key)
            write_audit_log(
                action='LOGIN_FAILED',
                entity_type='USER',
                metadata={'email': email, 'reason': 'NOT_FOUND_OR_INACTIVE'},
                actor_id=None,
                actor_role=None,
            )
            flash('Invalid email or password.', 'danger')
            return render_template('auth/login.html', email=email), 401

        if not verify_password(password, user.password_hash):
            record_failure(key)
            write_audit_log(
                action='LOGIN_FAILED',
                entity_type='USER',
                entity_id=user.id,
                metadata={'reason': 'WRONG_PASSWORD'},
                actor_id=user.id,
                actor_role=user.role,
            )
            flash('Invalid email or password.', 'danger')
            return render_template('auth/login.html', email=email), 401

        reset(key)
        login_user(user, remember=False)
        write_audit_log(
            action='LOGIN_SUCCESS',
            entity_type='USER',
            entity_id=user.id,
            metadata={'assigned_post_id': user.assigned_post_id},
            actor_id=user.id,
            actor_role=user.role,
        )
        next_page = request.args.get('next')
        if next_page and next_page.startswith('/'):
            return redirect(next_page)
        return redirect(url_for('main.dashboard'))

    return render_template('auth/login.html')


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    write_audit_log(action='LOGOUT', entity_type='USER', entity_id=current_user.id)
    logout_user()
    flash('You have been logged out safely.', 'info')
    return redirect(url_for('auth.login'))


# Phase 1 RBAC / Post-scope verification endpoints (JSON for live UI check)
@auth_bp.route('/scope-check/post/<post_id>')
@login_required
def scope_check_post(post_id: str):
    if not can_access_post(current_user, post_id):
        return jsonify({
            'allowed': False,
            'message': 'Check Post Officers can only access their own assigned check post.',
        }), 403
    return jsonify({
        'allowed': True,
        'role': current_user.role,
        'message': f'Access granted to check post scope ({post_id[:8]}...).',
    })


@auth_bp.route('/scope-check/supervisor')
@login_required
@roles_required('SUPERVISOR', 'ADMIN')
def scope_check_supervisor():
    return jsonify({
        'allowed': True,
        'role': current_user.role,
        'message': 'Supervisor district-wide access granted.',
    })


@auth_bp.route('/scope-check/admin')
@login_required
@roles_required('ADMIN')
def scope_check_admin():
    return jsonify({
        'allowed': True,
        'role': current_user.role,
        'message': 'Admin configuration access granted.',
    })
