/* In-app dialogs in place of the browser's confirm(), prompt() and alert().
 *
 *   BioDialog.confirm('Delete V12?', { danger: true }).then((ok) => …)
 *   BioDialog.prompt('Name this version:', '').then((text) => …)   // null when cancelled
 *   BioDialog.prompt('Name', '', { checks: [{ name: 'lab', label: 'Share' }] })
 *     .then((answer) => …)   // { value, checks: { lab: true } }, or null
 *   BioDialog.prompt('Name', '', { choice: { options: [{ value: 'a', label: 'A' }, …], value: 'a' } })
 *     .then((answer) => …)   // { value, checks: {}, choice: 'a' }, or null
 *   BioDialog.prompt('Name', '', { icons: { choices: ['folder', 'dna'], value: 'dna' } })
 *     .then((answer) => …)   // { value, checks: {}, icon: 'dna' }, or null
 *     (the page loads static/icon-picker.css for the grid)
 *   BioDialog.alert('The picture could not be uploaded.')
 *
 * The browser's own dialogs look like the browser, not the app; they can't
 * say which button is the dangerous one; and embedded browsers (the
 * desktop app's web view, apps that open links in-app) often don't show
 * them at all: prompt() throws, confirm() answers "no" without asking, so
 * the button seems to do nothing. These are <dialog>s like the rest of the
 * app, and each call returns a promise.
 *
 * Loaded in <head> after actions.js, so every page script may use it.
 */
