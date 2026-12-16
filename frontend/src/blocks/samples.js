// Samples block (GitHub #170): what an experiment made, stored as records
// in one of the lab's samples inventories. Each row is a Sample ID (left
// empty, the record is named after its type's prefix: T3), the sample's
// own name and its type; Store makes the records through the inventory's
// own save code (POST /notebook/api/pages/<id>/samples), the page as each
// one's source. A stored row keeps `stored.ref` ("@samples 12"), written in
// the page's Markdown, so the sample lists the page under "Used in
// notebook pages", and it is shown as a link from then on.
//
// data = {
//   inventory: 'samples',          the inventory's key
//   nameField: 'attr_description', where a row's name goes (or 'notes')
//   rows: [{ id, name, type, stored: { ref, number, name, url } }],
// }

import { api, escapeHtml, tr } from '../util.js';

export function emptyRow() {
  return { id: '', name: '', type: '' };
}

export function defaultSamples() {
  return { inventory: '', nameField: '', rows: [emptyRow(), emptyRow(), emptyRow()] };
}

function normalize(data) {
  const d = { ...defaultSamples(), ...(data || {}) };
  d.rows = Array.isArray(d.rows) ? d.rows.filter((r) => r && typeof r === 'object').map((r) => ({ ...emptyRow(), ...r })) : [];
  return d;
}

// Rows with something in them and no record yet: what Store sends, by index.
export function waiting(data) {
  return data.rows.map((r, i) => ({ r, i }))
    .filter(({ r }) => !r.stored && [r.id, r.name, r.type].some((v) => String(v ?? '').trim()))
    .map(({ r, i }) => ({ row: i, id: String(r.id || '').trim(), name: String(r.name || '').trim(), type: String(r.type || '').trim() }));
}

// The answer of a Store put on the rows: each one made keeps its record.
export function applyStored(data, made) {
  for (const m of made || []) {
    const r = data.rows[m.row];
    if (r) r.stored = { ref: m.ref, number: m.number, name: m.name, url: m.url };
  }
  return data;
}

// The lab's samples inventories, fetched once a page.
let inventories = null;
function sampleInventories() {
  if (!inventories) {
    inventories = api('/notebook/api/sample-inventories').then((res) => res.inventories || []);
    inventories.catch(() => { inventories = null; });
  }
  return inventories;
}

