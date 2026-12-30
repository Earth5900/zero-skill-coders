# Judge Demo Script (End-to-End Flow)

All records are simulated fake data for Shivamogga District Police.

1. **Open two browser windows** (or one normal + one incognito) to `http://127.0.0.1:5000`.
2. **Window A — Supervisor:** Log in as `supervisor@smgpolice.demo` (`Demo@1234`). Open **Live Monitoring** (`/monitoring`) or keep **Dashboard** open so you can watch live Socket.IO alerts arrive.
3. **Window B — Officer:** Log in as `officer1@smgpolice.demo` (`Demo@1234`).
   - Optionally click **Run RBAC Check** on the Dashboard to show clear HTTP `403` JSON denial on Supervisor/Admin routes and another check post.
   - Go to **Vehicle Inspection** (`/inspections`), record a new vehicle (e.g., `KA14MD2026`, `SUV`, Destination `Shivamogga`, Driver name & ID).
   - On the Inspection Detail page, verify/flag **Documents** (mark `INSURANCE` as `EXPIRED` and optionally upload a scan).
   - Click **Add / Manage** under **Cash & Goods**, add an entry (e.g., `CASH`, `₹150000`, `UNDER_REVIEW`).
   - Click **Capture Evidence**, click **Get GPS** (allow permission or keep check post coords), take a camera snapshot or upload a JPG/PNG, and save. Show the `SHA-256` hash in **Evidence Vault** (`/evidence`) and click **Verify Integrity**.
   - Click **Report Violation** on the inspection detail page, choose `HIGH` or `CRITICAL`, submit.
4. **Back to Window A — Supervisor:**
   - Observe the **live alert toast** and incremented bell badge immediately via Flask-SocketIO.
   - Open the incident, inspect linked evidence and **GIS Map** (`/map`).
   - Update status through `ACKNOWLEDGED` → `INVESTIGATING` → `CLOSED` with action notes.
5. **Show Reports & Admin:**
   - As Supervisor, open **Reports & Analytics** (`/reports`), filter by election cycle/date, and download **Posts / Vehicles / Violations CSV** + test **Print**.
   - Log in as `admin@smgpolice.demo` (`Demo@1234`), open **Check Posts** (`/check-posts`) to show deployment/coordinate editing, and **Administration** / **Audit Logs** (`/admin/users`, `/admin/audit-logs`).
