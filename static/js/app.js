(function () {
  "use strict";

  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // 1. Prevent duplicate submissions: disable the submit button after the first submit.
  document.querySelectorAll("form[data-once]").forEach(function (form) {
    form.addEventListener("submit", function () {
      if (form.dataset.submitted === "1") { return; }
      form.dataset.submitted = "1";
      form.querySelectorAll("button[type=submit]").forEach(function (b) { b.disabled = true; });
    });
  });

  // Reload bfcache-restored pages (e.g. mobile/browser Back button) so CSRF tokens & buttons are fresh.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) {
      window.location.reload();
    }
  });

  // 2. Language switch without losing entered form data: draft is kept in sessionStorage and restored.
  var DRAFT_PREFIX = "pf-draft:" + location.pathname;
  function saveDraft() {
    var form = document.querySelector("form[data-draft]");
    if (!form) { return; }
    var data = {};
    form.querySelectorAll("input, textarea, select").forEach(function (el) {
      if (!el.name || el.name === "csrfmiddlewaretoken" || el.type === "password" || el.type === "file") { return; }
      if (el.type === "radio" || el.type === "checkbox") { if (el.checked) { data[el.name] = el.value; } return; }
      data[el.name] = el.value;
    });
    sessionStorage.setItem(DRAFT_PREFIX, JSON.stringify(data));
  }
  function restoreDraft() {
    var form = document.querySelector("form[data-draft]");
    var raw = sessionStorage.getItem(DRAFT_PREFIX);
    if (!form || !raw) { return; }
    sessionStorage.removeItem(DRAFT_PREFIX);
    var data = JSON.parse(raw);
    form.querySelectorAll("input, textarea, select").forEach(function (el) {
      if (!(el.name in data) || el.name === "submission_key") { return; }
      if (el.type === "radio" || el.type === "checkbox") { el.checked = (el.value === data[el.name]); }
      else { el.value = data[el.name]; }
    });
    form.dispatchEvent(new Event("pf:restored"));
  }
  document.querySelectorAll("[data-lang-form]").forEach(function (f) {
    f.addEventListener("submit", saveDraft);
  });
  restoreDraft();

  // 3. Coupon book picker: tapping a book toggles it in the "books" box.
  var bookInput = document.querySelector("input[data-book-input]");
  var bookChips = document.querySelectorAll("[data-book-chip]");
  if (bookInput && bookChips.length) {
    var parseBooks = function (text) {
      var out = [];
      (text || "").replace(/[–—]/g, "-").split(/[,\s;]+/).forEach(function (tok) {
        var m = /^(\d+)(?:-(\d+))?$/.exec(tok);
        if (!m) { return; }
        var a = parseInt(m[1], 10), b = m[2] ? parseInt(m[2], 10) : a;
        for (var n = a; n <= b && out.length < 5000; n++) { out.push(n); }
      });
      return out;
    };
    var compactBooks = function (nums) {
      var parts = [], i = 0;
      while (i < nums.length) {
        var j = i;
        while (j + 1 < nums.length && nums[j + 1] === nums[j] + 1) { j++; }
        parts.push(i === j ? String(nums[i]) : nums[i] + "-" + nums[j]);
        i = j + 1;
      }
      return parts.join(", ");
    };
    var markBooks = function () {
      var picked = parseBooks(bookInput.value);
      bookChips.forEach(function (c) {
        c.classList.toggle("active", picked.indexOf(parseInt(c.dataset.bookChip, 10)) !== -1);
      });
    };
    bookChips.forEach(function (chip) {
      chip.addEventListener("click", function () {
        var picked = parseBooks(bookInput.value);
        var n = parseInt(chip.dataset.bookChip, 10), i = picked.indexOf(n);
        if (i === -1) { picked.push(n); } else { picked.splice(i, 1); }
        picked.sort(function (x, y) { return x - y; });
        bookInput.value = compactBooks(picked);
        markBooks();
      });
    });
    bookInput.addEventListener("input", markBooks);
    markBooks();
  }

  // 5. Reusable confirmation modal.
  var confirmModal = document.getElementById("confirmModal");
  if (confirmModal) {
    confirmModal.addEventListener("show.bs.modal", function (ev) {
      var d = ev.relatedTarget ? ev.relatedTarget.dataset : {};
      var form = confirmModal.querySelector("form");
      var submit = confirmModal.querySelector("[data-confirm-submit]");
      form.action = d.confirmAction || "";
      form.querySelector("input[name=next]").value = location.pathname + location.search;
      confirmModal.querySelector("[data-confirm-title]").textContent = d.confirmTitle || "";
      confirmModal.querySelector("[data-confirm-message]").textContent = d.confirmMessage || "";
      submit.textContent = d.confirmSubmit || submit.dataset.defaultLabel;
      submit.className = "btn btn-" + (d.confirmTone || "danger");
      form.dataset.submitted = "";
      form.querySelectorAll("button[type=submit]").forEach(function (b) { b.disabled = false; });
    });
  }

  // 6. "Reallocate first" modal.
  var reallocateModal = document.getElementById("reallocateModal");
  if (reallocateModal) {
    reallocateModal.addEventListener("show.bs.modal", function (ev) {
      var d = ev.relatedTarget ? ev.relatedTarget.dataset : {};
      reallocateModal.querySelectorAll("[data-modal-name]").forEach(function (el) { el.textContent = d.name || ""; });
      reallocateModal.querySelectorAll("[data-modal-range]").forEach(function (el) { el.textContent = d.range || ""; });
    });
  }

  // 7. iOS Theme Manager (light | dark | auto).
  function applyTheme(pref) {
    var dark = pref === "dark" || (pref === "auto" && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.dataset.themePref = pref;
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) { meta.setAttribute("content", dark ? "#08120e" : "#e9f3ee"); }
    document.querySelectorAll("[data-theme-set]").forEach(function (b) {
      b.classList.toggle("active", b.dataset.themeSet === pref);
    });
  }
  function setTheme(pref) {
    try { localStorage.setItem("pf-theme", pref); } catch (e) {}
    applyTheme(pref);
  }
  var initialPref = document.documentElement.dataset.themePref || "auto";
  applyTheme(initialPref);
  document.querySelectorAll("[data-theme-set]").forEach(function (btn) {
    btn.addEventListener("click", function () { setTheme(btn.dataset.themeSet); });
  });
  document.querySelectorAll("[data-theme-cycle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var isDark = document.documentElement.dataset.theme === "dark";
      setTheme(isDark ? "light" : "dark");
    });
  });
  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
      if ((document.documentElement.dataset.themePref || "auto") === "auto") { applyTheme("auto"); }
    });
  }

  // 8. Highlight current page in desktop navbar AND mobile bottom tab bar.
  (function markActiveNav() {
    var path = location.pathname;
    [".app-header .navbar-nav .nav-link", ".pf-tabbar .pf-tab[href]"].forEach(function (selector) {
      var links = document.querySelectorAll(selector);
      var best = null, bestLen = -1;
      links.forEach(function (a) {
        var href = a.getAttribute("href");
        if (!href || href.charAt(0) !== "/") { return; }
        var exact = href === path;
        var prefix = href.length > 1 && path.indexOf(href) === 0 && (href.slice(-1) === "/" || path.charAt(href.length) === "/");
        if ((exact || prefix) && href.length > bestLen) { best = a; bestLen = href.length; }
      });
      if (best) { best.classList.add("active"); best.setAttribute("aria-current", "page"); }
    });
  })();

  // 9. Header depth on scroll + time-aware hero greeting.
  var header = document.querySelector(".app-header");
  if (header) {
    var onScroll = function () { header.classList.toggle("is-scrolled", window.scrollY > 8); };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }
  var greetEl = document.querySelector("[data-greeting]");
  if (greetEl) {
    var hr = new Date().getHours();
    var gKey = hr < 12 ? "greetMorning" : (hr < 17 ? "greetAfternoon" : "greetEvening");
    if (greetEl.dataset[gKey]) { greetEl.textContent = greetEl.dataset[gKey]; }
  }

  // 10. Pointer-follow highlight on stat cards, amount spotlight, and hero.
  if (!reduceMotion && window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
    document.querySelectorAll(".stat-card, .pf-amount-card, .hero").forEach(function (el) {
      el.addEventListener("pointermove", function (ev) {
        var r = el.getBoundingClientRect();
        el.style.setProperty("--mx", (ev.clientX - r.left) + "px");
        el.style.setProperty("--my", (ev.clientY - r.top) + "px");
      });
      el.addEventListener("pointerleave", function () { el.style.removeProperty("--mx"); el.style.removeProperty("--my"); });
    });
  }

  // 11. Count-up for stat card numbers & animate circular SVG goal ring.
  if (!reduceMotion) {
    document.querySelectorAll(".stat-card .fs-4").forEach(function (el) {
      var text = el.textContent.trim();
      if (!/^\d[\d,]*$/.test(text)) { return; }
      var target = parseInt(text.replace(/,/g, ""), 10);
      if (!isFinite(target) || target < 2) { return; }
      var start = null, dur = 700;
      function step(ts) {
        if (start === null) { start = ts; }
        var p = Math.min((ts - start) / dur, 1), eased = 1 - Math.pow(1 - p, 3);
        el.textContent = p < 1 ? Math.round(target * eased).toLocaleString("en-IN") : text;
        if (p < 1) { requestAnimationFrame(step); }
      }
      requestAnimationFrame(step);
    });
    document.querySelectorAll("[data-amount-countup]").forEach(function (el) {
      var text = el.textContent.trim();
      var m = text.match(/^([^0-9]*)([\d,]+(?:\.\d+)?)$/);
      if (!m) { return; }
      var prefix = m[1], target = parseFloat(m[2].replace(/,/g, ""));
      if (!isFinite(target) || target <= 0) { return; }
      var hasDec = m[2].indexOf(".") !== -1;
      var start = null, dur = 800;
      function step(ts) {
        if (start === null) { start = ts; }
        var p = Math.min((ts - start) / dur, 1), eased = 1 - Math.pow(1 - p, 3);
        var val = target * eased;
        el.textContent = p < 1
          ? prefix + val.toLocaleString("en-IN", { minimumFractionDigits: hasDec ? 2 : 0, maximumFractionDigits: hasDec ? 2 : 0 })
          : text;
        if (p < 1) { requestAnimationFrame(step); }
      }
      requestAnimationFrame(step);
    });
  }
  document.querySelectorAll("[data-ring-wrap]").forEach(function (wrap) {
    var pct = Math.max(0, Math.min(100, parseFloat(wrap.dataset.percent || "0") || 0));
    var circle = wrap.querySelector("[data-ring-circle]");
    if (!circle) { return; }
    var circ = 2 * Math.PI * 50;
    circle.style.strokeDasharray = circ.toFixed(2);
    var offset = circ * (1 - pct / 100);
    if (reduceMotion) {
      circle.style.strokeDashoffset = offset.toFixed(2);
    } else {
      requestAnimationFrame(function () {
        requestAnimationFrame(function () { circle.style.strokeDashoffset = offset.toFixed(2); });
      });
    }
  });

  // 12. Collection form helpers: "Same as phone" + quick quantity chips + live total.
  var colForm = document.querySelector("form[data-unit-price]");
  if (colForm) {
    var phoneIn = colForm.querySelector("input[name=phone]");
    var waIn = colForm.querySelector("input[name=whatsapp]");
    var copyBtn = colForm.querySelector("[data-copy-phone]");
    if (copyBtn && phoneIn && waIn) {
      copyBtn.addEventListener("click", function () {
        waIn.value = phoneIn.value;
        waIn.focus();
      });
    }

    var qtyIn = colForm.querySelector("input[name=quantity]");
    var liveCount = colForm.querySelector("[data-live-count]");
    var liveTotal = colForm.querySelector("[data-live-total]");
    var unitPrice = parseFloat(colForm.dataset.unitPrice || "0");
    function syncQty() {
      var q = qtyIn ? (parseInt(qtyIn.value, 10) || 0) : 1;
      var safeQ = Math.max(0, q);
      if (liveCount) { liveCount.textContent = String(safeQ); }
      if (liveTotal && unitPrice > 0) {
        var amt = safeQ * unitPrice;
        liveTotal.textContent = "₹" + amt.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      }
    }
    // Coupon chips: tap available coupons to fill the "coupon numbers" field; quantity follows the selection.
    var couponIn = colForm.querySelector("input[name=coupon_numbers]");
    var couponChips = colForm.querySelectorAll("[data-coupon-chip]");
    function parseCoupons(text) {
      var out = [];
      (text || "").replace(/[–—]/g, "-").split(/[,\s;]+/).forEach(function (tok) {
        var m = /^(\d+)(?:-(\d+))?$/.exec(tok);
        if (!m) { return; }
        var a = parseInt(m[1], 10), b = m[2] ? parseInt(m[2], 10) : a;
        for (var n = a; n <= b && out.length < 500; n++) { out.push(n); }
      });
      return out;
    }
    function syncCoupons() {
      if (!couponIn) { return; }
      var picked = parseCoupons(couponIn.value);
      couponChips.forEach(function (c) {
        c.classList.toggle("active", picked.indexOf(parseInt(c.dataset.couponChip, 10)) !== -1);
      });
      if (picked.length && qtyIn) { qtyIn.value = picked.length; }
      if (qtyIn) { qtyIn.readOnly = picked.length > 0; }
    }
    if (couponIn) {
      couponIn.addEventListener("input", function () { syncCoupons(); syncQty(); });
      couponChips.forEach(function (c) {
        c.addEventListener("click", function () {
          var picked = parseCoupons(couponIn.value);
          var n = parseInt(c.dataset.couponChip, 10), i = picked.indexOf(n);
          if (i === -1) { picked.push(n); } else { picked.splice(i, 1); }
          picked.sort(function (x, y) { return x - y; });
          couponIn.value = picked.join(", ");
          syncCoupons(); syncQty();
        });
      });
      colForm.addEventListener("pf:restored", function () { syncCoupons(); syncQty(); });
      syncCoupons();
    }

    if (qtyIn) {
      qtyIn.addEventListener("input", syncQty);
      colForm.addEventListener("pf:restored", syncQty);
      syncQty();
    }
  }

  // 13. Celebration confetti burst on collection_done (plays once per URL per session).
  var confettiCanvas = document.querySelector("[data-confetti]");
  if (confettiCanvas && !reduceMotion) {
    var seenKey = "pf-celebrated:" + location.pathname;
    var alreadySeen = false;
    try { alreadySeen = sessionStorage.getItem(seenKey) === "1"; sessionStorage.setItem(seenKey, "1"); } catch (e) {}
    if (!alreadySeen) {
      (function launchConfetti() {
        var ctx = confettiCanvas.getContext("2d");
        if (!ctx) { return; }
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        var w = window.innerWidth, h = window.innerHeight;
        confettiCanvas.width = w * dpr; confettiCanvas.height = h * dpr;
        ctx.scale(dpr, dpr);
        var colors = ["#34c38f", "#12905f", "#0a84ff", "#ff9f0a", "#ffd60a", "#64d2ff"];
        var parts = [];
        for (var i = 0; i < 64; i++) {
          var angle = -Math.PI / 2 + (Math.random() - 0.5) * 1.45;
          var speed = 7 + Math.random() * 10;
          parts.push({
            x: w * 0.5 + (Math.random() - 0.5) * 80,
            y: Math.min(h * 0.35, 240),
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed,
            size: 5 + Math.random() * 5,
            rot: Math.random() * Math.PI * 2,
            vr: (Math.random() - 0.5) * 0.25,
            color: colors[i % colors.length],
            alpha: 1
          });
        }
        var t0 = null;
        function frame(ts) {
          if (!t0) { t0 = ts; }
          var elapsed = ts - t0;
          ctx.clearRect(0, 0, w, h);
          var alive = false;
          parts.forEach(function (p) {
            p.vy += 0.28; p.vx *= 0.99; p.x += p.vx; p.y += p.vy; p.rot += p.vr;
            if (elapsed > 1100) { p.alpha = Math.max(0, p.alpha - 0.035); }
            if (p.alpha > 0 && p.y < h + 40) {
              alive = true;
              ctx.save();
              ctx.globalAlpha = p.alpha;
              ctx.translate(p.x, p.y);
              ctx.rotate(p.rot);
              ctx.fillStyle = p.color;
              ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size * 0.55);
              ctx.restore();
            }
          });
          if (alive && elapsed < 2400) { requestAnimationFrame(frame); }
          else { ctx.clearRect(0, 0, w, h); }
        }
        requestAnimationFrame(frame);
      })();
    }
  }

  // 14. Auto-dismiss floating toasts gently + top navigation progress bar.
  document.querySelectorAll("[data-auto-dismiss]").forEach(function (el) {
    var ms = parseInt(el.dataset.autoDismiss, 10) || 5000;
    setTimeout(function () {
      if (window.bootstrap && window.bootstrap.Alert) {
        try { window.bootstrap.Alert.getOrCreateInstance(el).close(); } catch (e) {}
      }
    }, ms);
  });

  var navProgress = document.querySelector("[data-nav-progress]");
  if (navProgress) {
    document.addEventListener("click", function (ev) {
      var a = ev.target.closest && ev.target.closest("a[href]");
      if (!a) { return; }
      var href = a.getAttribute("href");
      if (!href || href.charAt(0) === "#" || a.target === "_blank" || ev.metaKey || ev.ctrlKey || ev.shiftKey) { return; }
      if (href.indexOf("tel:") === 0 || href.indexOf("mailto:") === 0 || a.hasAttribute("download")) { return; }
      if (href.indexOf("/reports/excel") !== -1 || href.indexOf("/reports/pdf") !== -1) { return; }
      navProgress.classList.add("is-loading");
    });
    window.addEventListener("pageshow", function () { navProgress.classList.remove("is-loading"); });
  }

  // 15. Waving ("parakkal") IUML flag simulation on the home hero.
  (function initWavingFlag() {
    var stage = document.querySelector("[data-flag-stage]");
    if (!stage) { return; }
    var img = stage.querySelector("[data-flag-src]");
    var canvas = stage.querySelector("[data-flag-canvas]");
    if (!img || !canvas || !canvas.getContext) { return; }

    function startFlag() {
      if (!img.naturalWidth || !img.naturalHeight) { return; }
      var W = 460;
      var H = Math.round(W * (img.naturalHeight / img.naturalWidth));
      var off = document.createElement("canvas");
      off.width = W; off.height = H;
      var octx = off.getContext("2d", { willReadFrequently: true });
      if (!octx) { return; }
      octx.drawImage(img, 0, 0, W, H);

      // Remove exterior white background via edge BFS so the white crescent & star stay solid.
      try {
        var imgData = octx.getImageData(0, 0, W, H);
        var d = imgData.data;
        var total = W * H;
        var visited = new Uint8Array(total);
        var queue = new Int32Array(total);
        var head = 0, tail = 0;

        function isWhiteBg(idx) {
          var p = idx * 4;
          var r = d[p], g = d[p + 1], b = d[p + 2];
          var max = Math.max(r, g, b), min = Math.min(r, g, b);
          return min > 212 && (max - min) < 28;
        }
        function push(x, y) {
          if (x < 0 || x >= W || y < 0 || y >= H) { return; }
          var idx = y * W + x;
          if (visited[idx]) { return; }
          visited[idx] = 1;
          if (isWhiteBg(idx)) { queue[tail++] = idx; }
        }
        for (var bx = 0; bx < W; bx++) { push(bx, 0); push(bx, H - 1); }
        for (var by = 0; by < H; by++) { push(0, by); push(W - 1, by); }

        while (head < tail) {
          var cur = queue[head++];
          d[cur * 4 + 3] = 0;
          var cx = cur % W, cy = (cur / W) | 0;
          push(cx + 1, cy); push(cx - 1, cy); push(cx, cy + 1); push(cx, cy - 1);
        }
        // Peel the light anti-aliased halo (white/green blend from the JPEG edge) so no
        // white outline survives, especially against the dark theme background.
        function touchesTransparent(i) {
          var px = i % W, py = (i / W) | 0;
          return (px === 0 || d[(i - 1) * 4 + 3] === 0) ||
                 (px === W - 1 || d[(i + 1) * 4 + 3] === 0) ||
                 (py === 0 || d[(i - W) * 4 + 3] === 0) ||
                 (py === H - 1 || d[(i + W) * 4 + 3] === 0);
        }
        // Flag green has a low red channel; a white/green blend halo has a high one.
        function edgeLum(i) {
          return d[i * 4];
        }
        for (var pass = 0; pass < 4; pass++) {
          var peel = [];
          for (var i = 0; i < total; i++) {
            if (d[i * 4 + 3] === 0) { continue; }
            if (touchesTransparent(i) && edgeLum(i) > 70) { peel.push(i); }
          }
          if (!peel.length) { break; }
          for (var k = 0; k < peel.length; k++) { d[peel[k] * 4 + 3] = 0; }
        }
        // Finally fade the remaining 1px edge so it blends smoothly.
        var fade = [];
        for (var j = 0; j < total; j++) {
          if (d[j * 4 + 3] !== 0 && touchesTransparent(j)) { fade.push(j); }
        }
        for (var f = 0; f < fade.length; f++) {
          var fp = fade[f] * 4;
          d[fp + 3] = Math.round(d[fp + 3] * 0.6);
        }
        octx.putImageData(imgData, 0, 0);
      } catch (e) { /* ignore if canvas read blocked */ }

      var padY = Math.round(H * 0.11);
      var hoistX = 12;
      canvas.width = W + hoistX + 6;
      canvas.height = H + padY * 2;
      var ctx = canvas.getContext("2d");
      if (!ctx) { return; }

      var maxAmp = H * 0.055;
      var active = true, rafId = 0, startTs = 0, lastDraw = 0;
      var TWO_PI = Math.PI * 2;

      // Cloth height offset at normalised position t (0 = hoist, 1 = fly) and time.
      // Slow, long traveling waves with a gentle secondary ripple look like real cloth.
      function clothDy(t, tSec, gust) {
        var env = Math.pow(t, 1.3);
        var main = Math.sin(t * TWO_PI * 2.1 - tSec * 4.0);
        var ripple = Math.sin(t * TWO_PI * 4.2 - tSec * 6.2 + 1.3) * 0.3;
        var sag = Math.sin(tSec * 0.7) * 0.12 * t;
        return (main + ripple + sag) * env * maxAmp * gust;
      }

      function render(ts) {
        if (!startTs) { startTs = ts; }
        if (!reduceMotion && lastDraw && ts - lastDraw < 32) {
          if (active && !document.hidden) { rafId = requestAnimationFrame(render); }
          else { rafId = 0; }
          return;
        }
        lastDraw = ts;
        var tSec = reduceMotion ? 0.8 : (ts - startTs) / 1000;
        var gust = reduceMotion ? 1 : (0.92 + 0.08 * Math.sin(tSec * 0.9) + 0.04 * Math.sin(tSec * 2.3));
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        // Sleek flagpole & finial on the hoist side.
        var poleGrad = ctx.createLinearGradient(hoistX - 5, 0, hoistX + 1, 0);
        poleGrad.addColorStop(0, "#7c8b83");
        poleGrad.addColorStop(0.5, "#eef6f2");
        poleGrad.addColorStop(1, "#5c6b63");
        ctx.fillStyle = poleGrad;
        ctx.beginPath();
        if (ctx.roundRect) { ctx.roundRect(hoistX - 4, padY - 8, 5, H + 26, 2.5); }
        else { ctx.rect(hoistX - 4, padY - 8, 5, H + 26); }
        ctx.fill();
        ctx.beginPath();
        ctx.arc(hoistX - 1.5, padY - 11, 4.5, 0, Math.PI * 2);
        ctx.fill();

        // Draw waving cloth in 4px strips. Steeper folds pull the cloth inward
        // (foreshortening) and tilt slightly, so it reads as fabric, not a sliding image.
        var sx = hoistX;
        for (var x = 0; x < W - 1; x += 4) {
          var t = x / W;
          var dy = clothDy(t, tSec, gust);
          var slope = (clothDy((x + 4) / W, tSec, gust) - dy) / 4;
          ctx.drawImage(off, x, 0, 4, H, sx, padY + dy, 4.6, H);
          sx += 4 / Math.sqrt(1 + slope * slope * 2.2);
        }

        // Soft shading from the fold slope: lit on one side of each crest, shaded on the other.
        ctx.save();
        ctx.globalCompositeOperation = "source-atop";
        var sheen = ctx.createLinearGradient(hoistX, 0, hoistX + W, 0);
        var stops = 24;
        for (var s = 0; s <= stops; s++) {
          var st = s / stops;
          var sl = (clothDy(Math.min(1, st + 0.01), tSec, gust) - clothDy(Math.max(0, st - 0.01), tSec, gust)) / (0.02 * W);
          var a = Math.min(0.28, Math.abs(sl) * 0.5) * Math.pow(st, 0.6);
          sheen.addColorStop(st, sl >= 0 ? "rgba(255,255,255," + (a * 0.6).toFixed(3) + ")" : "rgba(0,0,0," + a.toFixed(3) + ")");
        }
        ctx.fillStyle = sheen;
        ctx.fillRect(hoistX, 0, W + 4, canvas.height);
        ctx.restore();

        stage.classList.add("is-flag-ready");
        if (!reduceMotion && active && !document.hidden) {
          rafId = requestAnimationFrame(render);
        } else {
          rafId = 0;
        }
      }

      if (reduceMotion) {
        render(0);
        return;
      }

      if ("IntersectionObserver" in window) {
        var io = new IntersectionObserver(function (entries) {
          active = entries[0] && entries[0].isIntersecting;
          if (active && !rafId && !document.hidden) { rafId = requestAnimationFrame(render); }
          else if (!active && rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        }, { threshold: 0.05 });
        io.observe(stage);
      }
      document.addEventListener("visibilitychange", function () {
        if (document.hidden && rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        else if (!document.hidden && active && !rafId) { rafId = requestAnimationFrame(render); }
      });
      rafId = requestAnimationFrame(render);
    }

    if (img.complete && img.naturalWidth) { startFlag(); }
    else { img.addEventListener("load", startFlag, { once: true }); }
  })();

  // 16. Light haptic-style feedback on supporting phones.
  if (navigator.vibrate) {
    document.addEventListener("click", function (ev) {
      var b = ev.target.closest && ev.target.closest(".btn-success, .btn-danger, .dropdown-item, .pf-tab, [data-coupon-chip], [data-copy-phone]");
      if (b) { navigator.vibrate(8); }
    }, { passive: true });
  }

  // 17. Portal open dropdown menus to document.body so card overflow/containment/stacking never misplace or clip them.
  document.addEventListener("show.bs.dropdown", function (ev) {
    var toggle = ev.target;
    var dropdown = toggle && toggle.closest ? toggle.closest(".dropdown") : null;
    if (!dropdown) { return; }
    var menu = dropdown.querySelector(":scope > .dropdown-menu");
    if (!menu) { return; }
    toggle._pfMenu = menu;
    menu._pfParent = dropdown;
    menu._pfNext = menu.nextSibling;
    document.body.appendChild(menu);
  });
  document.addEventListener("hidden.bs.dropdown", function (ev) {
    var toggle = ev.target;
    var menu = toggle && toggle._pfMenu;
    if (!menu || !menu._pfParent) { return; }
    if (menu._pfNext && menu._pfNext.parentNode === menu._pfParent) {
      menu._pfParent.insertBefore(menu, menu._pfNext);
    } else {
      menu._pfParent.appendChild(menu);
    }
    delete toggle._pfMenu;
    delete menu._pfParent;
    delete menu._pfNext;
  });
})();
