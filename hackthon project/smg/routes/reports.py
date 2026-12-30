import csv
import io
from collections import Counter
from datetime import date, datetime, time, timezone
from flask import Blueprint, Response, abort, render_template, request
from flask_login import login_required
from smg.helpers import IST, format_ist
from smg.models import (
    CashGoodsRecord,
    CheckPost,
    ElectionCycle,
    Incident,
    Inspection,
    InspectionDocument,
)
from smg.security import roles_required, write_audit_log

reports_bp = Blueprint('reports', __name__)


def _parse_date(val: str | None, fallback: date | None = None) -> date | None:
    if not val:
        return fallback
    try:
        return date.fromisoformat(val.strip())
    except ValueError:
        return fallback


def _filtered_inspections(start_date: date | None, end_date: date | None, cycle_id: str):
    q = Inspection.query
    if cycle_id:
        q = q.filter(Inspection.election_cycle_id == cycle_id)
    if start_date:
        start_ist = datetime.combine(start_date, time.min, tzinfo=IST).astimezone(timezone.utc)
        q = q.filter(Inspection.inspected_at >= start_ist)
    if end_date:
        end_ist = datetime.combine(end_date, time.max, tzinfo=IST).astimezone(timezone.utc)
        q = q.filter(Inspection.inspected_at <= end_ist)
    return q.order_by(Inspection.inspected_at.desc()).all()


@reports_bp.route('/reports')
@login_required
@roles_required('SUPERVISOR', 'ADMIN')
def index():
    cycles = ElectionCycle.query.order_by(ElectionCycle.start_date.desc()).all()
    cycle_id = (request.args.get('cycle_id') or '').strip()
    start_str = (request.args.get('start_date') or '').strip()
    end_str = (request.args.get('end_date') or '').strip()
    start_date = _parse_date(start_str)
    end_date = _parse_date(end_str)

    inspections = _filtered_inspections(start_date, end_date, cycle_id)
    insp_ids = {i.id for i in inspections}

    incidents = (
        Incident.query.filter(Incident.inspection_id.in_(insp_ids)).all()
        if insp_ids
        else []
    )
    docs = (
        InspectionDocument.query.filter(InspectionDocument.inspection_id.in_(insp_ids)).all()
        if insp_ids
        else []
    )
    cash_goods = (
        CashGoodsRecord.query.filter(CashGoodsRecord.inspection_id.in_(insp_ids)).all()
        if insp_ids
        else []
    )

    by_post = Counter(i.post.code for i in inspections)
    by_station = Counter(i.post.station.name if i.post.station else 'Unassigned' for i in inspections)
    by_vehicle_type = Counter(i.vehicle_type for i in inspections)
    by_violation_cat = Counter(inc.category for inc in incidents)
    doc_issues = Counter(d.status for d in docs if d.status in ('MISSING', 'EXPIRED', 'INCONSISTENT'))

    total_cash = sum(c.cash_amount for c in cash_goods)
    seized_count = sum(1 for c in cash_goods if c.action_status in ('DETAINED', 'SEIZED'))

    return render_template(
        'reports/index.html',
        cycles=cycles,
        cycle_id=cycle_id,
        start_str=start_str,
        end_str=end_str,
        inspections=inspections,
        incidents=incidents,
        by_post=by_post.most_common(),
        by_station=by_station.most_common(),
        by_vehicle_type=by_vehicle_type.most_common(),
        by_violation_cat=by_violation_cat.most_common(),
        doc_issues=doc_issues.most_common(),
        total_cash=total_cash,
        seized_count=seized_count,
    )


@reports_bp.route('/reports/export/<kind>')
@login_required
@roles_required('SUPERVISOR', 'ADMIN')
def export_csv(kind: str):
    output = io.StringIO()
    writer = csv.writer(output)

    if kind == 'posts':
        writer.writerow(['Post Code', 'Post Name', 'Station', 'Jurisdiction', 'Status', 'Total Inspections', 'Open Incidents'])
        for p in CheckPost.query.order_by(CheckPost.code).all():
            total = Inspection.query.filter_by(post_id=p.id).count()
            open_inc = Incident.query.filter(Incident.post_id == p.id, Incident.status != 'CLOSED').count()
            writer.writerow([p.code, p.name, p.station.name if p.station else '', p.jurisdiction, p.status, total, open_inc])
    elif kind == 'vehicles':
        writer.writerow(['Reference No', 'Vehicle Reg No', 'Type', 'Make/Model', 'Check Post', 'Destination', 'Status', 'Inspected At (IST)'])
        for i in Inspection.query.order_by(Inspection.inspected_at.desc()).all():
            writer.writerow([i.reference_no, i.vehicle_reg_no, i.vehicle_type, i.vehicle_make_model or '', i.post.code, i.destination or '', i.status, format_ist(i.inspected_at, '%Y-%m-%d %H:%M:%S IST')])
    elif kind == 'violations':
        writer.writerow(['Incident No', 'Inspection Ref', 'Check Post', 'Vehicle', 'Category', 'Severity', 'Status', 'Title', 'Reported At (IST)'])
        for inc in Incident.query.order_by(Incident.reported_at.desc()).all():
            writer.writerow([inc.incident_no, inc.inspection.reference_no, inc.post.code, inc.vehicle_reg_no, inc.category, inc.severity, inc.status, inc.title, format_ist(inc.reported_at, '%Y-%m-%d %H:%M:%S IST')])
    else:
        abort(404)

    write_audit_log('REPORT_EXPORT_CSV', 'REPORT', kind, {'kind': kind})
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename=smg_{kind}_report.csv'},
    )
