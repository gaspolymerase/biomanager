// Formulation block: what goes into a reaction or a batch, by mass. Pick
// each component from the lab's Chemicals database (its molecular weight,
// purity, density, CAS number and lot come with it), type what you weigh,
// and the moles follow. Or give a component's equivalents against the
// basis row and the mass to weigh follows; change the basis and those
// follow it. Each row also shows its share of the total mass, and a
// liquid's volume when its density is known.
//
// A by-product given off (the water of a condensation) is a row with a
// negative mass: its moles are still an amount, so shown positive, and the
// total is then the net, what the batch weighs (#170). "Make" scales every
// row to a new total. The Recipes library keeps formulations too, as
// {kind: 'formulation', ...} (app/lab_notebook.py _clean_recipe).
//
// In a page, Load from library and Save to library swap formulations with
// it, and the name box offers the library's as you type. A loaded one is a
// copy that remembers where it came from (`from`), so the block can say
// "Based on PET (changed)".
//
// data = {
//   kind: 'formulation' (in the library), name, notes, basis: 0,
//   from: { id, name, sig } (in a page, when loaded from or saved to the library),
//   components: [{ name, abbr, ref: '@chemicals 12', cas, lot, mw, purity, density,
//                  mass, unit: 'g', eq, given: 'mass'|'eq', done }],
// }
// `ref` is written as a record link, so the chemical's "Used in notebook
// pages" finds the page.

import { api, ask, debounce, escapeHtml, fmt, toNumber, tr } from '../util.js';
import { MASS_UNITS, showMass, unitOptions } from './units.js';

const WEIGH_UNITS = { kg: MASS_UNITS.kg, g: MASS_UNITS.g, mg: MASS_UNITS.mg, 'µg': MASS_UNITS['µg'] };

export function emptyComponent() {
  return { name: '', mw: '', mass: '', unit: 'g', eq: '', given: 'mass' };
}

export function defaultFormulation() {
  return { name: '', notes: '', basis: 0, components: [emptyComponent(), emptyComponent()] };
}

function normalize(data) {
  const d = { ...defaultFormulation(), ...(data || {}) };
  d.components = Array.isArray(d.components) ? d.components.map((c) => ({ ...emptyComponent(), ...c })) : [];
  const b = Number(d.basis);
  d.basis = Number.isInteger(b) && b >= 0 && b < d.components.length ? b : 0;
  return d;
}

// Amount of substance in the handiest unit: "12.5 mmol", "250 µmol".
export function showMol(mol) {
  if (!Number.isFinite(mol)) return '—';
  const a = Math.abs(mol);
  if (a >= 1) return `${fmt(mol, 4)} mol`;
  if (a >= 1e-3) return `${fmt(mol * 1e3, 4)} mmol`;
  if (a >= 1e-6) return `${fmt(mol * 1e6, 4)} µmol`;
  return `${fmt(mol * 1e9, 4)} nmol`;
}

// A number for an input box: no thousands separators or decimal commas,
// which the box would read back wrongly.
function plain(n, sig = 4) {
  return Number.isFinite(n) ? String(Number(n.toPrecision(sig))) : '';
}

function positive(v) {
  const n = toNumber(v);
  return Number.isFinite(n) && n > 0 ? n : NaN;
}

// The fraction of what is weighed that is the chemical itself.
function fraction(c) {
  const p = positive(c.purity);
  return Number.isFinite(p) && p <= 100 ? p / 100 : 1;
}

