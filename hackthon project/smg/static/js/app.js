document.addEventListener('DOMContentLoaded', () => {
  // Demo account quick-fill buttons on Login screen
  document.querySelectorAll('[data-demo-email]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const emailInput = document.getElementById('email');
      const pwInput = document.getElementById('password');
      if (emailInput && pwInput) {
        emailInput.value = btn.getAttribute('data-demo-email') || '';
        pwInput.value = 'Demo@1234';
      }
    });
  });

  // Live RBAC check runner on Dashboard
  const rbacBtn = document.getElementById('run-rbac-btn');
  const rbacResults = document.getElementById('rbac-results');
  if (rbacBtn && rbacResults) {
    rbacBtn.addEventListener('click', async () => {
      const ownPost = rbacBtn.getAttribute('data-own-post');
      const otherPost = rbacBtn.getAttribute('data-other-post');

      const checks = [
        { label: 'Own / Assigned Check Post Scope', url: `/scope-check/post/${ownPost}` },
        { label: 'Another Check Post Scope', url: `/scope-check/post/${otherPost}` },
        { label: 'Supervisor District Route', url: '/scope-check/supervisor' },
        { label: 'Admin Configuration Route', url: '/scope-check/admin' },
      ];

      rbacBtn.disabled = true;
      rbacBtn.textContent = 'Checking...';
      rbacResults.innerHTML = '';

      for (const c of checks) {
        try {
          const res = await fetch(c.url, {
            credentials: 'same-origin',
            headers: { Accept: 'application/json' },
          });
          const contentType = res.headers.get('content-type') || '';
          const data = contentType.includes('application/json')
            ? await res.json()
            : { allowed: false, message: res.statusText || 'Access denied.' };
          const ok = res.ok && data.allowed;
          const col = document.createElement('div');
          col.className = 'col-md-6';
          col.innerHTML = `
            <div class="p-3 rounded border small ${
              ok ? 'bg-success-subtle border-success-subtle text-success-emphasis'
                 : 'bg-danger-subtle border-danger-subtle text-danger-emphasis'
            }">
              <div class="fw-semibold">
                <i class="bi ${ok ? 'bi-check-circle-fill' : 'bi-x-circle-fill'} me-1"></i>
                ${c.label}
              </div>
              <div class="mt-1">${res.status}: ${data.message || ''}</div>
            </div>`;
          rbacResults.appendChild(col);
        } catch (_err) {
          const col = document.createElement('div');
          col.className = 'col-md-6';
          col.innerHTML = `<div class="p-3 rounded border small bg-warning-subtle">Request failed for ${c.label}</div>`;
          rbacResults.appendChild(col);
        }
      }

      rbacBtn.disabled = false;
      rbacBtn.textContent = 'Run RBAC Check';
    });
  }
});