export function mountSamples(host, ctx) {
  let data = normalize(ctx.data);
  const editable = ctx.editable;
  const pageId = ctx.editor?.storage?.pageLink?.pageId;
  let list = [];            // the inventories, once fetched
  let errors = {};          // row index → why it wasn't stored, until the next Store
  let said = '';            // what the last Store did
  let busy = false;
  const commit = () => ctx.commit(JSON.parse(JSON.stringify(data)));
  const root = document.createElement('div');
  root.className = 'nb-recipe nb-samples';
  host.appendChild(root);

  const inventory = () => list.find((x) => x.key === data.inventory);

  function typeLabel(inv, name) {
    const t = inv && inv.types.find((x) => x.name === name);
    return t ? t.label : name;
  }

  // "Store 2 samples"; "Store samples", greyed, with none waiting.
  function storeLabel(left) {
    if (!left) return tr('Store samples');
    return left === 1 ? tr('Store 1 sample') : tr('Store %(n)s samples', { n: left });
  }

  function idPlaceholder(inv, r) {
    const t = inv && inv.types.find((x) => x.name === r.type);
    return t && t.prefix ? tr('Left empty: %(prefix)s…', { prefix: t.prefix }) : tr('Sample ID');
  }

  function render() {
    const t = (text) => escapeHtml(tr(text));   // a word, translated and escaped for the markup
    const dis = editable ? '' : ' disabled';
    const inv = inventory();
    const left = waiting(data).length;
    if (!list.length) {
      root.innerHTML = `<p class="nb-muted">${tr('Keep your samples in a %(link)s to store them from here, each linked back to this page.', {
        link: `<a href="/inventory/new?preset=samples" target="_blank" rel="noopener">${t('Samples database')}</a>` })}</p>`;
      return;
    }
    const typeCell = (r) => (inv && inv.types.length
      ? `<select data-c="type"${dis}><option value="">—</option>${inv.types.map((x) => `<option value="${escapeHtml(x.name)}"${x.name === r.type ? ' selected' : ''}>${escapeHtml(x.label)}</option>`).join('')}${
        r.type && !inv.types.some((x) => x.name === r.type) ? `<option value="${escapeHtml(r.type)}" selected>${escapeHtml(r.type)}</option>` : ''}</select>`
      : `<input data-c="type" value="${escapeHtml(r.type || '')}"${dis}>`);
    root.innerHTML = `
      <div class="nb-recipe-head">
        <label class="nb-recipe-vol">${t('Store in')}
          <select data-f="inventory"${dis}>${list.map((x) => `<option value="${escapeHtml(x.key)}"${x.key === data.inventory ? ' selected' : ''}>${escapeHtml(x.label)}</option>`).join('')}</select>
        </label>
        <label class="nb-recipe-vol" title="${t('Which column of the samples the name in this block goes in')}">${t('Name goes in')}
          <select data-f="nameField"${dis}>${(inv ? inv.fields : []).map((f) => `<option value="${escapeHtml(f.key)}"${f.key === data.nameField ? ' selected' : ''}>${escapeHtml(f.label)}</option>`).join('')}</select>
        </label>
      </div>
      <div class="nb-sheet-scroll"><table class="nb-recipe-table nb-samples-table">
        <colgroup><col class="c-id"><col class="c-name"><col class="c-type"><col class="c-state">${editable ? '<col class="c-x">' : ''}</colgroup>
        <thead><tr><th>${escapeHtml(inv ? inv.id_label : tr('Sample ID'))}</th><th>${t('Name')}</th><th>${t('Type')}</th><th></th>${editable ? '<th></th>' : ''}</tr></thead>
        <tbody>${data.rows.map((r, i) => (r.stored ? `
          <tr data-i="${i}" class="is-stored">
            <td><a href="${escapeHtml(r.stored.url || '#')}" target="_blank" rel="noopener">${escapeHtml(r.stored.name || `#${r.stored.number}`)}</a></td>
            <td>${escapeHtml(r.name || '')}</td>
            <td>${escapeHtml(typeLabel(inv, r.type))}</td>
            <td class="nb-samples-state"><span class="nb-samples-stored">${t('Stored')}</span></td>
            ${editable ? '<td></td>' : ''}
          </tr>` : `
          <tr data-i="${i}">
            <td><input data-c="id" value="${escapeHtml(r.id || '')}" placeholder="${escapeHtml(idPlaceholder(inv, r))}" autocomplete="off"${dis}></td>
            <td><input data-c="name" value="${escapeHtml(r.name || '')}" placeholder="${editable ? t('e.g. PET film, batch 3') : ''}"${dis}></td>
            <td>${typeCell(r)}</td>
            <td class="nb-samples-state">${errors[i] ? `<span class="nb-warn">${escapeHtml(errors[i])}</span>` : ''}</td>
            ${editable ? `<td><button type="button" class="nb-icon-btn" data-remove="${i}" title="${t('Remove')}" aria-label="${t('Remove sample')}">×</button></td>` : ''}
          </tr>`)).join('')}
        </tbody>
      </table></div>
      ${said ? `<p class="nb-samples-said">${said}</p>` : ''}
      <div class="nb-recipe-actions">
        ${editable ? `<button type="button" class="nb-mini" data-act="add">${t('+ Sample')}</button>
        <button type="button" class="nb-mini nb-samples-store" data-act="store"${left && !busy ? '' : ' disabled'}>${escapeHtml(storeLabel(left))}</button>` : ''}
      </div>`;
  }

  async function store() {
    const rows = waiting(data);
    if (!rows.length || busy) return;
    if (!pageId) { said = escapeHtml(tr('Save the page first, then store its samples.')); render(); return; }
    busy = true;
    render();
    try {
      const res = await api(`/notebook/api/pages/${encodeURIComponent(pageId)}/samples`, {
        method: 'POST', body: { inventory: data.inventory, name_field: data.nameField, rows: rows.map(({ row, ...r }) => r) },
      });
      // The answer counts the rows sent; put it back on the block's own.
      const made = (res.made || []).map((m) => ({ ...m, row: rows[m.row].row }));
      errors = {};
      (res.problems || []).forEach((p) => { errors[rows[p.row].row] = p.error; });
      applyStored(data, made);
      said = made.length ? escapeHtml(made.length === 1 ? tr('Stored 1 sample in %(inventory)s.', { inventory: res.inventory })
        : tr('Stored %(n)s samples in %(inventory)s.', { n: made.length, inventory: res.inventory })) : '';
      if (made.length) commit();
    } catch (e) {
      said = `<span class="nb-warn">${escapeHtml(tr('Could not store them: %(error)s', { error: e.message }))}</span>`;
    }
    busy = false;
    render();
  }

  root.addEventListener('input', (event) => {
    const t = event.target;
    if (!t.dataset.c || t.tagName === 'SELECT') return;
    const i = Number(t.closest('tr').dataset.i);
    data.rows[i][t.dataset.c] = t.value;
    delete errors[i];
    commit();
    const button = root.querySelector('[data-act="store"]');
    if (button) {
      const left = waiting(data).length;
      button.disabled = !left || busy;
      button.textContent = storeLabel(left);
    }
  });
  root.addEventListener('change', (event) => {
    const t = event.target;
    if (t.dataset.f === 'inventory') {
      data.inventory = t.value;
      data.nameField = inventory()?.fields[0]?.key || '';
    } else if (t.dataset.f === 'nameField') {
      data.nameField = t.value;
    } else if (t.dataset.c === 'type') {
      data.rows[Number(t.closest('tr').dataset.i)].type = t.value;
    } else return;
    commit();
    render();
  });
  root.addEventListener('click', (event) => {
    const t = event.target.closest('button');
    if (!t) return;
    if (t.dataset.act === 'add') {
      data.rows.push(emptyRow());
      commit(); render();
      root.querySelector(`tr[data-i="${data.rows.length - 1}"] input[data-c="id"]`)?.focus();
    } else if (t.dataset.remove !== undefined) {
      data.rows.splice(Number(t.dataset.remove), 1);
      errors = {};
      commit(); render();
    } else if (t.dataset.act === 'store') {
      store();
    }
  });

  root.innerHTML = `<p class="nb-muted">${escapeHtml(tr('Loading…'))}</p>`;
  sampleInventories().then((found) => {
    list = found;
    // The first inventory, and the column its name likeliest goes in, until one is picked.
    if (list.length && !inventory()) {
      data.inventory = list[0].key;
      data.nameField = list[0].fields[0]?.key || '';
      if (editable) commit();
    }
    render();
  }).catch((e) => {
    root.innerHTML = `<p class="nb-warn">${escapeHtml(tr('Could not load the samples databases: %(error)s', { error: e.message }))}</p>`;
  });

  return {
    update(next) { data = normalize(next); if (list.length) render(); },
    destroy() {},
  };
}
