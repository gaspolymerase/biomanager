/* The app's own form controls, over the browser's (loaded on every page):
 *
 *   input[type=date | datetime-local | time]  a grey pill that reads the
 *       date as people write it ("30 Dec 2026", "2026年12月30日") and opens
 *       the system's calendar on a click, rather than the browser's
 *       mm/dd/yyyy boxes. The input stays the field: it is laid over the
 *       pill, unseen, and is what the form sends.
 *   input[type=number] counting whole things (min 0 or more)  a short field
 *       with − and + beside it, held down to keep counting.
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

  function stepper(input) {
    if (input.dataset.stepped || input.closest(SKIP) || !whole(input)) return;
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

  function enhance(scope) {
    scope.querySelectorAll('input[type="date"], input[type="datetime-local"], input[type="time"]').forEach(pill);
    scope.querySelectorAll('input[type="number"]').forEach(stepper);
  }
  const start = () => {
    enhance(document);
    new MutationObserver((changes) => {
      changes.forEach((change) => change.addedNodes.forEach((node) => {
        if (node.nodeType !== 1) return;
        if (node.matches('input')) enhance(node.parentElement || node);
        else if (node.querySelector('input[type="date"], input[type="datetime-local"], input[type="time"], input[type="number"]')) enhance(node);
      }));
    }).observe(document.body, { childList: true, subtree: true });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();

  window.BioControls = { enhance };
})();
