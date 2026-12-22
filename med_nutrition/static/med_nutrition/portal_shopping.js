/*
 * Shopping list of the patient portal (#105): keeps in this device what the person marked.
 *
 * Optional: without this file the boxes still mark, only until the page closes. The marks are the codes of
 * the foods, by plan and number of days, in localStorage; nothing is sent to the server. A list not touched
 * for 60 days leaves the device.
 */
(function () {
  "use strict";

  var list = document.querySelector("[data-shopping]");
  if (!list) {
    return;
  }
  var PREFIX = "med_nutrition.shopping.";
  var KEEP = 60 * 24 * 60 * 60 * 1000;
  var key = PREFIX + list.dataset.shopping + "." + list.dataset.days;
  var boxes = Array.prototype.slice.call(list.querySelectorAll("input[type=checkbox]"));
  var note = list.querySelector("[data-shopping-note]");
  var clear = list.querySelector("[data-shopping-clear]");

  function read(name) {
    try {
      var saved = JSON.parse(window.localStorage.getItem(name));
      return saved && Array.isArray(saved.marked) ? saved : null;
    } catch (error) {
      return null;
    }
  }

  function save() {
    var marked = boxes.filter(function (box) { return box.checked; }).map(function (box) { return box.value; });
    clear.hidden = !marked.length;
    if (marked.length) {
      window.localStorage.setItem(key, JSON.stringify({ at: Date.now(), marked: marked }));
    } else {
      window.localStorage.removeItem(key);
    }
  }

  try {
    Object.keys(window.localStorage).forEach(function (name) {
      if (name.indexOf(PREFIX) !== 0) {
        return;
      }
      var saved = read(name);
      if (!saved || !(Date.now() - saved.at < KEEP)) {
        window.localStorage.removeItem(name);
      }
    });
    var saved = read(key);
    boxes.forEach(function (box) {
      box.checked = Boolean(saved) && saved.marked.indexOf(box.value) !== -1;
    });
    save();
  } catch (error) {
    return; // No storage in this browser (private window): the page works, and says nothing about keeping marks.
  }
  note.hidden = false;
  list.addEventListener("change", save);
  clear.addEventListener("click", function () {
    boxes.forEach(function (box) { box.checked = false; });
    save();
    boxes[0].focus();
  });
})();
