import json
from datetime import date, datetime, timedelta, timezone
from smg import db
from smg.helpers import save_encrypted_file
from smg.models import (
    AuditLog,
    CashGoodsRecord,
    CheckPost,
    ElectionCycle,
    EvidenceItem,
    GisLayer,
    Incident,
    IncidentTimeline,
    Inspection,
    InspectionDocument,
    InspectionPerson,
    Notification,
    PoliceStation,
    PostDeployment,
    Route,
    RouteStop,
    User,
)
from smg.security import encrypt_text, hash_password, mask_identifier, sha256_hex

# Minimal valid 1x1 JPEG bytes for simulated seeded evidence photos
_SAMPLE_JPEG_1 = bytes.fromhex(
    'ffd8ffe000104a46494600010101004800480000ffdb004300030202030202030303030403030405'
    '0805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e0b0b1016101113141515150c0f'
    '171816141812141514ffc0000b080001000101011100ffc400140001000000000000000000000000'
    '00000009ffc40014100100000000000000000000000000000000ffda0008010100003f00d2cf20ffd9'
)


def init_and_seed() -> None:
    """Create all SQLite tables and insert simulated Shivamogga demo data (idempotent)."""
    db.create_all()

    now = datetime.now(timezone.utc)

    # 1. Election Cycles (Active + Historical)
    cycle_specs = [
        ('2026 Assembly Demo Election', 'SMG-2026-DEMO', date(2026, 12, 1), date(2027, 1, 15), True),
        ('2023 Assembly Election (Historical)', 'SMG-2023-HIST', date(2023, 3, 29), date(2023, 5, 13), False),
    ]
    cycles: dict[str, ElectionCycle] = {}
    for name, code, s_date, e_date, active in cycle_specs:
        c = ElectionCycle.query.filter_by(code=code).first()
        if not c:
            c = ElectionCycle(name=name, code=code, start_date=s_date, end_date=e_date, is_active=active)
            db.session.add(c)
            db.session.flush()
        cycles[code] = c
    db.session.commit()

    # 2. Police Stations
    station_data = [
        ('PS-SMG-RUR', 'Shivamogga Rural PS', 'Shivamogga Taluk', '08182-222101', 13.9299, 75.5681),
        ('PS-BDR-OLD', 'Bhadravathi Old Town PS', 'Bhadravathi Taluk', '08282-266102', 13.8485, 75.7020),
        ('PS-SGR-TWN', 'Sagara Town PS', 'Sagara Taluk', '08183-226103', 14.1670, 75.0289),
        ('PS-TTH-TWN', 'Thirthahalli PS', 'Thirthahalli Taluk', '08181-228104', 13.6889, 75.2435),
        ('PS-SRB-TWN', 'Soraba PS', 'Soraba Taluk', '08184-272105', 14.3765, 75.0914),
        ('PS-SKP-TWN', 'Shikaripura PS', 'Shikaripura Taluk', '08187-222106', 14.2683, 75.3563),
    ]
    stations: dict[str, PoliceStation] = {}
    for code, name, jur, phone, lat, lng in station_data:
        st = PoliceStation.query.filter_by(code=code).first()
        if not st:
            st = PoliceStation(
                code=code, name=name, jurisdiction=jur, contact_number=phone, latitude=lat, longitude=lng
            )
            db.session.add(st)
            db.session.flush()
        stations[code] = st
    db.session.commit()

    # 3. Check Posts (6 simulated posts across Shivamogga)
    post_data = [
        ('CP-SMG-01', 'Sagara Road Border Check Post', 'PS-SMG-RUR', 'Shivamogga Rural', 'NH-206 / Sagara Road', 'ACTIVE', 13.9820, 75.4950),
        ('CP-SMG-02', 'Bhadravathi Entry Check Post', 'PS-BDR-OLD', 'Bhadravathi', 'NH-69 / BH Road', 'ACTIVE', 13.8690, 75.6610),
        ('CP-SMG-03', 'Thirthahalli Ghat Check Post', 'PS-TTH-TWN', 'Thirthahalli', 'NH-169 / Agumbe Road', 'ACTIVE', 13.6710, 75.2310),
        ('CP-SMG-04', 'Sagara Town Bypass Post', 'PS-SGR-TWN', 'Sagara', 'NH-206 / Jog Falls Road', 'ACTIVE', 14.1790, 75.0120),
        ('CP-SMG-05', 'Soraba Border Check Post', 'PS-SRB-TWN', 'Soraba', 'SH-1 / Hangal Road', 'STANDBY', 14.3890, 75.0830),
        ('CP-SMG-06', 'Shikaripura Main Check Post', 'PS-SKP-TWN', 'Shikaripura', 'SH-57 / Anavatti Road', 'ACTIVE', 14.2740, 75.3490),
    ]
    posts: dict[str, CheckPost] = {}
    for code, name, ps_code, jur, road, status, lat, lng in post_data:
        cp = CheckPost.query.filter_by(code=code).first()
        if not cp:
            cp = CheckPost(
                code=code,
                name=name,
                station_id=stations[ps_code].id,
                jurisdiction=jur,
                road_name=road,
                status=status,
                latitude=lat,
                longitude=lng,
            )
            db.session.add(cp)
            db.session.flush()
        posts[code] = cp
    db.session.commit()

    # 4. GIS Layers (approximate Shivamogga District boundary + connecting highways)
    if GisLayer.query.count() == 0:
        boundary = {
            'type': 'Feature',
            'properties': {'name': 'Shivamogga District (Approx. Demo Boundary)'},
            'geometry': {
                'type': 'Polygon',
                'coordinates': [[
                    [74.63, 14.18], [74.90, 14.48], [75.32, 14.62], [75.68, 14.38],
                    [75.86, 13.95], [75.78, 13.68], [75.40, 13.52], [75.02, 13.56],
                    [74.74, 13.84], [74.63, 14.18],
                ]],
            },
        }
        nh206 = {
            'type': 'Feature',
            'properties': {'name': 'NH-206 / NH-69 (Sagara - Shivamogga - Bhadravathi)'},
            'geometry': {
                'type': 'LineString',
                'coordinates': [[74.82, 14.23], [75.012, 14.179], [75.28, 14.08], [75.495, 13.982], [75.568, 13.930], [75.661, 13.869], [75.72, 13.83]],
            },
        }
        nh169 = {
            'type': 'Feature',
            'properties': {'name': 'NH-169 (Shivamogga - Thirthahalli - Agumbe)'},
            'geometry': {
                'type': 'LineString',
                'coordinates': [[75.568, 13.930], [75.40, 13.80], [75.243, 13.689], [75.231, 13.671], [75.09, 13.50]],
            },
        }
        sh57 = {
            'type': 'Feature',
            'properties': {'name': 'SH-57 / SH-1 (Shivamogga - Shikaripura - Soraba)'},
            'geometry': {
                'type': 'LineString',
                'coordinates': [[75.568, 13.930], [75.46, 14.12], [75.349, 14.274], [75.18, 14.33], [75.083, 14.389]],
            },
        }
        db.session.add_all([
            GisLayer(layer_type='DISTRICT_BOUNDARY', name='Shivamogga District Boundary (Demo)', geojson_text=json.dumps(boundary)),
            GisLayer(layer_type='MAJOR_ROAD', name='NH-206 / NH-69 Corridor', geojson_text=json.dumps(nh206)),
            GisLayer(layer_type='MAJOR_ROAD', name='NH-169 Corridor', geojson_text=json.dumps(nh169)),
            GisLayer(layer_type='CONNECTING_ROUTE', name='SH-57 / SH-1 Corridor', geojson_text=json.dumps(sh57)),
        ])
        db.session.commit()

    # 4. Routes (idempotent)
    route_specs = [
        ('RTE-DEMO-01', 'Demo Short Route', 30, 10, [('CP-SMG-01', False), ('CP-SMG-02', False), ('CP-SMG-04', True)]),
        ('RTE-MAIN-02', 'Main Highway Route', 90, 15, [('CP-SMG-01', False), ('CP-SMG-03', False), ('CP-SMG-06', True)]),
        ('RTE-LONG-03', 'Long District Route', 120, 20, [('CP-SMG-02', False), ('CP-SMG-05', False), ('CP-SMG-04', False), ('CP-SMG-03', True)]),
    ]
    for code, name, exp, grace, stops in route_specs:
        if Route.query.filter_by(code=code).first():
            continue
        r = Route(code=code, name=name, expected_minutes=exp, grace_minutes=grace, is_active=True)
        db.session.add(r)
        db.session.flush()
        for idx, (cp_code, is_dest) in enumerate(stops, start=1):
            cp = posts[cp_code]
            db.session.add(RouteStop(route_id=r.id, check_post_id=cp.id, stop_order=idx, is_destination=is_dest))
    db.session.commit()

    # 5. Demo Users (simulated credentials only — password: Demo@1234)
    pw_hash = hash_password('Demo@1234')
    user_data = [
        ('SMG-ADM-001', 'Raghavendra Kulkarni', 'admin@smgpolice.demo', '9448000001', 'ADMIN', 'PS-SMG-RUR'),
        ('SMG-SUP-101', 'Anitha Shetty (DySP)', 'supervisor@smgpolice.demo', '9448000101', 'SUPERVISOR', 'PS-SMG-RUR'),
        ('SMG-OFC-201', 'Mahesh Gowda (PSI)', 'officer1@smgpolice.demo', '9448000201', 'OFFICER', 'PS-SMG-RUR'),
        ('SMG-OFC-202', 'Kavitha Nair (HC)', 'officer2@smgpolice.demo', '9448000202', 'OFFICER', 'PS-BDR-OLD'),
    ]
    users: dict[str, User] = {}
    for badge, name, email, phone, role, ps_code in user_data:
        u = User.query.filter_by(email=email).first()
        if not u:
            u = User(
                badge_number=badge,
                full_name=name,
                email=email,
                phone=phone,
                password_hash=pw_hash,
                role=role,
                station_id=stations[ps_code].id,
            )
            db.session.add(u)
            db.session.flush()
        users[email] = u
    db.session.commit()

    # 6. Officer deployments
    admin_user = users['admin@smgpolice.demo']
    sup_user = users['supervisor@smgpolice.demo']
    ofc1 = users['officer1@smgpolice.demo']
    ofc2 = users['officer2@smgpolice.demo']
    for cp_code, officer, shift in [('CP-SMG-01', ofc1, 'MORNING'), ('CP-SMG-02', ofc2, 'EVENING')]:
        if not PostDeployment.query.filter_by(officer_id=officer.id, is_active=True).first():
            db.session.add(
                PostDeployment(
                    post_id=posts[cp_code].id,
                    officer_id=officer.id,
                    shift_name=shift,
                    is_active=True,
                    assigned_by=admin_user.id,
                )
            )
    db.session.commit()

    # 7. Seed realistic simulated inspections, documents, persons, cash/goods, evidence & incidents
    if Inspection.query.count() == 0:
        specs = [
            ('SMG-2026-00001', 'SMG-2026-DEMO', 'CP-SMG-01', ofc1, 'KA14AB1042', 'SUV', 'Toyota Innova', 'Sagara', 'Shivamogga', 'Business', 'FLAGGED', 2),
            ('SMG-2026-00002', 'SMG-2026-DEMO', 'CP-SMG-01', ofc1, 'KA14CD3319', 'CAR', 'Maruti Dzire', 'Hosnagar', 'Shivamogga', 'Family Visit', 'COMPLETED', 5),
            ('SMG-2026-00003', 'SMG-2026-DEMO', 'CP-SMG-01', ofc1, 'KA14EF7781', 'TWO_WHEELER', 'Honda Activa', 'Ripponpet', 'Shivamogga', 'Commute', 'COMPLETED', 8),
            ('SMG-2026-00004', 'SMG-2026-DEMO', 'CP-SMG-02', ofc2, 'KA14GH5520', 'TRUCK', 'Tata 407', 'Chikkamagaluru', 'Bhadravathi', 'Supply Delivery', 'DETAINED', 4),
            ('SMG-2026-00005', 'SMG-2026-DEMO', 'CP-SMG-02', ofc2, 'KA14JK9021', 'VAN', 'Force Traveller', 'Tarikere', 'Shivamogga', 'Event Staff', 'FLAGGED', 6),
            ('SMG-2026-00006', 'SMG-2026-DEMO', 'CP-SMG-03', ofc1, 'KA14LM2145', 'CAR', 'Hyundai Creta', 'Agumbe', 'Thirthahalli', 'Tourism', 'COMPLETED', 10),
            ('SMG-2026-00007', 'SMG-2026-DEMO', 'CP-SMG-04', ofc1, 'KA14NP6610', 'SUV', 'Mahindra Bolero', 'Jog Falls', 'Sagara', 'Private', 'COMPLETED', 12),
            ('SMG-2026-00008', 'SMG-2026-DEMO', 'CP-SMG-06', ofc2, 'KA14QR8832', 'BUS', 'Ashok Leyland', 'Anavatti', 'Shikaripura', 'Public Transit', 'COMPLETED', 16),
            ('SMG-2026-00009', 'SMG-2026-DEMO', 'CP-SMG-01', ofc1, 'KA14AB1042', 'SUV', 'Toyota Innova', 'Shivamogga', 'Sagara', 'Return Trip', 'COMPLETED', 20),
            ('SMG-2023-00010', 'SMG-2023-HIST', 'CP-SMG-02', ofc2, 'KA14ST4412', 'CAR', 'Tata Nexon', 'Kadur', 'Bhadravathi', 'Campaign', 'FLAGGED', 900),
        ]

        created_insps: dict[str, Inspection] = {}
        for ref, cyc_code, cp_code, officer, reg, vtype, model, orig, dest, purpose, status, hrs_ago in specs:
            p = posts[cp_code]
            insp = Inspection(
                reference_no=ref,
                election_cycle_id=cycles[cyc_code].id,
                post_id=p.id,
                officer_id=officer.id,
                vehicle_reg_no=reg,
                vehicle_type=vtype,
                vehicle_make_model=model,
                origin=orig,
                destination=dest,
                travel_purpose=purpose,
                latitude=p.latitude,
                longitude=p.longitude,
                status=status,
                remarks='Simulated hackathon demo inspection record.',
                inspected_at=now - timedelta(hours=hrs_ago),
            )
            db.session.add(insp)
            db.session.flush()
            created_insps[ref] = insp

            # Standard document checklist
            for dt in ('DL', 'RC', 'INSURANCE', 'FITNESS', 'PERMIT'):
                doc_status = 'VERIFIED'
                expiry = date.today() + timedelta(days=180)
                if ref == 'SMG-2026-00001' and dt == 'INSURANCE':
                    doc_status = 'EXPIRED'
                    expiry = date.today() - timedelta(days=15)
                elif ref == 'SMG-2026-00004' and dt == 'PERMIT':
                    doc_status = 'MISSING'
                    expiry = None
                elif ref == 'SMG-2026-00005' and dt == 'FITNESS':
                    doc_status = 'INCONSISTENT'
                elif ref == 'SMG-2026-00008' and dt == 'PERMIT':
                    doc_status = 'PENDING'
                db.session.add(
                    InspectionDocument(
                        inspection_id=insp.id,
                        doc_type=dt,
                        is_checked=doc_status != 'PENDING',
                        status=doc_status,
                        expiry_date=expiry,
                        remarks='Flagged during demo check.' if doc_status not in ('VERIFIED', 'PENDING') else None,
                        verified_by=officer.id if doc_status != 'PENDING' else None,
                        verified_at=now - timedelta(hours=hrs_ago) if doc_status != 'PENDING' else None,
                    )
                )

        # Persons (encrypted PII + masked IDs)
        db.session.add_all([
            InspectionPerson(
                inspection_id=created_insps['SMG-2026-00001'].id,
                person_role='DRIVER',
                full_name='Ramesh Naik (Demo)',
                phone_enc=encrypt_text('9000011122'),
                id_type='DL',
                id_number_enc=encrypt_text('KA142019004821'),
                id_masked=mask_identifier('KA142019004821'),
                legal_basis_note='Cash verification check',
            ),
            InspectionPerson(
                inspection_id=created_insps['SMG-2026-00004'].id,
                person_role='DRIVER',
                full_name='Prakash Rao (Demo)',
                phone_enc=encrypt_text('9000033344'),
                id_type='DL',
                id_number_enc=encrypt_text('KA142016009912'),
                id_masked=mask_identifier('KA142016009912'),
                legal_basis_note='Cargo inspection check',
            ),
        ])

        # Cash & Goods
        db.session.add_all([
            CashGoodsRecord(
                inspection_id=created_insps['SMG-2026-00001'].id,
                category='CASH',
                description='Unaccounted currency bundles inside rear bag',
                cash_amount=185000.00,
                declared_purpose='Hardware store settlement (no invoice)',
                is_prohibited=False,
                action_status='UNDER_REVIEW',
                inspecting_officer_id=ofc1.id,
            ),
            CashGoodsRecord(
                inspection_id=created_insps['SMG-2026-00004'].id,
                category='LIQUOR',
                description='Unlabelled liquor cartons concealed under crates',
                cash_amount=0.0,
                quantity=18,
                unit='boxes',
                declared_purpose='No permit presented',
                is_prohibited=True,
                action_status='DETAINED',
                legal_section_note='Referred for statutory verification',
                inspecting_officer_id=ofc2.id,
                supervising_officer_id=sup_user.id,
                approved_at=now - timedelta(hours=3),
            ),
            CashGoodsRecord(
                inspection_id=created_insps['SMG-2026-00005'].id,
                category='CAMPAIGN_MATERIAL',
                description='Unmarked printed pamphlets and caps',
                cash_amount=0.0,
                quantity=12,
                unit='bundles',
                declared_purpose='Printing press delivery',
                is_prohibited=False,
                action_status='DECLARED_CLEARED',
                inspecting_officer_id=ofc2.id,
            ),
        ])

        # Simulated Encrypted Evidence Files (real AES-256-GCM + SHA-256)
        digest = sha256_hex(_SAMPLE_JPEG_1)
        for evd_no, insp_ref, cat, desc, uploader in [
            ('EVD-2026-00001', 'SMG-2026-00001', 'CASH_GOODS', 'Simulated boot photo — cash bundles (demo)', ofc1),
            ('EVD-2026-00002', 'SMG-2026-00004', 'FINDING', 'Simulated cargo photo — liquor boxes (demo)', ofc2),
        ]:
            key, iv, tag = save_encrypted_file(_SAMPLE_JPEG_1)
            insp = created_insps[insp_ref]
            db.session.add(
                EvidenceItem(
                    evidence_no=evd_no,
                    inspection_id=insp.id,
                    category=cat,
                    description=desc,
                    remarks='Seeded simulated evidence item.',
                    original_filename=f'{evd_no.lower()}.jpg',
                    storage_key=key,
                    mime_type='image/jpeg',
                    file_size_bytes=len(_SAMPLE_JPEG_1),
                    sha256_hash=digest,
                    encryption_iv=iv,
                    encryption_tag=tag,
                    latitude=insp.latitude,
                    longitude=insp.longitude,
                    gps_accuracy_m=8.0,
                    uploaded_by=uploader.id,
                    captured_at=insp.inspected_at,
                )
            )

        # Violations / Incidents across all 4 workflow states
        inc_specs = [
            ('INC-2026-00001', 'SMG-2026-00001', 'UNACCOUNTED_CASH', 'HIGH', 'Unaccounted cash Rs. 1.85 Lakh without invoice', 'REPORTED', ofc1),
            ('INC-2026-00002', 'SMG-2026-00004', 'LIQUOR_SUSPECTED', 'CRITICAL', '18 boxes unlabelled liquor detained', 'INVESTIGATING', ofc2),
            ('INC-2026-00003', 'SMG-2026-00005', 'DOCUMENT_ISSUE', 'MEDIUM', 'Inconsistent fitness certificate remarks', 'ACKNOWLEDGED', ofc2),
            ('INC-2023-00004', 'SMG-2023-00010', 'CAMPAIGN_VIOLATION', 'LOW', 'Historical 2023 demo campaign notice', 'CLOSED', ofc2),
        ]
        for inc_no, ref, cat, sev, title, st, reporter in inc_specs:
            insp = created_insps[ref]
            inc = Incident(
                incident_no=inc_no,
                inspection_id=insp.id,
                post_id=insp.post_id,
                vehicle_reg_no=insp.vehicle_reg_no,
                category=cat,
                severity=sev,
                title=title,
                description='Simulated incident record for hackathon demonstration.',
                status=st,
                reported_by=reporter.id,
                assigned_to=sup_user.id,
                latitude=insp.latitude,
                longitude=insp.longitude,
                reported_at=insp.inspected_at,
            )
            db.session.add(inc)
            db.session.flush()
            db.session.add(
                IncidentTimeline(
                    incident_id=inc.id,
                    from_status=None,
                    to_status='REPORTED',
                    note='Reported by field officer.',
                    acted_by=reporter.id,
                    acted_at=insp.inspected_at,
                )
            )
            if st != 'REPORTED':
                db.session.add(
                    IncidentTimeline(
                        incident_id=inc.id,
                        from_status='REPORTED',
                        to_status=st,
                        note=f'Supervisor moved status to {st}.',
                        acted_by=sup_user.id,
                        acted_at=insp.inspected_at + timedelta(minutes=25),
                    )
                )
            if st in ('REPORTED', 'INVESTIGATING'):
                db.session.add(
                    Notification(
                        recipient_id=sup_user.id,
                        recipient_role='SUPERVISOR',
                        incident_id=inc.id,
                        post_id=insp.post_id,
                        title=f'[{sev}] {inc_no}: {title}',
                        message=f'Vehicle {insp.vehicle_reg_no} at {insp.post.code}.',
                        severity=sev,
                        is_read=(st != 'REPORTED'),
                        channel='IN_APP',
                    )
                )

        db.session.add(
            AuditLog(
                actor_id=admin_user.id,
                actor_role='ADMIN',
                action='SEED_INITIALIZED',
                entity_type='SYSTEM',
                entity_id='DEMO',
                ip_address='127.0.0.1',
                metadata_json='{"note":"Simulated Shivamogga dataset loaded"}',
            )
        )
        db.session.commit()
