/*
 * Meal plan editor (#34, #38): optional; every action also works without this file.
 *
 * - Live totals: when a quantity changes, the "Atualizar total" form is sent to the same URL with
 *   X-Requested-With; the answer is only the values that change ([data-live], each with its id),
 *   parsed with DOMParser (never innerHTML) and swapped in. The revision of the plan comes with them.
 * - Shortcuts, each with an equivalent button: "/" opens the search of the current meal,
 *   Ctrl+ArrowUp/ArrowDown move the item of the focused row, Ctrl+D duplicates the current meal.
 *   Enter in the search submits it natively.
 */
(function () {
  "use strict";

  var form = document.querySelector("[data-recalc-form]");

  function currentMeal() {
    var active = document.activeElement;
    return active && active.closest ? active.closest("[data-meal]") : null;
  }

  function refresh() {
    if (!form) {
      return;
    }
    var data = new FormData(form);
    data.set("action", "recalculate");
    document.querySelectorAll("[data-recalc]").forEach(function (input) {
      data.set(input.name, input.value);
    });
    fetch(window.location.href, {
      method: "POST",
      body: data,
      credentials: "same-origin",
      headers: { "X-Requested-With": "XMLHttpRequest" },
    })
      .then(function (response) {
        if (!response.ok) {
          throw new Error(String(response.status));
        }
        return response.text();
      })
      .then(function (text) {
        var parsed = new DOMParser().parseFromString(text, "text/html");
        parsed.querySelectorAll("[data-live][id]").forEach(function (fresh) {
          var current = document.getElementById(fresh.id);
          if (current) {
            current.replaceWith(document.importNode(fresh, true));
          }
        });
        var revision = parsed.querySelector("[data-plan-revision]");
        if (revision) {
          document.querySelectorAll('input[name="revision"]').forEach(function (input) {
            input.value = revision.getAttribute("data-plan-revision");
          });
        }
      })
      .catch(function () {
        // Without the live answer the page still has its "Atualizar total" button.
      });
  }

  document.querySelectorAll("[data-recalc]").forEach(function (input) {
    input.addEventListener("change", refresh);
  });

  document.addEventListener("keydown", function (event) {
    var target = event.target;
    var typing = target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT");
    if (event.key === "/" && !typing) {
      var meal = currentMeal() || document.querySelector("[data-meal]");
      var search = document.getElementById("plan-term");
      var open = meal ? meal.querySelector("[data-add-food]") : null;
      if (search || open) {
        event.preventDefault();
        if (search) {
          search.focus();
        } else {
          open.click();
        }
      }
      return;
    }
    if (!event.ctrlKey) {
      return;
    }
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      var row = target && target.closest ? target.closest("[data-item]") : null;
      var button = row ? row.querySelector('[data-shortcut="' + (event.key === "ArrowUp" ? "up" : "down") + '"]') : null;
      if (button) {
        event.preventDefault();
        button.click();
      }
    } else if (event.key === "d" || event.key === "D") {
      var current = currentMeal();
      var copy = current ? current.querySelector('[data-shortcut="copy-meal"]') : null;
      if (copy) {
        event.preventDefault();
        copy.click();
      }
    }
  });
})();
