// Photos and files that go with a message to the AI: the + button, dropped on
// the panel, or pasted. Each shows in the composer first (a photo as a
// picture, larger on a click), and goes with the words when they are sent.
// A photo is made a JPEG here, no longer than PHOTO_SIDE: this browser opens
// an iPhone's HEIC, which a server may not.
//
// Shared by BioManager's AI panel and BioAnalyst's AI window (biofamily-ai):
//   BioAiAttach.tray(o)          the files waiting in the composer, drawn in
//                                o.box; o: t, esc, icon(name) -> SVG, max
//                                (files), fileMax (bytes), error(text),
//                                changed() (after each change)
//     .add(files) .remove(key) .take() (the ready ones, emptied) .put(back)
//     .list() .busy() (one still being made ready) .draw()
//   BioAiAttach.dropZone(el, o)  files dragged over el: o.accepts() -> bool,
//                                o.over(on), o.drop(files)
//   BioAiAttach.preview(url, o)  a photo, large, over the page (o: t, esc)
//   BioAiAttach.photo(file), isPhoto(file), sizeText(bytes)
(function (root) {
  'use strict';

  var PHOTO_SIDE = 2000;                  // a photo's longer side, as it is sent (handwriting stays legible)
  var KEEP_AS_IS = 4 * 1024 * 1024;       // a PNG, GIF or WebP up to this, and no larger than PHOTO_SIDE, goes as it is

  function isPhoto(file) {
    return /^image\//.test(file.type || '') || /\.(heic|heif)$/i.test(file.name || '');
  }
  function sizeText(bytes) {
    return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(bytes / 1024)) + ' KB';
  }

  // A photo as it is sent: opened by this window's browser (an iPhone's HEIC
  // too), turned upright, no longer than PHOTO_SIDE, a JPEG; a small PNG, GIF
  // or WebP as it is. null when the browser can't open it: it goes as a file.
  function photo(file) {
    return new Promise(function (resolve) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        var w = img.naturalWidth, h = img.naturalHeight, scale = Math.min(1, PHOTO_SIDE / Math.max(w, h, 1));
        if (scale === 1 && file.size <= KEEP_AS_IS && /^image\/(png|gif|webp|jpeg)$/.test(file.type)) {
          URL.revokeObjectURL(url);
          resolve({ blob: file, name: file.name || 'image.png' });
          return;
        }
        var canvas = document.createElement('canvas');
        canvas.width = Math.round(w * scale);
        canvas.height = Math.round(h * scale);
        var g = canvas.getContext('2d');
        g.fillStyle = '#fff';                         // a transparent PNG's background, not black
        g.fillRect(0, 0, canvas.width, canvas.height);
        g.drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        canvas.toBlob(function (blob) {
          resolve(blob ? { blob: blob, name: (file.name || 'photo').replace(/\.[^.]*$/, '') + '.jpg' } : null);
        }, 'image/jpeg', 0.86);
      };
      img.onerror = function () { URL.revokeObjectURL(url); resolve(null); };
      img.src = url;
    });
  }

  function tray(o) {
    var t = o.t, esc = o.esc, icon = o.icon || function () { return ''; };
    var files = [];
    function changed() { if (o.changed) { o.changed(); } }
    function draw() {
      o.box.hidden = !files.length;
      o.box.innerHTML = files.map(function (f) {
        var remove = '<button type="button" class="ai-attach-x" data-remove="' + f.key + '" aria-label="' +
          esc(t('Remove %(name)s', { name: f.name })) + '">×</button>';
        if (!f.ready) {
          return '<div class="ai-attach-item ai-attach-wait" title="' + esc(f.name) + '"><span class="ai-attach-spin"></span>' + remove + '</div>';
        }
        if (f.image) {
          return '<div class="ai-attach-item"><button type="button" class="ai-attach-photo" data-preview="' + esc(f.url) +
            '" title="' + esc(f.name + ' · ' + sizeText(f.size)) + '"><img src="' + esc(f.url) + '" alt="' + esc(f.name) + '"></button>' + remove + '</div>';
        }
        return '<div class="ai-attach-item ai-attach-file" title="' + esc(f.name) + '">' + icon('file') +
          '<span class="ai-attach-name">' + esc(f.name) + '</span><span class="ai-attach-size">' + sizeText(f.size) + '</span>' + remove + '</div>';
      }).join('');
      changed();
    }
    function remove(key) {
      files = files.filter(function (f) {
        if (f.key === key && f.url) { URL.revokeObjectURL(f.url); }
        return f.key !== key;
      });
      draw();
    }
    function add(list) {
      Array.prototype.slice.call(list || []).forEach(function (file) {
        if (files.length >= o.max) {
          o.error(t('Attach at most %(n)s files to one message.', { n: o.max }));
          return;
        }
        var item = { key: Math.random().toString(36).slice(2), name: file.name || t('Pasted image'),
                     size: file.size, image: false, ready: false, blob: file, url: '' };
        files.push(item);
        (isPhoto(file) ? photo(file) : Promise.resolve(null)).then(function (made) {
          if (made) { item.blob = made.blob; item.name = made.name; item.image = true; item.size = made.blob.size; }
          if (item.size > o.fileMax) {
            o.error(t('%(name)s is over %(mb)s MB.', { name: item.name, mb: o.fileMax / 1048576 }));
            remove(item.key);
            return;
          }
          if (item.image) { item.url = URL.createObjectURL(item.blob); }
          item.ready = true;
          draw();
        });
        draw();
      });
    }
    o.box.addEventListener('click', function (e) {
      var x = e.target.closest('[data-remove]');
      if (x) { remove(x.dataset.remove); return; }
      var big = e.target.closest('[data-preview]');
      if (big) { preview(big.dataset.preview, o); }
    });
    return {
      add: add, remove: remove, draw: draw,
      list: function () { return files.slice(); },
      busy: function () { return files.some(function (f) { return !f.ready; }); },
      // The ready ones, as the message takes them; the composer is emptied.
      take: function () { var ready = files.filter(function (f) { return f.ready; }); files = []; draw(); return ready; },
      // Not sent: they go back in the composer, to try again.
      put: function (back) { files = (back || []).concat(files); draw(); }
    };
  }

  // Files dragged over el: it says it takes them, and a drop attaches them.
  function dropZone(el, o) {
    var depth = 0;
    function carriesFiles(e) {
      return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0;
    }
    function accepts() { return !o.accepts || o.accepts(); }
    el.addEventListener('dragenter', function (e) {
      if (!carriesFiles(e) || !accepts()) { return; }
      e.preventDefault();
      depth += 1;
      o.over(true);
    });
    el.addEventListener('dragover', function (e) {
      if (!carriesFiles(e) || !accepts()) { return; }
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
    });
    el.addEventListener('dragleave', function (e) {
      if (!carriesFiles(e)) { return; }
      depth = Math.max(0, depth - 1);
      if (!depth) { o.over(false); }
    });
    el.addEventListener('drop', function (e) {
      if (!carriesFiles(e)) { return; }
      e.preventDefault();
      depth = 0;
      o.over(false);
      if (accepts()) { o.drop(e.dataTransfer.files); }
    });
  }

  // A photo, large, over the page: a click or Escape closes it.
  function preview(url, o) {
    var box = document.createElement('div');
    box.className = 'ai-lightbox';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-label', o.t('Photo'));
    box.innerHTML = '<img src="' + o.esc(url) + '" alt=""><button type="button" class="ai-lightbox-x" aria-label="' + o.esc(o.t('Close')) + '">×</button>';
    function shut() { box.remove(); document.removeEventListener('keydown', key, true); }
    function key(e) { if (e.key === 'Escape') { e.stopPropagation(); shut(); } }
    box.addEventListener('click', shut);
    document.addEventListener('keydown', key, true);
    document.body.appendChild(box);
    box.querySelector('button').focus();
  }

  var api = { tray: tray, dropZone: dropZone, preview: preview, photo: photo, isPhoto: isPhoto, sizeText: sizeText,
              PHOTO_SIDE: PHOTO_SIDE };
  if (typeof module === 'object' && module.exports) { module.exports = api; }
  if (root) { root.BioAiAttach = api; }
})(typeof window !== 'undefined' ? window : globalThis);
