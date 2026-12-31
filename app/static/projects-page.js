/* Projects and their folders (templates/projects.html, project_folder.html;
   app/projects.py).

   - New project / New folder asks for a name, makes it and opens it.
   - Rename asks for the new name.
   - An experiment's row can be dragged onto a folder's card, or its Folder
     menu changed: it moves there at once.
   - The status chips show one status's experiments.
   - About, Data folder and the notebook topic save as they change.
   - Copy puts the data folder's path on the clipboard. */
(function () {
  'use strict';

  const root = document.querySelector('[data-pj]');
  if (!root) return;
  const t = window.t || ((s) => s);
  const say = (message, kind) => { if (message && window.BiomanagerShell) window.BiomanagerShell.toast(message, kind); };
  const saveStatus = document.querySelector('[data-save-status]');

  function post(url, fields) {
    const form = new FormData();
    Object.keys(fields || {}).forEach((k) => form.append(k, fields[k] == null ? '' : fields[k]));
    return fetch(url, { method: 'POST', body: form, headers: { 'X-Requested-With': 'fetch' } })
      .then((r) => r.json().catch(() => ({ ok: r.ok })).then((d) => {
        if (!r.ok || d.ok === false) throw new Error(d.error || t("Couldn't save that."));
        return d;
      }));
  }
  const fail = (err) => say(err.message, 'danger');
  const ask = (question, value) => window.BioDialog.prompt(question, value || '');

  // ------------------------------------------------------------- new and rename

  document.querySelectorAll('[data-pj-new]').forEach((button) => {
    button.addEventListener('click', () => {
      ask(button.dataset.pjAsk, '').then((name) => {
        if (!name || !name.trim()) return;
        post(root.dataset.pjCreate, { name: name.trim(), parent_id: button.dataset.pjParent || '' })
          .then((d) => { window.location.href = d.url; }).catch(fail);
      });
    });
  });

  document.querySelectorAll('[data-pj-rename]').forEach((button) => {
    button.addEventListener('click', () => {
      { const box = button.closest('details'); if (box) box.open = false; }
      const was = document.querySelector('.page-head h1')?.textContent.trim() || '';
      ask(button.dataset.pjAsk, was).then((name) => {
        if (!name || !name.trim() || name.trim() === was) return;
        post(root.dataset.pjUpdate, { name: name.trim() }).then(() => window.location.reload()).catch(fail);
      });
    });
  });

  // ------------------------------------------------------------- moving a folder

  const moveDialog = root.querySelector('[data-pj-move-dialog]');
  document.querySelectorAll('[data-pj-move-open]').forEach((button) => {
    button.addEventListener('click', () => {
      { const box = button.closest('details'); if (box) box.open = false; }
      if (moveDialog) moveDialog.showModal();
    });
  });
  root.querySelectorAll('[data-pj-move-close]').forEach((b) => b.addEventListener('click', () => moveDialog.close()));

  // A menu closes when you click outside it.
  document.addEventListener('click', (event) => {
    document.querySelectorAll('details.pj-menu[open]').forEach((menu) => {
      if (!menu.contains(event.target)) menu.open = false;
    });
  });

  // ------------------------------------------------------------- filing experiments

  function file(experimentId, folderId) {
    return post(root.dataset.pjFile, { experiment_id: experimentId, folder_id: folderId })
      .then((d) => { say(d.message, 'success'); return d; });
  }

  root.querySelectorAll('[data-pj-refile]').forEach((select) => {
    select.dataset.was = select.value;
    select.addEventListener('change', () => {
      file(select.dataset.pjRefile, select.value)
        .then(() => window.setTimeout(() => window.location.reload(), 400))
        .catch((err) => { select.value = select.dataset.was; fail(err); });
    });
  });

  let dragged = null;
  root.querySelectorAll('[data-pj-exp]').forEach((row) => {
    row.addEventListener('dragstart', (event) => {
      dragged = row;
      row.classList.add('is-dragging');
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData('text/plain', row.dataset.pjName || '');
      root.classList.add('pj-dragging');
    });
    row.addEventListener('dragend', () => {
      row.classList.remove('is-dragging');
      root.classList.remove('pj-dragging');
      root.querySelectorAll('.pj-drop.is-over').forEach((el) => el.classList.remove('is-over'));
      dragged = null;
    });
  });
  root.querySelectorAll('[data-pj-drop]').forEach((card) => {
    card.addEventListener('dragover', (event) => {
      if (!dragged) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = 'move';
      card.classList.add('is-over');
    });
    card.addEventListener('dragleave', () => card.classList.remove('is-over'));
    card.addEventListener('drop', (event) => {
      if (!dragged) return;
      event.preventDefault();
      card.classList.remove('is-over');
      const id = dragged.dataset.pjExp;
      file(id, card.dataset.pjDrop).then(() => window.setTimeout(() => window.location.reload(), 400)).catch(fail);
    });
  });

  // ------------------------------------------------------------- status chips

  const chips = Array.from(root.querySelectorAll('[data-pj-filter]'));
  chips.forEach((chip) => {
    chip.addEventListener('click', () => {
      const status = chip.dataset.pjFilter;
      chips.forEach((c) => c.setAttribute('aria-pressed', c === chip ? 'true' : 'false'));
      let shown = 0;
      root.querySelectorAll('[data-pj-row]').forEach((row) => {
        row.hidden = Boolean(status) && row.dataset.status !== status;
        if (!row.hidden) shown += 1;
      });
      const none = root.querySelector('[data-pj-nomatch]');
      if (none) none.hidden = shown > 0;
    });
  });

  // ------------------------------------------------------------- fields that save

  function saved(text) {
    if (!saveStatus) return;
    saveStatus.textContent = text;
    window.clearTimeout(saved.timer);
    saved.timer = window.setTimeout(() => { saveStatus.textContent = ''; }, 2000);
  }

  root.querySelectorAll('[data-pj-field]').forEach((field) => {
    let timer = null;
    const name = field.dataset.pjField;
    // The topic and the data folder change what the page shows: it is
    // drawn again once they are saved, never while you are still typing.
    const redraw = name === 'notebook_tab_id' || name === 'storage_path';
    let last = field.value;
    const save = (finished) => {
      if (field.value === last && !finished) return;
      last = field.value;
      saved(t('Saving…'));
      post(root.dataset.pjUpdate, { [name]: field.value })
        .then(() => {
          saved(t('Saved'));
          if (finished && redraw) window.setTimeout(() => window.location.reload(), 300);
        })
        .catch((err) => { saved(''); fail(err); });
    };
    if (field.tagName === 'SELECT') {
      field.addEventListener('change', () => save(true));
    } else {
      field.addEventListener('input', () => { window.clearTimeout(timer); timer = window.setTimeout(() => save(false), 700); });
      field.addEventListener('change', () => { window.clearTimeout(timer); save(true); });
    }
  });

  root.querySelectorAll('[data-pj-copy]').forEach((button) => {
    button.addEventListener('click', () => {
      navigator.clipboard.writeText(button.dataset.pjCopy).then(() => say(button.dataset.pjCopied, 'success'));
    });
  });
}());
