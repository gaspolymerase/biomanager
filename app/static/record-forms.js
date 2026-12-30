/* What a record dialog's form does beyond its fields (every page; base.html).
 *
 *   ⌘↵ / Ctrl+↵      saves the form of the dialog that is open, as its main
 *                    button would, and that button shows the keys.
 *   select[data-segmented], and a dialog's Sex (name gender or sex) with
 *                    four choices or fewer: the choices as a row of buttons.
 *                    The select stays the field (it is what is saved, and
 *                    what a dialog's script fills in); the buttons follow it.
 *   fieldset[data-reveal] (data-reveal-label="Add a transgene"): its first
 *                    field and every one with a value show; the rest wait
 *                    behind + Add a transgene, one more each time.
 *
 * A dialog's script fills its fields when it opens, without telling anyone,
 * so the buttons and the hidden fields are brought up to date each time a
 * dialog opens (its open attribute) and whenever a field changes.
 */
(function () {
  'use strict';

  const t = window.t || ((s) => s);
  const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || '');
  const keys = mac ? '⌘↵' : 'Ctrl ↵';
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };

  const mainButton = (dialog) => dialog.querySelector('.record-dialog-foot button[type="submit"].btn-primary, .record-dialog-foot .btn-primary[type="submit"]');

  /* ------------------------------------------------------------- ⌘↵ */

  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || !(event.metaKey || event.ctrlKey) || event.altKey || event.defaultPrevented) return;
    const dialog = event.target.closest && event.target.closest('dialog.record-dialog[open]');
    if (!dialog) return;
    const button = mainButton(dialog);
    const form = button && button.form;
    if (!form || button.disabled) return;
    event.preventDefault();
    if (form.requestSubmit) form.requestSubmit(button); else button.click();
  });

  function showKeys(dialog) {
    const button = mainButton(dialog);
    if (!button || button.querySelector('.dt-kbd')) return;
    const kbd = el('kbd', 'dt-kbd', keys);
    kbd.setAttribute('aria-hidden', 'true');
    button.appendChild(kbd);
    button.setAttribute('aria-keyshortcuts', mac ? 'Meta+Enter' : 'Control+Enter');
  }

  /* -------------------------------------------------------- segmented */

  const segmentable = (select) => select.tagName === 'SELECT' && !select.multiple && select.options.length <= 4
    && (select.hasAttribute('data-segmented') || (/^(gender|sex)$/.test(select.name) && !!select.closest('.record-dialog-body')));

  function segment(select) {
    if (select.dataset.segmentedDrawn) return;
    select.dataset.segmentedDrawn = '1';
    const row = el('div', 'seg-field');
    row.setAttribute('role', 'radiogroup');
    const label = select.closest('label');
    const words = label && Array.from(label.childNodes).find((n) => (n.nodeType === 3 || n.tagName === 'SPAN') && n.textContent.trim());
    const name = words ? words.textContent.trim() : '';
    if (name) row.setAttribute('aria-label', name);
    const buttons = Array.from(select.options).map((option) => {
      const b = el('button', 'seg-field-item', option.textContent.trim());
      b.type = 'button';
      b.setAttribute('role', 'radio');
      b.dataset.value = option.value;
      b.addEventListener('click', () => {
        if (select.disabled) return;
        select.value = option.value;
        select.dispatchEvent(new Event('change', { bubbles: true }));
      });
      row.appendChild(b);
      return b;
    });
    select.classList.add('is-segmented');
    select.tabIndex = -1;
    select.after(row);
    const sync = () => {
      buttons.forEach((b) => {
        b.setAttribute('aria-checked', b.dataset.value === select.value ? 'true' : 'false');
        b.disabled = select.disabled;
      });
    };
    select.addEventListener('change', sync);
    select._syncSegments = sync;
    sync();
  }

  /* ----------------------------------------------------------- reveal */

  // A list the way a Mac draws one: the fields as rows of one box, and + and
  // − along its foot. + shows the next row; − takes away the row last
  // picked (or the last one), and the rows after it move up, so the fields
  // (Transgene 1, 2…) stay filled from the first with no gaps.
  function reveal(fieldset) {
    const fields = Array.from(fieldset.querySelectorAll(':scope > label, :scope > .rf-list > label'));
    if (fields.length < 2) return;
    const input = (f) => f.querySelector('input, select, textarea');
    let list = fieldset.querySelector(':scope > .rf-list');
    if (!list) {
      list = el('div', 'rf-list');
      const legend = fieldset.querySelector(':scope > legend');
      if (legend) list.setAttribute('aria-label', legend.textContent.trim());
      fields[0].before(list);
      fields.forEach((f) => {
        // Its words stay for a screen reader, and as the field's placeholder.
        const words = Array.from(f.childNodes).filter((n) => n.nodeType === 3 && n.textContent.trim());
        const name = words.map((n) => n.textContent.trim()).join(' ');
        words.forEach((n) => n.remove());
        if (name) {
          f.prepend(el('span', 'sr-only', name));
          if (input(f) && !input(f).placeholder) input(f).placeholder = name;
        }
        list.appendChild(f);
      });
      const bar = el('div', 'rf-list-bar');
      const add = el('button', 'rf-list-btn', '+');
      const take = el('button', 'rf-list-btn', '−');
      add.type = take.type = 'button';
      add.setAttribute('aria-label', fieldset.dataset.revealLabel || t('Add another'));
      take.setAttribute('aria-label', t('Remove the selected one'));
      bar.append(add, take);
      list.appendChild(bar);
      let picked = null;
      list.addEventListener('focusin', (event) => {
        const row = fields.find((f) => f.contains(event.target));
        if (!row) return;
        picked = row;
        fields.forEach((f) => f.classList.toggle('is-picked', f === row));
      });
      add.addEventListener('click', () => {
        const next = fields.find((f) => f.hidden);
        if (!next) return;
        next.hidden = false;
        if (input(next)) input(next).focus();
        sync();
      });
      take.addEventListener('click', () => {
        const shown = fields.filter((f) => !f.hidden);
        const gone = picked && !picked.hidden ? picked : shown[shown.length - 1];
        const at = shown.indexOf(gone);
        // The rows after it move up one; the last shown is emptied and put away.
        for (let i = at; i < shown.length; i += 1) {
          const from = shown[i + 1];
          input(shown[i]).value = from ? input(from).value : '';
          input(shown[i]).dispatchEvent(new Event('change', { bubbles: true }));
        }
        if (shown.length > 1) shown[shown.length - 1].hidden = true;
        picked = null;
        fields.forEach((f) => f.classList.remove('is-picked'));
        sync();
      });
      const sync = () => {
        const shown = fields.filter((f) => !f.hidden);
        add.disabled = !fields.some((f) => f.hidden);
        take.disabled = shown.length === 1 && !(input(shown[0]).value || '').trim();
      };
      list._sync = sync;
      list.addEventListener('input', sync);
    }
    const filled = (f) => (input(f).value || '').trim() !== '';
    // The first, every filled one, and any before a filled one (no gaps).
    const last = fields.reduce((at, f, i) => (filled(f) ? i : at), 0);
    fields.forEach((f, i) => { f.hidden = i > last; f.classList.remove('is-picked'); });
    list._sync();
  }

  /* ------------------------------------------------------------- setup */

  function refresh(root) {
    root.querySelectorAll('select').forEach((select) => {
      if (segmentable(select)) segment(select);
      if (select._syncSegments) select._syncSegments();
    });
    root.querySelectorAll('fieldset[data-reveal]').forEach(reveal);
  }

  function opened(dialog) {
    if (!dialog.matches('.record-dialog')) return;
    showKeys(dialog);
    refresh(dialog);
    // The dialog's own script may fill it just after it opens.
    setTimeout(() => refresh(dialog), 0);
  }

  new MutationObserver((changes) => {
    changes.forEach((c) => { if (c.target.open) opened(c.target); });
  }).observe(document.documentElement, { subtree: true, attributes: true, attributeFilter: ['open'] });

  document.addEventListener('reset', (event) => {
    const dialog = event.target.closest && event.target.closest('dialog.record-dialog');
    if (dialog) setTimeout(() => refresh(dialog), 0);
  }, true);

  const init = () => document.querySelectorAll('dialog.record-dialog').forEach(refresh);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
}());