(function () {
  "use strict";

  var queue = Promise.resolve();

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function open(options) {
    // One at a time: a second question waits for the first to be answered.
    var run = queue.then(function () { return show(options); });
    queue = run.catch(function () {});
    return run;
  }

  function show(o) {
    return new Promise(function (resolve) {
      var dialog = el("dialog", "record-dialog record-dialog-narrow bio-dialog");
      dialog.setAttribute("aria-labelledby", "bio-dialog-title");
      var form = el("form");
      form.method = "dialog";
      var head = el("header", "record-dialog-head");
      var title = el("h3", null, o.title || (o.kind === "alert" ? "BioManager" : o.kind === "prompt" ? "" : t("Are you sure?")));
      title.id = "bio-dialog-title";
      head.appendChild(el("div")).appendChild(title);
      var body = el("div", "record-dialog-body bio-dialog-body");
      String(o.message || "").split(/\n{2,}/).forEach(function (para) {
        if (para.trim()) body.appendChild(el("p", "bio-dialog-text", para.trim()));
      });
      var input = null;
      if (o.kind === "prompt") {
        var label = el("label", "record-wide");
        input = el("input");
        input.name = "value";
        input.autocomplete = "off";
        input.value = o.value == null ? "" : String(o.value);
        if (o.placeholder) input.placeholder = o.placeholder;
        label.appendChild(input);
        body.appendChild(label);
      }
      // Ticks under a prompt ({ checks: [{ name, label, checked }] }): the
      // answer is then { value, checks: { name: true|false } }.
      var boxes = (o.kind === "prompt" && o.checks) || [];
      boxes.forEach(function (c) {
        var row = el("label", "record-wide bio-dialog-check");
        var box = el("input");
        box.type = "checkbox";
        box.name = c.name;
        box.checked = !!c.checked;
        row.appendChild(box);
        row.appendChild(el("span", null, c.label));
        if (c.hint) row.appendChild(el("small", "bio-dialog-hint", c.hint));
        body.appendChild(row);
      });
      // One of a few kinds under a prompt ({ choice: { label, options:
      // [{ value, label, hint }], value } }): the answer then carries `choice`.
      var choice = o.kind === "prompt" && o.choice && o.choice.options && o.choice.options.length ? o.choice : null;
      if (choice) {
        var kinds = el("fieldset", "record-wide bio-dialog-choice");
        if (choice.label) kinds.appendChild(el("legend", null, choice.label));
        choice.options.forEach(function (c, k) {
          var row = el("label", "bio-dialog-check");
          var radio = el("input");
          radio.type = "radio";
          radio.name = "bio-dialog-choice";
          radio.value = c.value;
          radio.checked = choice.value != null ? c.value === choice.value : k === 0;
          row.appendChild(radio);
          row.appendChild(el("span", null, c.label));
          if (c.hint) row.appendChild(el("small", "bio-dialog-hint", c.hint));
          kinds.appendChild(row);
        });
        body.appendChild(kinds);
      }
      // An icon to pick under a prompt ({ icons: { choices, value, label } }),
      // drawn as templates/_icon_picker.html draws one: the answer then
      // carries `icon`. With `emoji` (a list) and `uploadUrl`, it also offers
      // an emoji, the computer's own picker for any other, and an SVG of
      // one's own (a notebook topic's, app/topic_icons.py): "emoji:🧪",
      // "svg:uploads/…".
      var icons = o.kind === "prompt" && o.icons && o.icons.choices && o.icons.choices.length ? o.icons : null;
      if (icons) {
        var set = el("fieldset", "icon-picker record-wide");
        set.appendChild(el("legend", null, icons.label || t("Icon")));
        var chosen = icons.value || icons.choices[0];
        var iconNode = function (v) {
          if (v.indexOf("emoji:") === 0) return el("span", "icon-picker-emoji", v.slice(6));
          if (v.indexOf("svg:uploads/") === 0) {
            var img = el("img", "icon-picker-svg");
            img.src = "/static/" + v.slice(4);
            img.alt = "";
            return img;
          }
          var holder = el("span");
          holder.innerHTML = '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#' + v.replace(/[^a-z0-9-]/g, "") + '"></use></svg>';
          return holder.firstChild;
        };
        var choiceEl = function (v) {
          var choice = el("label", "icon-picker-choice");
          var name = v.indexOf("emoji:") === 0 ? v.slice(6) : v.indexOf("svg:") === 0 ? t("Your SVG") : v;
          choice.title = name;
          var radio = el("input");
          radio.type = "radio";
          radio.name = "bio-dialog-icon";
          radio.value = v;
          radio.setAttribute("aria-label", name);
          radio.checked = v === chosen;
          choice.appendChild(radio);
          choice.appendChild(iconNode(v));
          return choice;
        };
        var gridOf = function (values) {
          var g = el("div", "icon-picker-grid");
          values.forEach(function (v) { g.appendChild(choiceEl(v)); });
          return g;
        };
        if (!chosen || icons.choices.indexOf(chosen) < 0 && chosen.indexOf(":") < 0) chosen = icons.choices[0];
        var builtIn = gridOf(icons.choices);
        if (!icons.emoji && !icons.uploadUrl) {
          set.appendChild(builtIn);
        } else {
          // Emoji: a few for the bench, and any other from the computer's own picker.
          var emojiValues = (icons.emoji || []).map(function (e) { return "emoji:" + e; });
          if (chosen.indexOf("emoji:") === 0 && emojiValues.indexOf(chosen) < 0) emojiValues.unshift(chosen);
          var emojiGrid = gridOf(emojiValues);
          var emojiPane = el("div", "icon-picker-pane");
          var own = el("label", "icon-picker-own");
          own.appendChild(el("span", null, t("Any emoji")));
          var ownInput = el("input");
          ownInput.type = "text";
          ownInput.maxLength = 16;
          ownInput.placeholder = "🙂";
          ownInput.setAttribute("autocomplete", "off");
          own.appendChild(ownInput);
          ownInput.addEventListener("input", function () {
            var v = ownInput.value.trim();
            if (!v) return;
            var value = "emoji:" + v;
            var radio = Array.prototype.find.call(emojiGrid.querySelectorAll("input"), function (r) { return r.value === value; });
            if (!radio) {
              var c = choiceEl(value);
              emojiGrid.insertBefore(c, emojiGrid.firstChild);
              radio = c.querySelector("input");
            }
            radio.checked = true;
          });
          var mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
          emojiPane.appendChild(emojiGrid);
          emojiPane.appendChild(own);
          emojiPane.appendChild(el("small", "icon-picker-hint", mac ? t("Control-Command-Space opens the Mac's own emoji.") : t("Windows key + . opens the emoji panel (Control-Command-Space on a Mac).")));
          // An SVG of one's own: cleaned on the server, then one of the choices.
          var svgPane = el("div", "icon-picker-pane");
          var svgGrid = gridOf(chosen.indexOf("svg:") === 0 ? [chosen] : []);
          var file = el("input");
          file.type = "file";
          file.accept = ".svg,image/svg+xml";
          file.hidden = true;
          var pick = el("button", "btn btn-sm", t("Upload an SVG…"));
          pick.type = "button";
          var problem = el("small", "icon-picker-error");
          pick.addEventListener("click", function () { file.click(); });
          file.addEventListener("change", function () {
            if (!file.files.length) return;
            var body = new FormData();
            body.append("svg", file.files[0]);
            pick.disabled = true;
            fetch(icons.uploadUrl, { method: "POST", body: body, headers: { "X-Requested-With": "fetch" } })
              .then(function (r) { return r.json(); })
              .then(function (d) {
                if (!d.ok) { problem.textContent = d.error || t("That SVG couldn't be used."); return; }
                problem.textContent = "";
                var c = choiceEl(d.icon);
                svgGrid.appendChild(c);
                c.querySelector("input").checked = true;
              })
              .catch(function () { problem.textContent = t("That SVG couldn't be used."); })
              .then(function () { pick.disabled = false; file.value = ""; });
          });
          svgPane.appendChild(svgGrid);
          svgPane.appendChild(pick);
          svgPane.appendChild(file);
          svgPane.appendChild(el("small", "icon-picker-hint", t("A drawing in an .svg file, up to 100 KB. Scripts and links in it are taken out.")));
          svgPane.appendChild(problem);
          // Icons · Emoji · SVG, starting on the kind already chosen.
          var panes = [["icons", t("Icons"), builtIn], ["emoji", t("Emoji"), emojiPane], ["svg", "SVG", svgPane]];
          if (!icons.uploadUrl) panes.pop();
          var bar = el("div", "seg seg-sm icon-picker-tabs");
          bar.setAttribute("role", "group");
          bar.setAttribute("aria-label", icons.label || t("Icon"));
          var start = chosen.indexOf("emoji:") === 0 ? "emoji" : chosen.indexOf("svg:") === 0 ? "svg" : "icons";
          var showPane = function (key) {
            panes.forEach(function (p) {
              p[2].hidden = p[0] !== key;
              p[3].classList.toggle("is-active", p[0] === key);
              p[3].setAttribute("aria-pressed", String(p[0] === key));
            });
          };
          panes.forEach(function (p) {
            var b = el("button", "seg-item", p[1]);
            b.type = "button";
            b.addEventListener("click", function () { showPane(p[0]); });
            p.push(b);
            bar.appendChild(b);
          });
          set.appendChild(bar);
          panes.forEach(function (p) { set.appendChild(p[2]); });
          showPane(start);
        }
        body.appendChild(set);
      }
      var foot = el("footer", "record-dialog-foot");
      var cancel = null;
      if (o.kind !== "alert") {
        cancel = el("button", "btn", o.cancelLabel || t("Cancel"));
        cancel.type = "button";
        foot.appendChild(cancel);
      }
      var ok = el("button", "btn " + (o.danger ? "btn-danger" : "btn-primary"), o.okLabel || t("OK"));
      ok.type = "submit";
      foot.appendChild(ok);
      if (title.textContent) form.appendChild(head);
      form.appendChild(body);
      form.appendChild(foot);
      dialog.appendChild(form);
      document.body.appendChild(dialog);

      var before = document.activeElement;
      var done = false;
      function finish(answer) {
        if (done) return;
        done = true;
        // Taken out of the page once it has gone, not before: it leaves the
        // way it came (below), which takes a moment.
        if (dialog.open) {
          dialog.addEventListener("close", function () { dialog.remove(); }, { once: true });
          dialog.close();
        } else dialog.remove();
        if (before && typeof before.focus === "function" && document.contains(before)) {
          try { before.focus({ preventScroll: true }); } catch (_) {}
        }
        resolve(answer);
      }
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        if (o.kind === "prompt" && (boxes.length || icons || choice)) {
          var checks = {};
          boxes.forEach(function (c) { checks[c.name] = form.elements[c.name].checked; });
          var picked = form.querySelector('input[name="bio-dialog-icon"]:checked');
          var answer = { value: input.value, checks: checks };
          if (icons) answer.icon = picked ? picked.value : null;
          if (choice) {
            var kind = form.querySelector('input[name="bio-dialog-choice"]:checked');
            answer.choice = kind ? kind.value : null;
          }
          finish(answer);
        } else finish(o.kind === "prompt" ? input.value : true);
      });
      if (cancel) cancel.addEventListener("click", function () { finish(o.kind === "prompt" ? null : false); });
      // Esc, or the dialog closed some other way, is "Cancel".
      dialog.addEventListener("close", function () { finish(o.kind === "prompt" ? null : o.kind === "alert" ? undefined : false); });

      dialog.showModal();
      if (input) { input.focus(); input.select(); }
      else (o.danger && cancel ? cancel : ok).focus();
    });
  }

  window.BioDialog = {
    confirm: function (message, options) {
      var o = Object.assign({ kind: "confirm", message: message }, options || {});
      // "Delete reagent #7?" gets a "Delete" button, not "OK".
      var verb = /^(Delete|Remove|Revoke|Retire|Discard|Disable|Clear|End|Stop|Disconnect|Cancel this)\b/.exec(String(message || ""));
      if (!o.okLabel && o.danger && verb) o.okLabel = t(verb[1] === "Cancel this" ? "Cancel it" : verb[1]);
      // The same, for a question asked in Chinese ("删除 V12？" gets 删除).
      var zhVerb = /^(删除|移除|撤销|清空|清除|丢弃|停用|结束|停止|断开)/.exec(String(message || ""));
      if (!o.okLabel && o.danger && zhVerb) o.okLabel = zhVerb[1];
      return open(o);
    },
    prompt: function (message, value, options) {
      return open(Object.assign({ kind: "prompt", title: message, value: value }, options || {}));
    },
    alert: function (message, options) {
      return open(Object.assign({ kind: "alert", message: message }, options || {}));
    },
    // A question that deletes, removes or ends something gets a red button.
    looksDestructive: function (text) {
      return /\b(delete|remove|revoke|retire|sac|end now|discard|disable|clear|cancel this)\b/i.test(text || "") ||
        /删除|移除|吊销|处死|立即结束|丢弃|停用|清空|清除|取消这/.test(text || "");
    },
  };

  // ------------------------------------------------------------- leaving
  // A dialog leaves the way it came: one that rose fades down, a sheet from
  // the bottom edge goes back down, one from the right goes back right, and
  // the dimmed window lightens with it. The stylesheet plays the arrival
  // (dialog-rise, sheet-up, sheet-in-right in frontend/src/tailwind.css);
  // the leaving is played here, because a closed dialog is display: none at
  // once and CSS can't animate it out in WebKit.
  //
  // Every way a dialog closes comes through here: dialog.close() from any
  // page script, a <form method="dialog">, and Esc. Opened again while it
  // is still leaving, it turns round from where it is rather than finishing
  // first. Its "close" event, and so whatever waits for it, comes once it
  // has gone; its returnValue is set at once.
  (function () {
    var D = window.HTMLDialogElement;
    if (!D || !D.prototype.showModal || typeof Element.prototype.animate !== "function") return;
    var proto = D.prototype;
    var nativeClose = proto.close;
    var nativeShowModal = proto.showModal;
    var nativeShow = proto.show;
    var EASE = "cubic-bezier(0.32, 0.72, 0, 1)";
    var LEAVE = {
      "dialog-rise": { to: { opacity: 0, transform: "translateY(6px) scale(0.97)" }, ms: 180 },
      "sheet-up": { to: { transform: "translateY(100%)" }, ms: 260 },
      "sheet-in-right": { to: { transform: "translateX(104%)" }, ms: 260 },
    };
    var FADE = { to: { opacity: 0 }, ms: 150 };
    var leaving = new WeakMap();
    var typed = new WeakSet();   // dialogs typed in since they opened

    function reduced() {
      return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    }
    // The stylesheet's --motion-scale: 1, or more with Slow motion on the
    // /design page, which slows what scripts animate as it slows the CSS.
    function scale() {
      var s = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--motion-scale"));
      return s > 0 ? s : 1;
    }
    function ms(n) { return n * scale(); }
    // How long a spring's frames (one per sixtieth of a second) take.
    function lasts(values) { return ms(Math.max(1, values.length - 1) * 1000 / 60); }
    function modal(d) {
      try { return d.matches(":modal"); } catch (_) { return d.open; }
    }

    // `how` is given by a sheet let go mid-drag (below): its own frames,
    // from where the finger left it, and how dim the window still is.
    function leave(d, how) {
      if (leaving.has(d)) return;
      if (!d.open || !d.isConnected || !modal(d) || document.hidden) { nativeClose.call(d); return; }
      var state = { parts: [], byDrag: !!how };
      if (how) {
        state.parts.push(d.animate(how.frames, { duration: how.ms, easing: "linear", fill: "forwards" }));
      } else {
        var style = getComputedStyle(d);
        var came = (style.animationName || "").split(",")[0].trim();
        how = reduced() ? FADE : LEAVE[came] || FADE;
        // From where it is now, so a dialog closed while still arriving
        // doesn't jump back to its resting place first.
        var from = { opacity: style.opacity };
        if (how.to.transform) from.transform = style.transform;
        state.parts.push(d.animate([from, how.to], { duration: ms(how.ms), easing: EASE, fill: "forwards" }));
      }
      try {
        state.parts.push(d.animate([{ opacity: how.scrim == null ? 1 : how.scrim }, { opacity: 0 }],
          { duration: how.frames ? how.ms : ms(how.ms), easing: "ease-out", fill: "forwards", pseudoElement: "::backdrop" }));
      } catch (_) { /* no pseudo-element animations: the dimming goes at the end */ }
      leaving.set(d, state);
      d.setAttribute("data-leaving", "");
      state.parts[0].finished.then(function () {
        if (leaving.get(d) !== state) return;   // opened again, or caught, on the way out
        leaving.delete(d);
        d.removeAttribute("data-leaving");
        nativeClose.call(d);
        state.parts.forEach(function (a) { a.cancel(); });
      }, function () {});
    }

    // Opened while leaving: play the leaving backwards, from where it is.
    function stay(d) {
      var state = leaving.get(d);
      if (!state) return false;
      leaving.delete(d);
      d.removeAttribute("data-leaving");
      state.parts.forEach(function (a) {
        a.reverse();
        a.finished.then(function () { a.cancel(); }, function () {});
      });
      return true;
    }

    proto.close = function (value) {
      if (arguments.length && value !== undefined) this.returnValue = String(value);
      leave(this);
    };
    proto.showModal = function () {
      if (stay(this)) return undefined;
      typed.delete(this);
      return nativeShowModal.apply(this, arguments);
    };
    proto.show = function () {
      if (stay(this)) return undefined;
      return nativeShow.apply(this, arguments);
    };

    // ------------------------------------------------------------ dragging
    // On a phone a dialog is a sheet from the bottom edge, with a grabber at
    // its top, and the Databases sheet is one too: it follows the finger
    // down, 1:1 from where it was taken hold of, and resists being pulled
    // up past its place. Let go, it goes on to where the finger was heading
    // (Apple's projection of a flick) and either leaves, at the finger's
    // speed, or springs back. Caught again on its way out, it follows the
    // finger once more. Its form typed in since it opened, it asks first:
    // a pull at the top of a list closes a sheet as easily as a scroll.
    // A drag starts on the sheet's head, or on its content when that is
    // scrolled to the top and the finger moves down; on a field, never.

    // A spring as Apple describes one: response (seconds to get there) and
    // damping (1: no overshoot), set going at `velocity` (px/s). One value
    // per frame at 60 frames a second, ending on `to`.
    function spring(from, to, velocity, response, damping) {
      var w = 2 * Math.PI / response;
      var x = from - to;
      var v = velocity;
      var out = [from];
      for (var f = 0; f < 90; f += 1) {
        for (var i = 0; i < 10; i += 1) {
          v += (-w * w * x - 2 * damping * w * v) / 600;
          x += v / 600;
        }
        out.push(to + x);
        if (Math.abs(x) < 0.5 && Math.abs(v) < 20) break;
      }
      out[out.length - 1] = to;
      return out;
    }
    // Where a flick would come to rest (Apple's, scroll's deceleration).
    function projected(velocity) {
      return (velocity / 1000) * 0.998 / (1 - 0.998);
    }
    // Past its edge, less and less of the pull moves it.
    function rubberband(over, size) {
      return (over * size * 0.55) / (size + 0.55 * over);
    }
    function frames(values) {
      return values.map(function (y) { return { transform: "translateY(" + y + "px)" }; });
    }
    function scrimFrames(from) {
      return [{ opacity: from }, { opacity: 1 }];
    }

    var FIELD = "input, textarea, select, [contenteditable=''], [contenteditable='true'], [data-no-sheet-drag]";
    var HEAD = ".record-dialog-head, .phone-sheet-head";
    var drag = null;

    function asSheet(d) {
      if (!d || !d.open || !modal(d)) return false;
      var state = leaving.get(d);
      if (state && !state.byDrag) return false;
      var r = d.getBoundingClientRect();
      return r.top > 0 && r.bottom >= window.innerHeight - 2 && r.width >= window.innerWidth - 2;
    }
    function scrollerOf(node, d) {
      for (var n = node; n && n !== d; n = n.parentElement) {
        var oy = getComputedStyle(n).overflowY;
        if ((oy === "auto" || oy === "scroll") && n.scrollHeight > n.clientHeight + 1) return n;
      }
      return null;
    }
    function shownY(d) {
      var t = getComputedStyle(d).transform;
      if (!t || t === "none") return 0;
      try { return new DOMMatrixReadOnly(t).m42; } catch (_) { return 0; }
    }

    function press(d, target, x, y) {
      if (!asSheet(d) || (target.closest && target.closest(FIELD))) return;
      drag = { d: d, x0: x, y0: y, on: false, head: !!target.closest(HEAD), scroller: scrollerOf(target, d) };
    }
    // The first movement decides: down (or anywhere on the head) is the
    // sheet's; up, sideways, or down a list not at its top is a scroll's.
    function decide(x, y) {
      var dx = x - drag.x0, dy = y - drag.y0;
      if (Math.abs(dx) < 4 && Math.abs(dy) < 4) return null;
      if (Math.abs(dx) > Math.abs(dy)) return false;
      if (drag.head) return true;
      if (drag.scroller && drag.scroller.scrollTop > 0) return false;
      return dy > 0;
    }
    // From where the finger first touched, not where it was once the drag
    // was decided: what was under the finger stays under it.
    function begin(y) {
      var d = drag.d;
      var at = shownY(d);
      var state = leaving.get(d);
      if (state) {   // caught on its way out
        leaving.delete(d);
        d.removeAttribute("data-leaving");
        state.parts.forEach(function (a) { a.cancel(); });
      }
      // A spring back still under way, with its dimming: stopped where it is.
      d.getAnimations({ subtree: true }).forEach(function (a) { if (a.playState === "running") a.cancel(); });
      // The arrival can't fight the finger; the stylesheet's own returns
      // when the dialog closes.
      d.style.animation = "none";
      if (!d.hasAttribute("data-sheet-held")) {
        d.setAttribute("data-sheet-held", "");
        d.addEventListener("close", function () {
          d.removeAttribute("data-sheet-held");
          d.style.animation = "";
          d.style.transform = "";
          d.style.removeProperty("--sheet-drag");
        }, { once: true });
      }
      drag.on = true;
      drag.start = at;
      drag.size = d.getBoundingClientRect().height;
      drag.trail = [];
      move(y);
    }
    function move(y) {
      var offset = drag.start + (y - drag.y0);
      var shown = offset >= 0 ? offset : -rubberband(-offset, drag.size);
      drag.shown = shown;
      drag.d.style.transform = "translateY(" + shown + "px)";
      drag.d.style.setProperty("--sheet-drag", String(Math.max(0, Math.min(1, shown / drag.size))));
      var now = performance.now();
      drag.trail.push([now, shown]);
      while (drag.trail.length > 2 && now - drag.trail[0][0] > 100) drag.trail.shift();
    }
    function speed(g) {
      var t = g.trail;
      if (t.length < 2) return 0;
      var a = t[0], b = t[t.length - 1];
      if (performance.now() - b[0] > 80 || b[0] - a[0] < 10) return 0;   // held still before letting go
      return (b[1] - a[1]) / (b[0] - a[0]) * 1000;
    }
    function goBack(d, from, velocity, size) {
      var values = spring(from, 0, velocity, 0.3, 1);
      var length = lasts(values);
      d.style.transform = "";
      d.style.setProperty("--sheet-drag", "0");
      var parts = [d.animate(frames(values), { duration: length, easing: "linear" })];
      try {
        parts.push(d.animate(scrimFrames(1 - from / size), { duration: length, easing: "ease-out", pseudoElement: "::backdrop" }));
      } catch (_) {}
      return parts;
    }
    function goAway(d, from, velocity, size) {
      var values = spring(from, size, Math.max(velocity, 0), 0.3, 1);
      // Gone once it is off the screen: no need to watch it settle there.
      var end = values.findIndex(function (y) { return y >= size - 0.5; });
      if (end > 0) values = values.slice(0, end + 1);
      values[values.length - 1] = size;
      leave(d, { frames: frames(values), ms: lasts(values), scrim: 1 - from / size });
    }
    function letGo() {
      var g = drag;
      drag = null;
      if (!g || !g.on) return;
      var v = speed(g);
      var away = g.shown + projected(v) > g.size / 2;
      if (away && typed.has(g.d) && window.BioDialog) {
        var back = goBack(g.d, g.shown, v, g.size);
        window.BioDialog.confirm(t("Close without saving what you typed?"), { danger: true, okLabel: t("Close") })
          .then(function (ok) {
            if (!ok || !g.d.open) return;
            back.forEach(function (a) { a.cancel(); });
            goAway(g.d, 0, 0, g.size);
          });
        return;
      }
      if (away) goAway(g.d, g.shown, v, g.size);
      else goBack(g.d, g.shown, v, g.size);
    }

    document.addEventListener("input", function (event) {
      var d = event.target.closest && event.target.closest("dialog");
      if (d) typed.add(d);
    }, true);

    document.addEventListener("touchstart", function (event) {
      if (event.touches.length !== 1) { drag = null; return; }
      var target = event.target;
      var d = target.closest && target.closest("dialog");
      if (!d) return;
      var touch = event.touches[0];
      press(d, target, touch.clientX, touch.clientY);
    }, { passive: true });
    // Not passive: once the sheet has the finger, the page must not scroll.
    document.addEventListener("touchmove", function (event) {
      if (!drag) return;
      var touch = event.touches[0];
      if (!drag.on) {
        var mine = decide(touch.clientX, touch.clientY);
        if (mine === null) return;
        if (!mine) { drag = null; return; }
        begin(touch.clientY);
      } else move(touch.clientY);
      if (event.cancelable) event.preventDefault();
    }, { passive: false });
    document.addEventListener("touchend", function () { if (drag) letGo(); });
    document.addEventListener("touchcancel", function () { if (drag) letGo(); });

    // With a mouse (a narrow window), by the head only, as a title bar.
    document.addEventListener("pointerdown", function (event) {
      if (event.pointerType !== "mouse" || event.button !== 0) return;
      var target = event.target;
      if (!target.closest || !target.closest(HEAD) || target.closest("button, a")) return;
      var d = target.closest("dialog");
      press(d, target, event.clientX, event.clientY);
      if (!drag) return;
      var id = event.pointerId;
      try { target.setPointerCapture(id); } catch (_) {}
      function onMove(e) {
        if (e.pointerId !== id || !drag) return;
        if (!drag.on) {
          var mine = decide(e.clientX, e.clientY);
          if (mine === null) return;
          if (!mine) { stop(); drag = null; return; }
          begin(e.clientY);
        } else move(e.clientY);
      }
      function onUp(e) {
        if (e.pointerId !== id) return;
        stop();
        if (drag) letGo();
      }
      function stop() {
        target.removeEventListener("pointermove", onMove);
        target.removeEventListener("pointerup", onUp);
        target.removeEventListener("pointercancel", onUp);
      }
      target.addEventListener("pointermove", onMove);
      target.addEventListener("pointerup", onUp);
      target.addEventListener("pointercancel", onUp);
    });

    // The same physics for anything else let go by a finger (a toast swiped
    // away, static/shell.js), and for the check (tests/js/dialog-leaving.check.mjs).
    // Slow motion, from the /design page: every duration five times as
    // long, CSS and script alike, in this tab until it is turned off.
    var slowNow = false;
    try { slowNow = sessionStorage.getItem("bm-slow-motion") === "1"; } catch (_) { /* no storage: this page only */ }
    function slow(on) {
      if (arguments.length) {
        slowNow = !!on;
        try { if (on) sessionStorage.setItem("bm-slow-motion", "1"); else sessionStorage.removeItem("bm-slow-motion"); } catch (_) {}
      }
      if (slowNow) document.documentElement.style.setProperty("--motion-scale", "5");
      else document.documentElement.style.removeProperty("--motion-scale");
      return slowNow;
    }
    slow();

    window.BioMotion = { spring: spring, projected: projected, rubberband: rubberband, reduced: reduced,
                         ms: ms, lasts: lasts, slow: slow };

    // Esc: the browser closes the dialog after its "cancel" unless a page
    // script kept it open. Asked last, on the dialog itself, so a script's
    // own "keep it open" is seen first.
    document.addEventListener("cancel", function (event) {
      var d = event.target;
      if (!(d instanceof D)) return;
      d.addEventListener("cancel", function (e) {
        if (e.defaultPrevented || !d.open || !modal(d)) return;
        e.preventDefault();
        leave(d);
      }, { once: true });
    }, true);

    // <form method="dialog">: last in line (window, bubbling), so a page's
    // own submit handler, and data-confirm (static/shell.js), go first. The
    // button's value becomes the returnValue, as the browser would set it.
    window.addEventListener("submit", function (event) {
      if (event.defaultPrevented) return;
      var form = event.target;
      var button = event.submitter;
      var method = (button && button.getAttribute("formmethod")) || form.getAttribute("method") || "";
      if (method.toLowerCase() !== "dialog") return;
      var d = form.closest("dialog");
      if (!d || !d.open || !modal(d)) return;
      event.preventDefault();
      if (button && button.hasAttribute("value")) d.returnValue = button.value;
      leave(d);
    });
  })();

  // ------------------------------------------------------------ menus leaving
  // A menu in a <details> (a toolbar's ⋯, a column's menu, a popover) grew
  // out of its button; it goes back into it the same way, quicker, however
  // it is closed: its button again, a click outside, Esc, or a script's
  // `open = false`. Clicked open again on the way out, it turns round from
  // where it is. Its "toggle" comes once it has gone.
  (function () {
    var Details = window.HTMLDetailsElement;
    var desc = Details && Object.getOwnPropertyDescriptor(Details.prototype, "open");
    if (!desc || !desc.set || typeof Element.prototype.animate !== "function") return;
    var going = new WeakMap();

    // The surface that grew in (frontend/src/tailwind.css: menu-grow, pop-in).
    function surface(d) {
      for (var el = d.firstElementChild; el; el = el.nextElementSibling) {
        if (el.tagName !== "SUMMARY" && /menu-grow|pop-in/.test(getComputedStyle(el).animationName || "")) return el;
      }
      return null;
    }
    function shut(d) {
      if (going.has(d)) return;
      var s = d.open && d.isConnected && !document.hidden ? surface(d) : null;
      if (!s) { desc.set.call(d, false); return; }
      var style = getComputedStyle(s);
      var M = window.BioMotion;
      var still = M && M.reduced();
      var to = still ? { opacity: 0 }
        : /pop-in/.test(style.animationName) ? { opacity: 0, transform: "translateY(-4px) scale(0.98)" }
        : { opacity: 0, transform: "scale(0.95)" };
      // From where it is now, so one closed while still growing doesn't jump.
      var from = { opacity: style.opacity || "1" };
      if (to.transform) from.transform = style.transform || "none";
      // The glass goes as it came: its blur drains as it shrinks.
      var blur = style.backdropFilter || style.webkitBackdropFilter;
      if (to.transform && blur && blur !== "none") {
        from.backdropFilter = from.webkitBackdropFilter = blur;
        to.backdropFilter = to.webkitBackdropFilter = "none";
      }
      var a = s.animate([from, to], { duration: M ? M.ms(140) : 140, easing: "ease-in", fill: "forwards" });
      going.set(d, a);
      d.setAttribute("data-leaving", "");
      a.finished.then(function () {
        if (going.get(d) !== a) return;   // opened again on the way out
        going.delete(d);
        d.removeAttribute("data-leaving");
        desc.set.call(d, false);
        a.cancel();
      }, function () {});
    }
    function stay(d) {
      var a = going.get(d);
      if (!a) return false;
      going.delete(d);
      d.removeAttribute("data-leaving");
      a.reverse();
      a.finished.then(function () { a.cancel(); }, function () {});
      return true;
    }

    Object.defineProperty(Details.prototype, "open", {
      configurable: true,
      enumerable: desc.enumerable,
      get: desc.get,
      set: function (value) {
        if (value) { if (!stay(this)) desc.set.call(this, true); }
        else shut(this);
      },
    });

    // Its own button: the browser would shut it at once, or, on the way
    // out, open it as it goes.
    document.addEventListener("click", function (event) {
      var summary = event.target.closest && event.target.closest("summary");
      var d = summary && summary.parentElement;
      if (!d || d.tagName !== "DETAILS" || summary !== d.querySelector(":scope > summary") || event.defaultPrevented) return;
      if (going.has(d)) { event.preventDefault(); stay(d); }
      else if (d.open && surface(d)) { event.preventDefault(); shut(d); }
    }, true);
  })();
})();
