/* The app's own form controls, over the browser's (loaded on every page):
 *
 *   input[type=date | datetime-local | time]  a grey pill that reads the
 *       date as people write it ("30 Dec 2026", "2026年12月30日") and opens
 *       the system's calendar on a click, rather than the browser's
 *       mm/dd/yyyy boxes. The input stays the field: it is laid over the
 *       pill, unseen, and is what the form sends.
 *   input[type=number] counting whole things (min 0 or more)  a short field
 *       with − and + beside it, held down to keep counting.
 *   input[type=file] in sight  the app's own Choose a file… button and the
 *       file's name, rather than the browser's "Choose File  No file
 *       chosen"; a file dropped on it is taken too. An input a page hides
 *       behind its own button (hidden, sr-only) is left alone.
 *   [data-row-list]  rows a person adds and takes away (the wean rows, a
 *       protocol's steps): a bar under them with + and −, as a Mac list
 *       has, rather than a × on every row. + presses the list's own
 *       [data-row-add] button, so the page still makes the row; − takes
 *       away the row last typed in, or else the last.
 *   Ctrl / ⌘ held  shows the keys on buttons (:root.keys-shown), which are
 *       otherwise out of sight, as a Mac names keys in menus only.
 *   :root.by-pointer  while the last thing done was a click or a tap, so a
 *       clicked dropdown is not ringed as a keyed-to one is.
 *
 * A field in a sheet's cell, or one marked data-plain, is left as it is.
 */