// Grams, moles and equivalents of every row: the basis row and rows given
// by mass from what was typed; rows given in equivalents from the basis.
// Grams and equivalents carry a by-product's minus sign, as typed; moles
// are an amount, never negative. `total` is the net (by-products taken
// off), `input` what goes in.
export function compute(data) {
  const rows = data.components.map((c, i) => {
    const mw = positive(c.mw);
    const isBasis = i === data.basis;
    const byEq = !isBasis && c.given === 'eq';
    const typed = toNumber(c.mass);
    const grams = !byEq && Number.isFinite(typed) ? typed * (WEIGH_UNITS[c.unit] ?? 1) : NaN;
    return { c, mw, isBasis, byEq, grams, mol: Math.abs(grams) * fraction(c) / mw, eq: NaN };
  });
  const basis = rows[data.basis];
  const basisMol = basis ? basis.mol : NaN;
  for (const r of rows) {
    if (r.isBasis) {
      r.eq = Number.isFinite(r.mol) ? 1 : NaN;
    } else if (r.byEq) {
      const eq = toNumber(r.c.eq);
      r.eq = eq;
      r.mol = Math.abs(eq) * basisMol;
      r.grams = Math.sign(eq) * r.mol * r.mw / fraction(r.c);
    } else {
      r.eq = basisMol > 0 ? Math.sign(r.grams) * r.mol / basisMol : NaN;
    }
    r.byProduct = r.grams < 0;
    const density = positive(r.c.density);
    r.mL = Number.isFinite(density) ? Math.abs(r.grams) / density : NaN;
  }
  const sum = (pick) => rows.reduce((n, r) => n + (Number.isFinite(r.grams) && pick(r) ? r.grams : 0), 0);
  const total = sum(() => true);
  const input = sum((r) => r.grams > 0);
  for (const r of rows) r.wt = total > 0 && Number.isFinite(r.grams) ? (r.grams / total) * 100 : NaN;
  return {
    rows, total, input, byProducts: input - total,
    liquids: rows.reduce((n, r) => n + (Number.isFinite(r.mL) && !r.byProduct ? r.mL : 0), 0),
  };
}

// Every amount times `factor`: the rows given by mass, the basis among
// them; rows in equivalents follow the basis by themselves.
export function scale(data, factor) {
  if (!(Number.isFinite(factor) && factor > 0)) return data;
  data.components.forEach((c, i) => {
    if (c.given === 'eq' && i !== data.basis) return;
    const m = toNumber(c.mass);
    if (Number.isFinite(m)) c.mass = plain(m * factor, 6);
  });
  return data;
}

const round = (n) => (Number.isFinite(n) ? Number(n.toPrecision(4)) : null);

