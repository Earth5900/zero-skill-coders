from collections import Counter
from flask import Blueprint, render_template
from flask_login import current_user, login_required
from smg.helpers import scoped_incidents_query, scoped_inspections_query, scoped_posts_query
from smg.models import CashGoodsRecord, CheckPost, ElectionCycle, Inspection, InspectionDocument

main_bp = Blueprint('main', __name__)


@main_bp.route('/')
@login_required
def dashboard():
    posts = scoped_posts_query(current_user).all()
    inspections = scoped_inspections_query(current_user).all()
    incidents = scoped_incidents_query(current_user).all()
    insp_ids = {i.id for i in inspections}

    doc_issues_count = (
        InspectionDocument.query.filter(
            InspectionDocument.inspection_id.in_(insp_ids),
            InspectionDocument.status.in_(['MISSING', 'EXPIRED', 'INCONSISTENT']),
        ).count()
        if insp_ids
        else 0
    )
    cash_goods = (
        CashGoodsRecord.query.filter(CashGoodsRecord.inspection_id.in_(insp_ids)).all()
        if insp_ids
        else []
    )

    by_post = Counter(i.post.code for i in inspections)
    by_vehicle = Counter(i.vehicle_type for i in inspections)
    by_station = Counter(i.post.station.name if i.post.station else 'Unassigned' for i in inspections)
    by_violation = Counter(inc.category for inc in incidents)

    other_post = (
        CheckPost.query.filter(CheckPost.id != current_user.assigned_post_id).first()
        if current_user.assigned_post_id
        else CheckPost.query.first()
    )

    cycles = ElectionCycle.query.order_by(ElectionCycle.start_date.desc()).all()

    return render_template(
        'main/dashboard.html',
        other_post_id=other_post.id if other_post else '00000000-0000-0000-0000-000000000000',
        active_posts_count=sum(1 for p in posts if p.status == 'ACTIVE'),
        total_vehicles=len(inspections),
        open_violations_count=sum(1 for inc in incidents if inc.status != 'CLOSED'),
        doc_issues_count=doc_issues_count,
        total_cash=sum(c.cash_amount for c in cash_goods),
        seized_count=sum(1 for c in cash_goods if c.action_status in ('DETAINED', 'SEIZED')),
        recent_inspections=inspections[:5],
        recent_incidents=incidents[:5],
        cycles=cycles,
        chart_data={
            'post_labels': list(by_post.keys()),
            'post_values': list(by_post.values()),
            'vehicle_labels': list(by_vehicle.keys()),
            'vehicle_values': list(by_vehicle.values()),
            'station_labels': list(by_station.keys()),
            'station_values': list(by_station.values()),
            'violation_labels': list(by_violation.keys()),
            'violation_values': list(by_violation.values()),
        },
    )
