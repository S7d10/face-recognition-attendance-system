function saveEmployeeForm(form, endpoint, bodyFor) {
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const feedback = form.querySelector('.employee-feedback');
    const buttons = form.querySelectorAll('button');
    const body = bodyFor(form, event);
    feedback.textContent = '';
    buttons.forEach(button => { button.disabled = true; });
    try {
      const response = await fetch(endpoint, {method: 'POST', body});
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'تعذّر حفظ التغييرات.');
      }
      window.history.replaceState(null, '', '/#employees');
      window.location.reload();
    } catch (error) {
      feedback.textContent = error.message;
      buttons.forEach(button => { button.disabled = false; });
    }
  });
}

for (const form of document.querySelectorAll('.employee-photo')) {
  saveEmployeeForm(form, '/employee-photo/' + form.dataset.employeeId,
    form => form.querySelector('input[type=file]').files[0]
  );
}
for (const form of document.querySelectorAll('.employee-review')) {
  saveEmployeeForm(form, '/employee-photo/' + form.dataset.employeeId + '/review',
    (form, event) => new URLSearchParams(new FormData(form, event.submitter))
  );
}


for (const form of document.querySelectorAll('.employee-delete')) {
  form.addEventListener('submit', event => {
    const name = form.closest('.employee-row').querySelector('.employee-name').textContent;
    if (!window.confirm('حذف حساب ' + name + '؟ يبقى سجل الدوام السابق.')) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  });
  saveEmployeeForm(form, '/employees/' + form.dataset.employeeId + '/delete', () => undefined);
}

for (const toggle of document.querySelectorAll('.photo-toggle')) {
  toggle.addEventListener('click', () => {
    const panel = document.getElementById(toggle.getAttribute('aria-controls'));
    panel.hidden = !panel.hidden;
    toggle.setAttribute('aria-expanded', String(!panel.hidden));
    if (!panel.hidden) panel.querySelector('input[type=file]').focus();
  });
}

const search = document.getElementById('employee-search');
if (search) {
  const rows = [...document.querySelectorAll('.employee-row')].map(row => ({
    row, name: row.querySelector('.employee-identity').textContent.toLowerCase()
  }));
  search.addEventListener('input', () => {
    const terms = search.value.trim().toLowerCase().split(/\s+/);
    let found = false;
    for (const employee of rows) {
      employee.row.hidden = !terms.every(term => employee.name.includes(term));
      if (!employee.row.hidden) found = true;
    }
    document.getElementById('employee-no-results').hidden = found;
  });
}

