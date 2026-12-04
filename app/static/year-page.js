/* Year in review (templates/year.html): draws the picture of the year on a
   canvas from the numbers the page hands it, and saves, copies or shares
   it. The picture is made here and goes nowhere by itself. Tiles on the
   page pick which numbers it shows, six at most. */
(function () {
  'use strict';
  const root = document.querySelector('[data-year]');
  const canvas = document.querySelector('[data-year-card]');
  const source = document.getElementById('year-page-data');
  if (!root || !canvas || !source) return;
  const card = JSON.parse(source.textContent);
  const shell = () => window.BiomanagerShell;
  const say = (text, kind) => { if (shell()) shell().toast(text, kind); };

  const MOST = 6;
  const W = canvas.width;
  const H = canvas.height;
  const EDGE = 80;
  const INK = '#10201E';
  const SOFT = '#3F4F4D';
  const MUTED = '#5F6E6C';
  const TEAL = '#0B8C7E';
  const family = getComputedStyle(document.body).fontFamily || 'system-ui, sans-serif';
  const number = (n) => Number(n).toLocaleString(card.locale);

  /* ---- which numbers are on the picture -------------------------------- */

  const tiles = [...root.querySelectorAll('[data-year-tiles] [data-key]')];
  let chosen = card.stats.slice(0, MOST).map((s) => s.key);
  function markTiles() {
    tiles.forEach((tile) => tile.setAttribute('aria-pressed', chosen.includes(tile.dataset.key) ? 'true' : 'false'));
  }
  tiles.forEach((tile) => tile.addEventListener('click', () => {
    const key = tile.dataset.key;
    if (chosen.includes(key)) chosen = chosen.filter((k) => k !== key);
    else if (chosen.length >= MOST) { say(t('Six at most. Take one off first.')); return; }
    else chosen.push(key);
    markTiles();
    draw();
  }));
  const labToggle = root.querySelector('[data-year-lab]');
  if (labToggle) labToggle.addEventListener('change', draw);

  /* ---- drawing --------------------------------------------------------- */

  const icon = new Image();
  icon.onload = draw;
  icon.src = card.icon;

  function font(ctx, weight, size) { ctx.font = `${weight} ${size}px ${family}`; }

  // Text at the largest size up to `size` that fits `width`.
  function fit(ctx, text, weight, size, width, least) {
    let px = size;
    font(ctx, weight, px);
    while (px > (least || 14) && ctx.measureText(text).width > width) { px -= 2; font(ctx, weight, px); }
    return px;
  }

  // A rounded rectangle's path; by hand where the canvas has no roundRect
  // (the Mac app's window on an older macOS).
  function rounded(ctx, x, y, w, h, r) {
    ctx.beginPath();
    if (ctx.roundRect) { ctx.roundRect(x, y, w, h, r); return; }
    const k = Math.min(r, w / 2, h / 2);
    ctx.moveTo(x + k, y);
    ctx.arcTo(x + w, y, x + w, y + h, k);
    ctx.arcTo(x + w, y + h, x, y + h, k);
    ctx.arcTo(x, y + h, x, y, k);
    ctx.arcTo(x, y, x + w, y, k);
    ctx.closePath();
  }

  function pane(ctx, x, y, w, h, r) {
    ctx.save();
    ctx.shadowColor = 'rgba(30, 45, 80, 0.14)';
    ctx.shadowBlur = 40;
    ctx.shadowOffsetY = 14;
    ctx.fillStyle = 'rgba(255, 255, 255, 0.72)';
    rounded(ctx, x, y, w, h, r);
    ctx.fill();
    ctx.restore();
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.95)';
    ctx.lineWidth = 2;
    rounded(ctx, x + 1, y + 1, w - 2, h - 2, r - 1);
    ctx.stroke();
  }

  function wash(ctx, x, y, r, colour) {
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, colour);
    g.addColorStop(1, 'rgba(255, 255, 255, 0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);
  }

  function draw() {
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, W, H);
    ctx.textBaseline = 'alphabetic';
    ctx.textAlign = 'left';

    // The wallpaper: the app's light washes on a pale ground.
    ctx.fillStyle = '#F2F6FA';
    ctx.fillRect(0, 0, W, H);
    wash(ctx, 60, 40, 760, 'rgba(94, 234, 212, 0.55)');
    wash(ctx, W - 40, 120, 700, 'rgba(167, 139, 250, 0.38)');
    wash(ctx, W - 80, H - 160, 760, 'rgba(253, 186, 116, 0.36)');
    wash(ctx, 80, H - 60, 620, 'rgba(125, 211, 252, 0.34)');

    // Whose year it is.
    const lab = card.lab && (!labToggle || labToggle.checked) ? card.lab : '';
    let y = 132;
    fit(ctx, card.title, 720, 52, W - 2 * EDGE);
    ctx.fillStyle = INK;
    ctx.fillText(card.title, EDGE, y);
    if (lab) {
      fit(ctx, lab, 520, 32, W - 2 * EDGE);
      ctx.fillStyle = MUTED;
      ctx.fillText(lab, EDGE, y + 50);
    }

    // The year in one number.
    const total = number(card.total.n);
    const size = fit(ctx, total, 780, 230, W - 2 * EDGE, 90);
    const grad = ctx.createLinearGradient(EDGE, 0, EDGE + ctx.measureText(total).width, 0);
    grad.addColorStop(0, '#0B8C7E');
    grad.addColorStop(1, '#22B8A0');
    ctx.fillStyle = grad;
    y = 240 + size * 0.78;
    ctx.fillText(total, EDGE - size * 0.03, y);
    fit(ctx, card.total.label, 640, 50, W - 2 * EDGE);
    ctx.fillStyle = INK;
    y += 72;
    ctx.fillText(card.total.label, EDGE, y);
    // How the year went, on one line: both facts when they fit, else the first.
    const facts = card.facts || [];
    if (facts.length) {
      let line = facts.join('  ·  ');
      font(ctx, 480, 24);
      if (ctx.measureText(line).width > W - 2 * EDGE) line = facts[0];
      fit(ctx, line, 480, 30, W - 2 * EDGE, 22);
      ctx.fillStyle = SOFT;
      ctx.fillText(line, EDGE, y + 50);
    }

    // The numbers picked, two to a row.
    const picked = card.stats.filter((s) => chosen.includes(s.key));
    const top = 600;
    const room = 410;
    if (picked.length) {
      const cols = picked.length === 1 ? 1 : 2;
      const rows = Math.ceil(picked.length / cols);
      const gap = 22;
      const h = Math.min(190, (room - (rows - 1) * gap) / rows);
      const w = (W - 2 * EDGE - (cols - 1) * gap) / cols;
      const start = top + (room - (rows * h + (rows - 1) * gap)) / 2;
      picked.forEach((s, i) => {
        const x = EDGE + (i % cols) * (w + gap);
        const ty = start + Math.floor(i / cols) * (h + gap);
        pane(ctx, x, ty, w, h, 34);
        const big = Math.min(72, h * 0.46);
        fit(ctx, number(s.n), 740, big, w - 56, 30);
        ctx.fillStyle = INK;
        ctx.fillText(number(s.n), x + 28, ty + h * 0.5 + 6);
        fit(ctx, s.label, 520, 28, w - 56, 18);
        ctx.fillStyle = MUTED;
        ctx.fillText(s.label, x + 28, ty + h * 0.5 + 46);
      });
    }

    // Month by month.
    const peak = Math.max(1, ...card.months);
    const chartTop = 1046;
    const chartH = 78;
    const slot = (W - 2 * EDGE) / 12;
    card.months.forEach((n, i) => {
      const bar = Math.max(n ? 8 : 4, (n / peak) * chartH);
      const x = EDGE + i * slot + 9;
      ctx.fillStyle = n === peak && n ? TEAL : n ? 'rgba(11, 140, 126, 0.42)' : 'rgba(16, 32, 30, 0.10)';
      rounded(ctx, x, chartTop + chartH - bar, slot - 18, bar, Math.min(10, bar / 2));
      ctx.fill();
      font(ctx, 520, 21);
      ctx.fillStyle = MUTED;
      ctx.textAlign = 'center';
      ctx.fillText(card.monthNames[i], x + (slot - 18) / 2, chartTop + chartH + 32);
      ctx.textAlign = 'left';
    });

    // Made with.
    const foot = 1262;
    if (icon.complete && icon.naturalWidth) ctx.drawImage(icon, EDGE - 8, foot - 62, 92, 92);
    font(ctx, 720, 36);
    ctx.fillStyle = INK;
    ctx.fillText('BioManager', EDGE + 96, foot - 12);
    const site = card.site;
    font(ctx, 660, 30);
    const pill = ctx.measureText(site).width + 52;
    fit(ctx, card.line, 480, 25, W - 2 * EDGE - 96 - pill - 24);
    ctx.fillStyle = MUTED;
    ctx.fillText(card.line, EDGE + 96, foot + 24);
    ctx.fillStyle = TEAL;
    rounded(ctx, W - EDGE - pill, foot - 44, pill, 60, 30);
    ctx.fill();
    font(ctx, 660, 30);
    ctx.fillStyle = '#FFFFFF';
    ctx.fillText(site, W - EDGE - pill + 26, foot - 4);
  }

  /* ---- saving and sharing ---------------------------------------------- */

  const blob = () => new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));

  root.querySelector('[data-year-save]').addEventListener('click', async () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await blob());
    a.download = card.file;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  });

  const copy = root.querySelector('[data-year-copy]');
  if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem) {
    copy.hidden = false;
    copy.addEventListener('click', async () => {
      try {
        // Safari wants the promise itself, inside the click.
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob() })]);
        say(t('Copied the picture.'), 'ok');
      } catch (_) {
        say(t('Could not copy here. Save the picture instead.'), 'danger');
      }
    });
  }

  const share = root.querySelector('[data-year-share]');
  const probe = (() => {
    try { return new File([new Blob()], card.file, { type: 'image/png' }); } catch (_) { return null; }
  })();
  if (probe && navigator.canShare && navigator.canShare({ files: [probe] })) {
    share.hidden = false;
    share.addEventListener('click', async () => {
      const file = new File([await blob()], card.file, { type: 'image/png' });
      try { await navigator.share({ files: [file], title: card.title }); } catch (_) { /* closed without sharing */ }
    });
  }

  markTiles();
  draw();
  // The app's own font may still be on its way: draw again once it is here.
  if (document.fonts && document.fonts.load) {
    Promise.all([document.fonts.load(`780 100px ${family}`), document.fonts.load(`520 30px ${family}`)])
      .then(draw, () => {});
  }
})();