// What makes two formulations the same whatever the batch size: the basis,
// and each row's name, MW and share of the net, or its equivalents. A short
// hash of them, kept in `from.sig` to tell whether a copy has changed.
export function signature(data) {
  const d = normalize(data);
  const { rows, total } = compute(d);
  const text = JSON.stringify([d.basis, rows.map((r) => [String(r.c.name || '').trim(), String(r.c.mw ?? '').trim(),
    r.byEq ? `eq ${round(r.eq)}` : total ? round(r.grams / total) : String(r.c.mass ?? '')])]);
  let h = 5381;
  for (let i = 0; i < text.length; i += 1) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

// A library formulation as a page's copy of it, and back.
export function fromLibrary(item) {
  const d = normalize({ ...item.data, name: item.data.name || item.name });
  delete d.kind;
  d.components.forEach((c) => { delete c.done; });
  d.from = { id: item.id, name: item.name, sig: signature(d) };
  return d;
}

export function forLibrary(data) {
  const { from, ...rest } = data;
  return { ...rest, kind: 'formulation', components: data.components.map(({ done, ...c }) => c) };
}

// "@chemicals 12" → the address that opens that record.
function recordUrl(ref) {
  const m = /^@(\w+)\s+(\d+)$/.exec(ref || '');
  return m ? `/notebook/open/${encodeURIComponent(m[1])}/${m[2]}` : '';
}

let uid = 0;

export function mountFormulation(host, ctx) {
  let data = normalize(ctx.data);
  const editable = ctx.editable;
  const group = `nb-basis-${++uid}`;
  const inLibrary = !!ctx.library;   // in the Recipes page: no ticks, no library buttons
  let makeUnit = null;    // the unit "Make" is given in, once the person picks one
  const commit = debounce(() => ctx.commit(JSON.parse(JSON.stringify(data))), 350);
  const root = document.createElement('div');
  root.className = inLibrary ? 'nb-recipe nb-formulation is-library' : 'nb-recipe nb-formulation';
  host.appendChild(root);

  // The library's formulations, fetched once (again after a save).
  let library = null;
  function formulations() {
    if (!library) {
      library = api('/notebook/api/recipes').then((res) => ({
        folders: res.folders || [], items: (res.recipes || []).filter((r) => r.data && r.data.kind === 'formulation'),
      }));
      library.catch(() => { library = null; });
    }
    return library;
  }

  function describe(r) {
    const n = (r.data.components || []).length;
    const { total } = compute(normalize(r.data));
    return [r.owner_name || r.owner, n === 1 ? tr('1 component') : tr('%(n)s components', { n }),
      total > 0 ? showMass(total) : ''].filter(Boolean).join(' · ');
  }

  // "Based on PET", and "(changed)" once rows or their shares differ.
  function fromLine() {
    if (!data.from || inLibrary) return '';
    const link = `<a href="/notebook/recipes?recipe=${encodeURIComponent(data.from.id)}" target="_blank" rel="noopener">${escapeHtml(data.from.name)}</a>`;
    return escapeHtml(tr('Based on %(name)s', { name: '\u0000' })).replace('\u0000', link)
      + (signature(data) !== data.from.sig ? ` <span class="nb-form-changed">${escapeHtml(tr('(changed)'))}</span>` : '');
  }

  // A formulation from the library in place of this one, asked first when
  // this one has anything in it.
  async function load(item) {
    closeMenu();
    const filled = data.components.some((c) => [c.name, c.mass, c.eq].some((v) => String(v ?? '').trim()));
    if (filled && !(await ask.confirm(tr('Replace this formulation with %(name)s?', { name: item.name }), { okLabel: tr('Replace') }))) return;
    data = fromLibrary(item);
    makeUnit = null;
    commit(); render();
  }

  async function save(button) {
    const name = String(await ask.prompt(tr('Save to the lab library as'), data.name || data.from?.name || '', { okLabel: tr('Save') }) || '').trim();
    if (!name) return;
    try {
      const res = await api('/notebook/api/recipes', { method: 'POST', body: { name, data: forLibrary({ ...data, name }) } });
      library = null;
      if (editable) {
        if (!data.name) data.name = name;
        data.from = { id: res.id, name, sig: signature(data) };
        commit(); render();
        button = root.querySelector('[data-act="save"]') || button;
      }
      button.textContent = tr('Saved ✓');
      setTimeout(() => { button.textContent = tr('Save to library'); }, 2000);
    } catch (e) { ask.alert(tr('Could not save: %(error)s', { error: e.message })); }
  }

  async function showLibrary() {
    const box = root.querySelector('.nb-recipe-library');
    box.hidden = false;
    box.innerHTML = `<p class="nb-muted">${escapeHtml(tr('Loading…'))}</p>`;
    try {
      const { folders, items } = await formulations();
      const row = (r) => `<button type="button" class="nb-lib-item" data-load="${escapeHtml(r.id)}"><b>${escapeHtml(r.name)}</b><small>${escapeHtml(describe(r))}</small></button>`;
      // As the Recipes page files them: each folder, then the rest.
      const parts = folders.map((f) => ({ label: f.name, items: items.filter((r) => r.folder_id === f.id) })).filter((part) => part.items.length);
      const filed = new Set(folders.map((f) => f.id));
      const loose = items.filter((r) => !filed.has(r.folder_id));
      if (loose.length) parts.push({ label: parts.length ? tr('Not in a folder') : tr('Saved by the lab'), items: loose });
      box.innerHTML = `<div class="nb-lib-head"><b>${escapeHtml(tr('Formulations in the library'))}</b><button type="button" class="nb-icon-btn" data-close-lib aria-label="${escapeHtml(tr('Close'))}">×</button></div>`
        + (parts.length ? parts.map((part) => `<div class="nb-lib-label">${escapeHtml(part.label)}</div>${part.items.map(row).join('')}`).join('')
          : `<p class="nb-muted">${escapeHtml(tr('None yet. Save this one with Save to library, or make one in Recipes: New recipe, By mass.'))}</p>`);
    } catch (e) {
      box.innerHTML = `<p class="nb-warn">${escapeHtml(tr('Could not load the library: %(error)s', { error: e.message }))}</p>`;
    }
  }

  function about(c) {
    const bits = [c.abbr, c.cas && tr('CAS %(cas)s', { cas: c.cas }), c.lot && tr('lot %(lot)s', { lot: c.lot }),
      positive(c.purity) < 100 && tr('%(n)s pure', { n: `${fmt(positive(c.purity))} %` }),
      positive(c.density) && `${fmt(positive(c.density))} g/mL`].filter(Boolean);
    const url = recordUrl(c.ref);
    const link = url ? `<a href="${url}" target="_blank" rel="noopener" title="${escapeHtml(tr('Open the record'))}">${escapeHtml(c.ref.replace(/^@\w+\s+/, '#'))}</a>` : '';
    return bits.length || link ? `<small class="nb-muted">${[link, ...bits.map(escapeHtml)].filter(Boolean).join(' · ')}</small>` : '';
  }

  // The unit "Make" shows the total in: the one picked, else kg from 1 kg up.
  function unitFor(total) {
    return makeUnit || (Math.abs(total) >= 1000 ? 'kg' : 'g');
  }

  function renderResults() {
    const { rows, total, input, byProducts, liquids } = compute(data);
    const from = root.querySelector('.nb-form-from');
    if (from) from.innerHTML = fromLine();
    root.querySelectorAll('tr[data-i]').forEach((row) => {
      const r = rows[Number(row.dataset.i)];
      if (!r) return;
      const mass = row.querySelector('input[data-c="mass"]');
      const eq = row.querySelector('input[data-c="eq"]');
      // The value worked out, shown in the box the person did not type in.
      if (r.byEq && mass && document.activeElement !== mass) {
        mass.value = plain(r.grams / (WEIGH_UNITS[r.c.unit] ?? 1));
      }
      if (!r.byEq && !r.isBasis && eq && document.activeElement !== eq) {
        eq.value = plain(r.eq, 3);
      }
      mass?.classList.toggle('is-computed', r.byEq);
      eq?.classList.toggle('is-computed', !r.byEq && !r.isBasis);
      const mol = row.querySelector('.nb-form-mol');
      // Moles need a MW only where equivalents do: a row given in them, and
      // the basis they count against. An additive or solvent weighed in
      // grams may have none.
      const needsMw = !Number.isFinite(r.mw) && (r.byEq || (r.isBasis && rows.some((x) => x.byEq)));
      mol.innerHTML = needsMw ? `<span class="nb-warn">${escapeHtml(tr('needs a molecular weight'))}</span>`
        : Number.isFinite(r.mol) ? `<b>${showMol(r.mol)}</b>${r.byProduct ? `<small>${escapeHtml(tr('by-product'))}</small>` : ''}${Number.isFinite(r.mL) ? `<small>≈ ${fmt(r.mL, 4)} mL</small>` : ''}` : '';
      row.querySelector('.nb-form-wt').textContent = Number.isFinite(r.wt) ? `${fmt(r.wt, 3)} %` : '';
    });
    const make = root.querySelector('input[data-make]');
    if (make && document.activeElement !== make) {
      make.value = total > 0 ? plain(total / WEIGH_UNITS[unitFor(total)], 6) : '';
      const unit = root.querySelector('select[data-make-unit]');
      if (unit) unit.value = unitFor(total);
    }
    const foot = root.querySelector('.nb-form-total');
    if (foot) {
      const basis = rows[data.basis];
      const missingBasis = rows.some((r) => r.byEq) && !(basis && basis.mol > 0);
      const liquid = liquids > 0 ? ` <span class="nb-muted">· ${escapeHtml(tr('liquids ≈ %(ml)s mL', { ml: fmt(liquids, 4) }))}</span>` : '';
      // With a by-product: the net, then what goes in and what comes off.
      const sum = byProducts > 0
        ? `${escapeHtml(tr('Net'))} <b>${showMass(total)}</b> <span class="nb-muted">· ${escapeHtml(tr('%(input)s in, %(off)s given off', { input: showMass(input), off: showMass(byProducts) }))}</span>`
        : `${escapeHtml(tr('Total'))} <b>${showMass(total)}</b>`;
      foot.innerHTML = (total > 0 ? sum + liquid : '')
        + (missingBasis ? ` <span class="nb-warn">${escapeHtml(tr('Weigh the basis row (and give its molecular weight) for the equivalents to have a mass.'))}</span>` : '');
    }
  }

  function render() {
    const dis = editable ? '' : ' disabled';
    const t = (text) => escapeHtml(tr(text));   // a word, translated and escaped for the markup
    root.innerHTML = `
      <div class="nb-recipe-head">
        <input class="nb-recipe-name" data-f="name" placeholder="${t('Formulation name, e.g. Batch P-03')}" value="${escapeHtml(data.name)}"${dis}>
        ${editable ? `<label class="nb-recipe-vol" title="${t('Scales every amount to make this much in all')}">${t('Make')}
          <input data-make inputmode="decimal" aria-label="${t('Total mass to make')}">
          <select data-make-unit>${unitOptions({ g: 1, kg: 1 }, 'g')}</select>
        </label>
        <span class="nb-seg nb-recipe-scale">${[0.5, 2, 10].map((f) => `<button type="button" data-scale="${f}">${f === 0.5 ? '½' : f}×</button>`).join('')}</span>` : ''}
      </div>
      <div class="nb-form-from"></div>
      <div class="nb-sheet-scroll"><table class="nb-recipe-table nb-form-table">
        <colgroup><col class="c-tick"><col class="c-name"><col class="c-mw"><col class="c-mass"><col class="c-mol"><col class="c-eq"><col class="c-wt">${editable ? '<col class="c-x">' : ''}</colgroup>
        <thead><tr><th class="nb-recipe-tick" title="${t('Tick as you weigh')}">✓</th><th>${t('Component')}</th><th>${t('MW (g/mol)')}</th><th title="${t('A by-product given off, such as water, is a negative mass.')}">${t('Mass')}</th><th>${t('Moles')}</th><th title="${t('Moles against the basis row, which is 1')}">${t('Equiv.')}</th><th>wt %</th>${editable ? '<th></th>' : ''}</tr></thead>
        <tbody>${data.components.map((c, i) => `
          <tr data-i="${i}">
            <td class="nb-recipe-tick"><input type="checkbox" data-c="done"${c.done ? ' checked' : ''} aria-label="${t('Weighed')}"></td>
            <td class="nb-form-name"><input data-c="name" value="${escapeHtml(c.name || '')}" placeholder="${editable ? t('Name, abbreviation or CAS') : ''}" autocomplete="off"${dis}>${about(c)}</td>
            <td><input data-c="mw" inputmode="decimal" value="${escapeHtml(c.mw ?? '')}" placeholder="${editable && (i === data.basis || c.given === 'eq') ? t('needed') : ''}"${dis}></td>
            <td class="nb-recipe-conc"><input data-c="mass" inputmode="decimal" value="${escapeHtml(c.given === 'eq' && i !== data.basis ? '' : c.mass ?? '')}"${dis}><select data-c="unit"${dis}>${unitOptions(WEIGH_UNITS, c.unit || 'g')}</select></td>
            <td class="nb-recipe-amount nb-form-mol"></td>
            <td><span class="nb-form-eq"><label class="nb-form-basis" title="${t('Basis: the others’ equivalents count against this one')}"><input type="radio" name="${group}" data-basis="${i}"${i === data.basis ? ' checked' : ''}${dis}></label>${i === data.basis
              ? `<span class="nb-form-one">1 <small>${t('basis')}</small></span>`
              : `<input data-c="eq" inputmode="decimal" value="${escapeHtml(c.given === 'eq' ? c.eq ?? '' : '')}"${dis}>`}</span></td>
            <td class="nb-form-wt"></td>
            ${editable ? `<td><button type="button" class="nb-icon-btn" data-remove="${i}" title="${t('Remove')}" aria-label="${t('Remove component')}">×</button></td>` : ''}
          </tr>`).join('')}
        </tbody>
      </table></div>
      <div class="nb-recipe-water nb-form-total"></div>
      <textarea class="nb-recipe-notes" data-f="notes" rows="2" placeholder="${t('Notes: order of addition, temperature, atmosphere')}"${dis}>${escapeHtml(data.notes || '')}</textarea>
      <div class="nb-recipe-actions">
        ${editable ? `<button type="button" class="nb-mini" data-act="add">${t('+ Component')}</button>` : ''}
        ${editable && !inLibrary ? `<button type="button" class="nb-mini" data-act="load">${t('Load from library')}</button>` : ''}
        ${inLibrary ? '' : `<button type="button" class="nb-mini" data-act="save">${t('Save to library')}</button><button type="button" class="nb-mini" data-act="untick">${t('Clear ticks')}</button>`}
      </div>
      ${inLibrary ? '' : '<div class="nb-recipe-library" hidden></div>'}`;
    renderResults();
  }

  // ---- picking a chemical from the lab's Chemicals database for a row, or
  // a formulation from the library for the name
  let menu = null;
  let found = [];
  let active = -1;
  let forRow = -1;
  let menuKind = 'chem';    // or 'library'

  // Scrolling the page leaves the menu behind, so it closes; scrolling its
  // own list does not.
  function onScroll(event) {
    if (!(menu && event.target instanceof Node && menu.contains(event.target))) closeMenu();
  }

  function closeMenu() {
    window.removeEventListener('scroll', onScroll, { capture: true });
    menu?.remove();
    menu = null;
    found = [];
    active = -1;
  }

  // Fixed under the box: the table scrolls sideways, which would clip it.
  function placeMenu(input) {
    const box = input.getBoundingClientRect();
    Object.assign(menu.style, { left: `${box.left}px`, top: `${box.bottom + 2}px`, width: `${Math.max(box.width, 320)}px` });
    root.appendChild(menu);
    window.addEventListener('scroll', onScroll, { capture: true });
  }

  function showLibraryMenu(input, items) {
    closeMenu();
    if (!items.length) return;
    menuKind = 'library';
    found = items;
    menu = document.createElement('div');
    menu.className = 'nb-chem-menu';
    menu.setAttribute('role', 'listbox');
    menu.innerHTML = items.map((r, k) => `<button type="button" role="option" data-pick="${k}">
        <b>${escapeHtml(r.name)}</b> <span>${escapeHtml(tr('from the library'))}</span><small>${escapeHtml(describe(r))}</small></button>`).join('');
    placeMenu(input);
  }

  function showMenu(input, res) {
    closeMenu();
    menuKind = 'chem';
    found = res.items || [];
    forRow = Number(input.closest('tr').dataset.i);
    if (!found.length && res.has_database) return;
    menu = document.createElement('div');
    menu.className = 'nb-chem-menu';
    menu.setAttribute('role', 'listbox');
    menu.innerHTML = found.map((c, k) => `<button type="button" role="option" data-pick="${k}">
        <b>${escapeHtml(c.name)}</b>${c.abbr ? ` <span>${escapeHtml(c.abbr)}</span>` : ''}
        <small>${[c.mw ? `${fmt(c.mw)} g/mol` : escapeHtml(tr('no MW')), c.cas && escapeHtml(tr('CAS %(cas)s', { cas: c.cas })), c.lot && escapeHtml(tr('lot %(lot)s', { lot: c.lot })),
          c.builtin ? escapeHtml(tr('built in')) : `${escapeHtml(c.database)} ${escapeHtml(c.ref.replace(/^@\w+\s+/, '#'))}`,
          c.available ? '' : escapeHtml(c.status)].filter(Boolean).join(' · ')}</small></button>`).join('')
      + (res.has_database ? '' : `<p class="nb-muted">${tr('Keep your chemicals in a %(link)s to pick them here with their molecular weight, CAS number and lot.', {
        link: `<a href="/inventory/new?preset=chemicals" target="_blank" rel="noopener">${escapeHtml(tr('Chemicals database'))}</a>` })}</p>`);
    placeMenu(input);
  }

  function highlight(k) {
    active = k;
    menu?.querySelectorAll('[data-pick]').forEach((b) => b.classList.toggle('is-active', Number(b.dataset.pick) === k));
  }

  function pick(k) {
    if (menuKind === 'library') {
      const item = found[k];
      closeMenu();
      if (item) load(item);
      return;
    }
    const chem = found[k];
    const c = data.components[forRow];
    closeMenu();
    if (!chem || !c) return;
    Object.assign(c, {
      name: chem.name, abbr: chem.abbr || '', ref: chem.ref || '', cas: chem.cas || '', lot: chem.lot || '',
      mw: chem.mw ? String(chem.mw) : c.mw, purity: chem.purity ? String(chem.purity) : '',
      density: chem.density ? String(chem.density) : '',
    });
    commit(); render();
    root.querySelector(`tr[data-i="${forRow}"] input[data-c="mass"]`)?.focus();
  }

  const search = debounce(async (input) => {
    const q = input.value.trim();
    if (!q) { closeMenu(); return; }
    try {
      const res = await api(`/notebook/api/chemicals?q=${encodeURIComponent(q)}`);
      if (document.activeElement === input && input.value.trim() === q) showMenu(input, res);
    } catch (_e) { closeMenu(); }
  }, 200);

  // The name typed: the library's formulations by that name, to load one.
  const suggest = debounce(async (input) => {
    const q = input.value.trim().toLowerCase();
    if (!q || inLibrary || !editable) { closeMenu(); return; }
    try {
      const { items } = await formulations();
      const hits = items.filter((r) => String(r.name).toLowerCase().includes(q)
        && !(data.from && String(data.from.id) === String(r.id))).slice(0, 6);
      if (document.activeElement === input && input.value.trim().toLowerCase() === q) showLibraryMenu(input, hits);
    } catch (_e) { closeMenu(); }
  }, 200);

  root.addEventListener('input', (event) => {
    const t = event.target;
    if (t.dataset.f) {
      data[t.dataset.f] = t.value;
      if (t.dataset.f === 'name') suggest(t);
    } else if (t.dataset.c && t.type !== 'checkbox' && t.type !== 'radio') {
      const i = Number(t.closest('tr').dataset.i);
      const c = data.components[i];
      c[t.dataset.c] = t.value;
      if (t.dataset.c === 'name') {
        // Typed over: no longer that record.
        ['ref', 'abbr', 'cas', 'lot', 'purity', 'density'].forEach((k) => { delete c[k]; });
        t.parentElement.querySelector('small')?.remove();
        search(t);
      } else if (t.dataset.c === 'mass' && i !== data.basis) {
        c.given = 'mass';
        delete c.eq;
      } else if (t.dataset.c === 'eq') {
        c.given = 'eq';
        delete c.mass;
      }
    } else return;
    commit();
    renderResults();
  });
  root.addEventListener('change', (event) => {
    const t = event.target;
    if (t.dataset.c === 'done') {
      data.components[Number(t.closest('tr').dataset.i)].done = t.checked;
      commit();
    } else if (t.dataset.basis !== undefined) {
      // The new basis is weighed: keep the mass it had, worked out or typed.
      const i = Number(t.dataset.basis);
      const r = compute(data).rows[i];
      const c = data.components[i];
      if (c.given === 'eq' && Number.isFinite(r.grams)) c.mass = plain(r.grams / (WEIGH_UNITS[c.unit] ?? 1), 6);
      c.given = 'mass';
      delete c.eq;
      data.basis = i;
      commit(); render();
    } else if (t.dataset.make !== undefined) {
      // A new total: every amount scaled to it.
      const total = compute(data).total;
      const want = toNumber(t.value) * WEIGH_UNITS[unitFor(total)];
      if (total > 0 && want > 0) { scale(data, want / total); commit(); render(); } else renderResults();
    } else if (t.dataset.makeUnit !== undefined) {
      makeUnit = t.value;
      renderResults();
    } else if (t.dataset.c === 'unit') {
      const i = Number(t.closest('tr').dataset.i);
      const c = data.components[i];
      const before = toNumber(c.mass);
      const from = WEIGH_UNITS[c.unit] ?? 1;
      c.unit = t.value;
      // The same mass in the new unit, when it was typed.
      if (Number.isFinite(before) && c.given !== 'eq') c.mass = plain(before * from / WEIGH_UNITS[c.unit], 6);
      commit(); render();
    }
  });
  root.addEventListener('keydown', (event) => {
    if (!menu || !(event.target.dataset.c === 'name' || event.target.dataset.f === 'name')) return;
    const count = found.length;
    if (event.key === 'ArrowDown' && count) { event.preventDefault(); highlight((active + 1) % count); }
    else if (event.key === 'ArrowUp' && count) { event.preventDefault(); highlight((active - 1 + count) % count); }
    else if (event.key === 'Enter' && active >= 0) { event.preventDefault(); pick(active); }
    else if (event.key === 'Escape') { event.preventDefault(); closeMenu(); }
  });
  root.addEventListener('focusout', (event) => {
    if (menu && !(event.relatedTarget && menu.contains(event.relatedTarget))) setTimeout(closeMenu, 150);
  });
  root.addEventListener('mousedown', (event) => {
    // Keep the name box's focus while a chemical is clicked.
    if (event.target.closest('[data-pick]')) event.preventDefault();
  });
  root.addEventListener('click', async (event) => {
    const t = event.target.closest('button');
    if (!t) return;
    if (t.dataset.pick !== undefined) {
      pick(Number(t.dataset.pick));
    } else if (t.dataset.act === 'load') {
      showLibrary();
    } else if (t.dataset.load !== undefined) {
      const item = (await formulations()).items.find((r) => String(r.id) === t.dataset.load);
      if (item) load(item);
    } else if (t.dataset.closeLib !== undefined) {
      root.querySelector('.nb-recipe-library').hidden = true;
    } else if (t.dataset.act === 'save') {
      save(t);
    } else if (t.dataset.scale) {
      scale(data, Number(t.dataset.scale));
      commit(); render();
    } else if (t.dataset.remove !== undefined) {
      const i = Number(t.dataset.remove);
      data.components.splice(i, 1);
      if (data.basis === i) data.basis = 0;
      else if (data.basis > i) data.basis -= 1;
      const b = data.components[data.basis];
      if (b && b.given === 'eq') { b.given = 'mass'; delete b.eq; }
      commit(); render();
    } else if (t.dataset.act === 'add') {
      data.components.push(emptyComponent());
      commit(); render();
      root.querySelector(`tr[data-i="${data.components.length - 1}"] input[data-c="name"]`)?.focus();
    } else if (t.dataset.act === 'untick') {
      data.components.forEach((c) => { delete c.done; });
      if (editable) commit();
      render();
    }
  });

  render();
  return {
    update(next) { closeMenu(); data = normalize(next); render(); },
    destroy() { closeMenu(); commit.flush(); },
  };
}
