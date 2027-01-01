// A change the AI proposed, waiting for the person: each change, what the app
// said of it (✕ can't be applied, ⚠ a warning), and Approve, Ask for changes
// or Discard right there. Nothing is changed until they approve.
//
// Shared by BioManager's AI panel (its proposals) and BioAnalyst's AI window
// (a step waiting for review) (biofamily-ai):
//   BioAiProposal.render(card, ev, ctx)  fills card (a div) from ev:
//       id, status (pending, invalid, approved, discarded, superseded,
//       expired, sent_back, applying), summary, changes [{summary, ok,
//       errors, warnings}], errors, reason, review_url, will_change
//     ctx: t, esc; title(ev) (its heading; "Proposal #<id>"), cannot (the
//       words when it can't be applied as it is), review (the label of
//       review_url), chips(holder, refs) (the records it will change),
//       act(card, ev, what) (what: approve, revise, discard, reload),
//       approveLabel, reviseLabel, reloadLabel (optional), can(what) (optional:
//       false leaves that button out, e.g. a step review has no Discard)
//   BioAiProposal.supersede(card, t)      marks an older card replaced
//   BioAiProposal.isOpen(ev)              still waiting for the person
(function (root) {
  'use strict';

  function decided(t) {
    return { approved: t('Approved'), discarded: t('Discarded'), superseded: t('Replaced by a newer one'),
             expired: t('Expired'), sent_back: t('Sent back for changes'), applying: t('Being approved…') };
  }
  function words(x) {
    if (typeof x === 'string') { return x; }
    if (x && Array.isArray(x.errors)) { return x.errors.map(words).join(' '); }
    return (x && (x.message || x.error)) || JSON.stringify(x);
  }
  function isOpen(ev) { return ev.status === 'pending' || ev.status === 'invalid'; }

  function render(card, ev, ctx) {
    var t = ctx.t, esc = ctx.esc;
    card.className = 'ai-proposal';
    card.dataset.id = ev.id;
    card.bioCard = ev;
    card.dataset.status = ev.status || '';
    var open = isOpen(ev);
    var can = ctx.can || function () { return true; };
    var changes = (ev.changes || []).map(function (c) {
      var mark = !c.ok ? '✕' : ((c.warnings || []).length ? '⚠' : '•');
      return '<li data-ok="' + (c.ok ? '1' : '0') + '"><span class="ai-mark">' + mark + '</span>' + esc(c.summary || '') +
        (c.ok ? '' : (c.errors || []).slice(0, 2).map(function (e) { return '<span class="ai-err">' + esc(words(e)) + '</span>'; }).join('')) +
        ((c.warnings || []).length ? (c.warnings || []).slice(0, 2).map(function (w) { return '<span class="ai-warn">' + esc(words(w)) + '</span>'; }).join('') : '') +
        '</li>';
    }).join('');
    var bad = (ev.errors || []).length > 0;
    var state = decided(t)[ev.status];
    var title = ctx.title ? ctx.title(ev) : t('Proposal #%(id)s', { id: ev.id });
    card.innerHTML =
      '<h3>' + esc(title) + (state ? ' · <span class="ai-status-word">' + esc(state) + '</span>' : '') + '</h3>' +
      '<p>' + esc(ev.summary || '') + '</p>' +
      (changes ? '<ul class="ai-changes">' + changes + '</ul>' : '') +
      (bad && open && ctx.cannot ? '<p class="ai-warn">' + esc(ctx.cannot) + '</p>' : '') +
      (ev.status === 'sent_back' && ev.reason ? '<p class="ai-reason">' + esc(t('You asked: %(reason)s', { reason: ev.reason })) + '</p>' : '') +
      '<div class="ai-will"></div>' +
      '<p class="ai-card-msg" role="status"></p>' +
      (open ? '<div class="ai-card-actions">' +
        (bad || !can('approve') ? '' : '<button type="button" class="ai-send" data-do="approve">' + esc(ctx.approveLabel || t('Approve')) + '</button>') +
        (can('revise') ? '<button type="button" class="ai-ghost" data-do="revise">' + esc(ctx.reviseLabel || t('Ask for changes')) + '</button>' : '') +
        (can('discard') ? '<button type="button" class="ai-ghost" data-do="discard">' + esc(t('Discard')) + '</button>' : '') +
        (ev.review_url && ctx.review ? '<a class="ai-review" href="' + esc(ev.review_url) + '">' + esc(ctx.review) + '</a>' : '') +
        '</div>' : '') +
      (ev.status === 'approved' && ctx.reloadLabel !== '' ? '<div class="ai-card-actions"><button type="button" class="ai-ghost" data-do="reload">' +
        esc(ctx.reloadLabel || t('Reload the page to see it')) + '</button></div>' : '');
    var will = card.querySelector('.ai-will');
    if (open && (ev.will_change || []).length && ctx.chips) {
      var label = document.createElement('span');
      label.className = 'ai-will-label';
      label.textContent = t('Will change:');
      will.appendChild(label);
      ctx.chips(will, ev.will_change);
    }
    card.querySelectorAll('[data-do]').forEach(function (b) {
      b.addEventListener('click', function () { ctx.act(card, ev, b.dataset.do); });
    });
    return card;
  }

  function supersede(old, t) {
    if (!old || old.dataset.status === 'superseded') { return; }
    old.dataset.status = 'superseded';
    old.querySelectorAll('.ai-card-actions, .ai-will').forEach(function (n) { n.remove(); });
    var h = old.querySelector('h3');
    var word = h.querySelector('.ai-status-word');
    if (word) { word.textContent = t('Replaced by a newer one'); }
    else { h.insertAdjacentHTML('beforeend', ' · <span class="ai-status-word">' + escapeText(t('Replaced by a newer one')) + '</span>'); }
  }
  function escapeText(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  var api = { render: render, supersede: supersede, isOpen: isOpen, words: words, decided: decided };
  if (typeof module === 'object' && module.exports) { module.exports = api; }
  if (root) { root.BioAiProposal = api; }
})(typeof window !== 'undefined' ? window : globalThis);
