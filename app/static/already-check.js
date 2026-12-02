/* Already in the lab (GitHub #163, #167): under a field marked
   data-already-url (a primer's Sequence, a new plasmid's Name), a line
   naming the records the lab already has with what is typed there, each a
   link. It never blocks saving: a second tube, or two plasmids sharing a
   name, may be meant. The server answers {"notes": [HTML, …]}
   (inventory_routes.same_sequence, plasmid_routes.plasmids_same_name),
   given q and the id of the record being edited, which it leaves out. The
   hidden input named by data-already-seen keeps what the line was shown
   for, so saving doesn't say it again. */
(function () {
  const WAIT = 350;

  function wire(input) {
    if (input.dataset.alreadyWired) return;
    input.dataset.alreadyWired = '1';
    const form = input.form;
    const line = document.createElement('p');
    line.className = 'record-wide record-fill-hint is-warning';
    line.setAttribute('role', 'status');
    line.hidden = true;
    (input.closest('label') || input).after(line);
    let seen = null;
    if (form && input.dataset.alreadySeen) {
      seen = form.querySelector(`input[name="${input.dataset.alreadySeen}"]`);
      if (!seen) {
        seen = Object.assign(document.createElement('input'), { type: 'hidden', name: input.dataset.alreadySeen });
        form.appendChild(seen);
      }
    }
    let timer = 0;
    let asked = '';
    let turn = 0;

    function show(notes, value) {
      line.innerHTML = notes.join('<br>');
      line.hidden = !notes.length;
      if (seen) seen.value = notes.length ? value : '';
    }

    function check() {
      const value = input.value.trim();
      if (value === asked) return;
      asked = value;
      const mine = ++turn;
      if (!value) { show([], ''); return; }
      const params = new URLSearchParams({ q: value });
      const id = form && form.querySelector('input[name="id"]');
      if (id && id.value) params.append('id', id.value);
      fetch(`${input.dataset.alreadyUrl}?${params}`, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
        .then((r) => (r.ok ? r.json() : { notes: [] }))
        .then((answer) => { if (mine === turn) show(answer.notes || [], value); })
        .catch(() => { if (mine === turn) asked = ''; });   // asked again on the next key
    }

    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(check, WAIT); });
    input.addEventListener('change', check);
    // The record dialog opens for another record: start again from its value.
    const dialog = input.closest('dialog');
    if (dialog) dialog.addEventListener('record-dialog:open', () => {
      clearTimeout(timer);
      asked = '';
      turn += 1;
      show([], '');
      check();
    });
  }

  function wireAll(root) { (root || document).querySelectorAll('[data-already-url]').forEach(wire); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => wireAll());
  else wireAll();
})();
