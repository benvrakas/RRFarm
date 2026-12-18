// Shared form-submission helpers for RRFarm pages.

function wireSelectAll() {
  const all = document.getElementById('select-all');
  if (!all) return;
  const boxes = () =>
    document.querySelectorAll('input[name="printer_ids"]');
  all.addEventListener('change', () => {
    boxes().forEach((b) => (b.checked = all.checked));
  });
  boxes().forEach((b) =>
    b.addEventListener('change', () => {
      all.checked = [...boxes()].every((x) => x.checked);
    })
  );
}

function wireForm(formId, endpoint, renderResult, busyMsg) {
  const form = document.getElementById(formId);
  if (!form) return;
  const result = document.getElementById('result');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!form.querySelector('input[name="printer_ids"]:checked')) {
      result.innerHTML = '<div class="warn">Select at least one printer.</div>';
      return;
    }
    const btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    result.innerHTML =
      '<div class="busy">' + (busyMsg || 'Working…') + '</div>';
    try {
      const resp = await fetch(endpoint, {
        method: 'POST',
        body: new FormData(form),
      });
      const data = await resp.json();
      result.innerHTML = renderResult(data);
    } catch (err) {
      result.innerHTML = '<div class="warn">Request failed: ' + err + '</div>';
    } finally {
      btn.disabled = false;
    }
  });
}
