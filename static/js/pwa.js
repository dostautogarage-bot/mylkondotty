(function () {
  "use strict";

  // 1. Register the service worker (needs HTTPS or localhost).
  var script = document.currentScript;
  var swUrl = script && script.dataset.swUrl;
  if ("serviceWorker" in navigator && swUrl) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register(swUrl, { scope: "/" }).catch(function () { /* not fatal */ });
    });
  }

  // 2. "Install app" button (Chrome / Edge / Android).
  var deferredPrompt = null;
  var buttons = document.querySelectorAll("[data-pwa-install]");
  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferredPrompt = e;
    buttons.forEach(function (b) { b.classList.remove("d-none"); });
  });
  buttons.forEach(function (b) {
    b.addEventListener("click", function () {
      if (!deferredPrompt) { return; }
      deferredPrompt.prompt();
      deferredPrompt.userChoice.finally(function () {
        deferredPrompt = null;
        buttons.forEach(function (x) { x.classList.add("d-none"); });
      });
    });
  });
  window.addEventListener("appinstalled", function () {
    buttons.forEach(function (x) { x.classList.add("d-none"); });
  });

  // 3. Offline banner.
  var banner = document.querySelector("[data-offline-banner]");
  function updateOnline() {
    if (banner) { banner.classList.toggle("d-none", navigator.onLine); }
  }
  window.addEventListener("online", updateOnline);
  window.addEventListener("offline", updateOnline);
  updateOnline();
})();
