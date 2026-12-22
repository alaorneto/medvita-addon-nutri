/*
 * What a form gives while it is being filled in (#104): optional, saving works the same without this file.
 *
 * <form method="post" data-live-form="region-a region-b"> is sent to its own address with action=preview
 * after a pause in the typing. The answer is HTML made by the server, with the code that saves the form: no
 * number is computed here. Each region named in the attribute is swapped by the one of the same id in the
 * answer, parsed with DOMParser (never innerHTML). A region holding the focus is left alone, so a checkbox
 * being used is not pulled from under the person.
 */
(function () {
  "use strict";

  var PAUSE = 400;

  function wire(form) {
    var ids = form.getAttribute("data-live-form").split(/\s+/).filter(Boolean);
    var timer = null;
    var running = null;

    function refresh() {
      if (running) {
        running.abort();
      }
      var current = new AbortController();
      running = current;
      var data = new FormData(form);
      data.delete("next");
      data.set("action", "preview");
      form.querySelectorAll('input[type="file"]').forEach(function (input) {
        data.delete(input.name);
      });
      fetch(window.location.href, {
        method: "POST",
        body: data,
        credentials: "same-origin",
        headers: { "X-Requested-With": "XMLHttpRequest" },
        signal: current.signal,
      })
        .then(function (response) {
          if (!response.ok) {
            throw new Error(String(response.status));
          }
          return response.text();
        })
        .then(function (text) {
          if (running !== current) {
            return;
          }
          var parsed = new DOMParser().parseFromString(text, "text/html");
          ids.forEach(function (id) {
            var fresh = parsed.getElementById(id);
            var shown = document.getElementById(id);
            if (fresh && shown && !shown.contains(document.activeElement)) {
              shown.replaceWith(document.importNode(fresh, true));
            }
          });
        })
        .catch(function () {
          // The page keeps the last values; saving computes them again.
        });
    }

    function later() {
      window.clearTimeout(timer);
      timer = window.setTimeout(refresh, PAUSE);
    }

    form.addEventListener("input", later);
    form.addEventListener("change", later);
  }

  document.querySelectorAll("form[data-live-form]").forEach(wire);
})();