(function () {
  'use strict';

  const t = window.t || ((s) => s);
  const lang = document.documentElement.lang || navigator.language || 'en';
  const SKIP = '.dt, .sheet, [data-plain], .dt-toolbar, .dt-filter, .cal-grid';
  const valueOf = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');

  const make = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };

  // Told when a script sets the value too (a record dialog fills its fields
  // on open, with no event).
  function watchValue(input, then) {
    Object.defineProperty(input, 'value', {
      configurable: true,
      get() { return valueOf.get.call(this); },
      set(v) { valueOf.set.call(this, v); then(); },
    });
    input.addEventListener('input', then);
    input.addEventListener('change', then);
    if (input.form) input.form.addEventListener('reset', () => setTimeout(then, 0));
  }

  /* ----------------------------------------------------------- dates */

  const DAY = { year: 'numeric', month: 'short', day: 'numeric' };
  const HOUR = { hour: 'numeric', minute: '2-digit' };
  const say = (when, how) => { try { return new Intl.DateTimeFormat(lang, how).format(when); } catch (_e) { return ''; } };

  // The day and the time, each as its own piece: [day] or [time] or both.
  function words(input) {
    const v = valueOf.get.call(input);
    if (!v) return [];
    let when;
    if (input.type === 'time') {
      const [h, m] = v.split(':').map(Number);
      when = new Date(2000, 0, 1, h, m);
    } else {
      const [d, time] = v.split('T');
      const [y, mo, day] = d.split('-').map(Number);
      const [h, m] = (time || '0:0').split(':').map(Number);
      when = new Date(y, mo - 1, day, h, m);
    }
    if (Number.isNaN(when.getTime())) return [v];
    if (input.type === 'time') return [say(when, HOUR)];
    if (input.type === 'date') return [say(when, DAY)];
    return [say(when, DAY), say(when, HOUR)];
  }

  function pill(input) {
    if (input.dataset.pilled || input.closest(SKIP)) return;
    input.dataset.pilled = '1';
    // A day and a time are two pills side by side, as a calendar shows them.
    const wrap = make('span', input.type === 'datetime-local' ? 'date-pill is-split' : 'date-pill');
    const text = make('span', 'date-pill-text');
    const hour = input.type === 'datetime-local' ? make('span', 'date-pill-text') : null;
    input.before(wrap);
    wrap.append(text);
    if (hour) wrap.append(hour);
    wrap.append(input);
    let clear = null;
    if (!input.required) {
      clear = make('button', 'date-pill-clear', '×');
      clear.type = 'button';
      clear.tabIndex = -1;
      clear.setAttribute('aria-label', t('Clear'));
      clear.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        input.value = '';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
      });
      wrap.append(clear);
    }
    const draw = () => {
      const said = words(input);
      text.textContent = said[0] || t('Not set');
      if (hour) { hour.textContent = said[1] || ''; hour.hidden = !said[1]; }
      wrap.classList.toggle('is-empty', !said.length);
      wrap.classList.toggle('is-disabled', input.disabled);
    };
    watchValue(input, draw);
    // The system's own calendar (a Mac's or an iPad's), on a click anywhere on the pill.
    input.addEventListener('click', () => {
      if (input.disabled || input.readOnly) return;
      try { if (input.showPicker) input.showPicker(); } catch (_e) { /* already open, or not allowed */ }
    });
    draw();
  }

  /* --------------------------------------------------------- numbers */

  const whole = (input) => {
    const step = input.getAttribute('step');
    const min = input.getAttribute('min');
    return (!step || (step !== 'any' && Number(step) % 1 === 0)) && min !== null && Number(min) >= 0;
  };

  // A number in a table cell or a run of text, or one a page already gives
  // its own −/+, stays a plain field.
  const OWN_STEPS = 'td, .newdb-step, .newdb-temp';

  function stepper(input) {
    if (input.dataset.stepped || input.closest(SKIP) || input.closest(OWN_STEPS) || !whole(input)) return;
    input.dataset.stepped = '1';
    const wrap = make('span', 'stepper');
    input.before(wrap);
    const less = make('button', 'stepper-btn', '−');
    const more = make('button', 'stepper-btn', '+');
    less.type = more.type = 'button';
    less.tabIndex = more.tabIndex = -1;
    less.setAttribute('aria-label', t('One fewer'));
    more.setAttribute('aria-label', t('One more'));
    const buttons = make('span', 'stepper-btns');
    buttons.append(less, more);
    wrap.append(input, buttons);
    const step = (by) => {
      if (input.disabled || input.readOnly) return;
      const before = input.value;
      if (input.value === '') input.value = input.getAttribute('min') || '0';
      else if (by > 0) input.stepUp(); else input.stepDown();
      if (input.value !== before) {
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
      draw();
    };
    // Held down, it keeps counting: slowly, then faster.
    [[less, -1], [more, 1]].forEach(([button, by]) => {
      let timer = null;
      const stop = () => { clearTimeout(timer); timer = null; };
      button.addEventListener('pointerdown', (event) => {
        event.preventDefault();
        step(by);
        let wait = 380;
        const again = () => { step(by); wait = Math.max(50, wait * 0.8); timer = setTimeout(again, wait); };
        timer = setTimeout(again, wait);
      });
      ['pointerup', 'pointerleave', 'pointercancel'].forEach((name) => button.addEventListener(name, stop));
      button.addEventListener('click', (event) => { if (event.detail === 0) step(by); });   // from the keyboard
    });
    const draw = () => {
      const v = input.value === '' ? null : Number(input.value);
      const min = input.getAttribute('min');
      const max = input.getAttribute('max');
      less.disabled = input.disabled || (v !== null && min !== null && v <= Number(min));
      more.disabled = input.disabled || (v !== null && max !== null && v >= Number(max));
    };
    watchValue(input, draw);
    draw();
  }

  /* ----------------------------------------------------------- files */

  function shown(input) {
    if (input.hidden || /\bsr-only\b/.test(input.className)) return false;
    const style = getComputedStyle(input);
    return style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
  }

  function filePick(input) {
    if (input.dataset.picked || input.closest(SKIP) || !shown(input)) return;
    input.dataset.picked = '1';
    const wrap = make('span', 'file-pick');
    const button = make('button', 'btn btn-sm file-pick-btn', t('Choose a file…'));
    button.type = 'button';
    const name = make('span', 'file-pick-name');
    input.before(wrap);
    input.classList.add('sr-only');
    input.tabIndex = -1;
    wrap.append(button, name, input);
    button.addEventListener('click', () => { if (!input.disabled) input.click(); });
    const draw = () => {
      const files = Array.from(input.files || []);
      name.textContent = files.length > 1 ? t('%(n)s files', { n: files.length })
        : files.length ? files[0].name : t('No file chosen');
      name.title = files.map((f) => f.name).join('\n');
      wrap.classList.toggle('is-empty', !files.length);
      button.disabled = input.disabled;
    };
    watchValue(input, draw);
    // A file dropped on it, as on the browser's own.
    wrap.addEventListener('dragover', (event) => {
      if (!event.dataTransfer || !Array.from(event.dataTransfer.types || []).includes('Files')) return;
      event.preventDefault();
      wrap.classList.add('is-over');
    });
    wrap.addEventListener('dragleave', () => wrap.classList.remove('is-over'));
    wrap.addEventListener('drop', (event) => {
      wrap.classList.remove('is-over');
      if (!event.dataTransfer || !event.dataTransfer.files.length || input.disabled) return;
      event.preventDefault();
      const dropped = new DataTransfer();
      Array.from(event.dataTransfer.files).slice(0, input.multiple ? undefined : 1).forEach((f) => dropped.items.add(f));
      input.files = dropped.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    draw();
  }

  /* ------------------------------------------------------------ keys */

  const root = document.documentElement;
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Control' || event.key === 'Meta') root.classList.add('keys-shown');
  });
  const hide = () => root.classList.remove('keys-shown');
  document.addEventListener('keyup', (event) => { if (event.key === 'Control' || event.key === 'Meta') hide(); });
  window.addEventListener('blur', hide);

  // Pointed at or keyed to (:root.by-pointer): a dropdown clicked shows no
  // ring, one reached by the keyboard does. Browsers count any click on a
  // dropdown as :focus-visible, since it takes typed letters.
  document.addEventListener('pointerdown', () => root.classList.add('by-pointer'), true);
  document.addEventListener('keydown', (event) => {
    if (!['Shift', 'Control', 'Meta', 'Alt'].includes(event.key)) root.classList.remove('by-pointer');
  }, true);

  /* ----------------------------------------------------------- start */

  function rowList(box) {
    const rows = box.querySelector('[data-rows]');
    const add = box.querySelector('[data-row-add]');
    if (box.dataset.listed || !rows || !add) return;
    box.dataset.listed = '1';
    box.classList.add('row-list');
    add.hidden = true;
    const bar = make('div', 'rf-list-bar');
    const more = make('button', 'rf-list-btn', '+');
    const less = make('button', 'rf-list-btn', '−');
    more.type = less.type = 'button';
    more.setAttribute('aria-label', add.textContent.trim());
    less.setAttribute('aria-label', t('Remove the selected one'));
    bar.append(more, less);
    box.append(bar);
    let picked = null;
    const sync = () => {
      if (picked && picked.parentElement !== rows) picked = null;
      more.disabled = add.disabled;
      less.disabled = add.disabled || !rows.children.length;
    };
    rows.addEventListener('focusin', (e) => {
      const row = [...rows.children].find((r) => r.contains(e.target));
      if (!row || row === picked) return;
      if (picked) picked.classList.remove('is-picked');
      picked = row;
      row.classList.add('is-picked');
    });
    more.addEventListener('click', () => add.click());
    less.addEventListener('click', () => {
      const row = picked || rows.lastElementChild;
      if (!row) return;
      const next = row.nextElementSibling || row.previousElementSibling;
      row.remove();
      picked = null;
      sync();
      const field = next && next.querySelector('input, select');
      if (field) field.focus();
    });
    new MutationObserver(sync).observe(rows, { childList: true });
    new MutationObserver(sync).observe(add, { attributes: true, attributeFilter: ['disabled'] });
    sync();
  }

  function enhance(scope) {
    scope.querySelectorAll('[data-row-list]').forEach(rowList);
    scope.querySelectorAll('input[type="date"], input[type="datetime-local"], input[type="time"]').forEach(pill);
    scope.querySelectorAll('input[type="number"]').forEach(stepper);
    scope.querySelectorAll('input[type="file"]').forEach(filePick);
  }
  const start = () => {
    enhance(document);
    new MutationObserver((changes) => {
      changes.forEach((change) => change.addedNodes.forEach((node) => {
        if (node.nodeType !== 1) return;
        if (node.matches('input')) enhance(node.parentElement || node);
        else if (node.querySelector('input[type="date"], input[type="datetime-local"], input[type="time"], input[type="number"], input[type="file"]')) enhance(node);
      }));
    }).observe(document.body, { childList: true, subtree: true });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();

  window.BioControls = { enhance };
})();
