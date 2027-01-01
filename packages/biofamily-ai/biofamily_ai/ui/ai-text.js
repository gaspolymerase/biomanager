// A reply as paragraphs, lists, headings and tables: **bold**, *italic*,
// `code`, "- " and "1. " items, "## " headings, "| a | b |" rows (a "|---|"
// line under the first makes it the header; a column of numbers is set
// right). Escaped first, with the app's own escape.
// BioAiText.rich(text, esc) -> HTML. Shared by BioManager's AI panel and
// BioAnalyst's AI window (biofamily-ai); checked in Node by BioManager's
// tests/js/ai-text.check.mjs.
(function (root) {
  'use strict';

  function rich(text, esc) {
    var out = [], list = null, table = null;
    var NUMBER = /^[-+−]?[$€£¥]?\d[\d,.]*\s*(%|[a-zA-Zµ°]{1,3})?$/;
    function cells(row) {
      return row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(function (c) { return c.trim(); });
    }
    function flush() {
      if (list) { out.push('<' + list.tag + '>' + list.items.join('') + '</' + list.tag + '>'); list = null; }
      if (table) {
        var width = Math.max.apply(null, [table.head ? table.head.length : 0].concat(table.rows.map(function (r) { return r.length; })));
        var right = [];
        for (var i = 0; i < width; i++) {
          var filled = table.rows.map(function (r) { return r[i] || ''; }).filter(function (c) { return c && c !== '—' && c !== '-'; });
          right.push(filled.length > 0 && filled.every(function (c) { return NUMBER.test(c); }));
        }
        function cell(tag, c, i) { return '<' + tag + (right[i] ? ' class="ai-num"' : '') + '>' + c + '</' + tag + '>'; }
        var head = table.head ? '<thead><tr>' + table.head.map(function (c, i) { return cell('th', c, i); }).join('') + '</tr></thead>' : '';
        var body = table.rows.map(function (r) {
          return '<tr>' + r.map(function (c, i) { return cell('td', c, i); }).join('') + '</tr>';
        }).join('');
        out.push('<div class="ai-table"><table>' + head + '<tbody>' + body + '</tbody></table></div>');
        table = null;
      }
    }
    esc(text).split(/\n/).forEach(function (line) {
      var inline = line.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/(^|[^*\w])\*([^*\s](?:[^*]*[^*\s])?)\*(?![*\w])/g, '$1<em>$2</em>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');
      if (/^\s*\|.*\|\s*$/.test(inline)) {
        if (list) { flush(); }
        if (/^\s*\|(\s*:?-{2,}:?\s*\|)+\s*$/.test(inline)) {
          if (table && !table.head && table.rows.length === 1) { table.head = table.rows.pop(); }
          return;
        }
        if (!table) { table = { head: null, rows: [] }; }
        table.rows.push(cells(inline));
        return;
      }
      var item = /^\s*(?:([-*•])|\d+[.)])\s+(.*)$/.exec(inline);
      if (item) {
        var tag = item[1] ? 'ul' : 'ol';
        if (table || (list && list.tag !== tag)) { flush(); }
        if (!list) { list = { tag: tag, items: [] }; }
        list.items.push('<li>' + item[2] + '</li>');
        return;
      }
      flush();
      var heading = /^\s*#{1,6}\s+(.*)$/.exec(inline);
      if (heading) { out.push('<p class="ai-h">' + heading[1] + '</p>'); return; }
      if (inline.trim()) { out.push('<p>' + inline + '</p>'); }
    });
    flush();
    return out.join('');
  }
  var api = { rich: rich };
  if (typeof module === 'object' && module.exports) { module.exports = api; }
  if (root) { root.BioAiText = api; }
})(typeof window !== 'undefined' ? window : globalThis);
