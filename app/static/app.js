/* Orca-Accessible-Wrapper - the app's JavaScript, loaded on every page.
 *
 * Four small jobs, all in service of screen-reader comfort:
 *
 * 1. FOCUS RETENTION. Every action is a form post followed by a fresh
 *    page load, and a fresh page normally dumps focus at the top - which
 *    means losing your place after every save. So: before any form
 *    submits, remember which control had focus; after the next page
 *    loads, put focus straight back on that control (or the nearest
 *    equivalent that still exists).
 *
 * 2. ANNOUNCEMENTS. The server renders the result message into the
 *    status live region, but screen readers only announce live-region
 *    CHANGES, not text that was already there at load. So the message is
 *    briefly cleared and re-inserted, which makes it announce reliably -
 *    without ever moving focus.
 *
 * 3. The building and slicing screens' once-a-second polls.
 *
 * 4. UPLOADS. A form with chosen files is sent from here, so that the
 *    page can say how far it is and offer Cancel. The next page then
 *    loads as it does after any other action.
 *
 * Everything works without JavaScript too; these are comfort layers.
 */

(function () {
  "use strict";

  /* ------------------------------------------------ focus retention */

  // Remember the focused control (by id) whenever a form submits.
  document.addEventListener("submit", function (e) {
    try {
      var active = document.activeElement;
      var id = active && active.id ? active.id : "";
      // A submit button disappears into the action; its form's first
      // field is a better place to come back to than the page top.
      if (active && active.type === "submit" && !id) {
        var field = e.target.querySelector("input, select, textarea");
        if (field && field.id) id = field.id;
      }
      sessionStorage.setItem("orca-accessible-wrapper-focus", id);
    } catch (err) { /* storage unavailable - focus simply stays at top */ }
  });

  // Restore it on the next page. When the control is gone or DISABLED
  // now (the Save button disables once everything is saved), stay in
  // the same NEIGHBOURHOOD - the nearest focusable control beside it,
  // in practice the Review link right next to Save - never the top of
  // the page (Edis, 2026-08-27: "it jumped all the way to the top").
  // Wherever focus lands, a copy of the result message is placed
  // directly AFTER it, so one arrow-down reads the result.
  // A page that names its own first control (autofocus - the slicer's
  // yes/no questions put Yes first, like the dialogs they stand in
  // for) keeps it: the retention must not park focus on the status
  // line instead, and nothing is echoed after the button - the
  // question is the page (Edis, 2026-09-21).
  var autoFirst = document.querySelector("[autofocus]");
  try {
    var wanted = sessionStorage.getItem("orca-accessible-wrapper-focus");
    if (autoFirst) {
      sessionStorage.removeItem("orca-accessible-wrapper-focus");
      if (typeof autoFirst.focus === "function") autoFirst.focus();
      wanted = "";
    }
    if (wanted) {
      sessionStorage.removeItem("orca-accessible-wrapper-focus");
      var el = document.getElementById(wanted);

      var echoAfter = function (target) {
        var statusEl = document.getElementById("status");
        var msgText = statusEl && statusEl.getAttribute("data-msg");
        if (msgText) {
          var echo = document.createElement("p");
          echo.className = "inline-status";
          echo.textContent = "Result: " + msgText;
          target.insertAdjacentElement("afterend", echo);
        }
      };

      if (el && !el.disabled && typeof el.focus === "function") {
        el.focus();
        echoAfter(el);
      } else {
        var near = null;
        if (el && el.closest) {
          // Prefer the bottom bar (where Save lives), then any
          // surrounding form or section, for a nearby control that
          // still works. Hidden inputs are not landing spots.
          var area = el.closest(".bottom-bar") ||
                     el.closest("form, section, main");
          if (area) {
            near = area.querySelector(
              "a[href], button:not([disabled]), " +
              "input:not([disabled]):not([type=hidden]), select");
          }
        }
        if (!near) near = document.getElementById("nav-review");
        if (near && typeof near.focus === "function") {
          near.focus();
          echoAfter(near);
        } else {
          var fallback = document.getElementById("status");
          if (fallback && fallback.getAttribute("data-msg")) {
            fallback.focus();
          }
        }
      }
    }
  } catch (err) { /* fine */ }

  /* -------------------------------------------------- announcements */

  // Never blank the status region while focus is ON it - clearing the
  // focused element mid-read is what threw NVDA to the page top. And
  // never re-announce over a page's own first control (autofocus):
  // a live region speaking a quarter second after the Yes button
  // took focus was heard INSTEAD of the button's name.
  var status = document.getElementById("status");
  if (status && status.getAttribute("data-msg") && !autoFirst
      && document.activeElement !== status) {
    var text = status.getAttribute("data-msg");
    status.textContent = "";
    setTimeout(function () { status.textContent = text; }, 250);
  }

  /* ------------------------------------------- slow forms */

  // A form that takes a while says so, and a second press meanwhile does
  // nothing (the server would not carry it out twice either).
  Array.prototype.forEach.call(
    document.querySelectorAll("form[data-busy]"),
    function (form) {
      var busy = false;
      form.addEventListener("submit", function (e) {
        if (busy) e.preventDefault();
        busy = true;
        if (status) status.textContent = form.getAttribute("data-busy");
      });
      // Back to this page from the browser's memory: it works again.
      window.addEventListener("pageshow", function () { busy = false; });
    });

  /* ------------------------------------------- Browse buttons */

  // Each path field's Browse button opens Windows' own Open dialog
  // (the server shows it - POST /browse) and puts the chosen path in
  // the field; focus then goes back to the field and the status line
  // says what was chosen. Without script the buttons stay hidden and
  // the fields take a typed or pasted path as always (two users asked
  // for a browse button, 2026-11).
  var say = function (text) {
    if (!status) return;
    status.textContent = "";
    setTimeout(function () { status.textContent = text; }, 100);
  };
  Array.prototype.forEach.call(
    document.querySelectorAll("button[data-browse-for]"),
    function (button) {
      var field = document.getElementById(
        button.getAttribute("data-browse-for"));
      if (!field) return;
      button.hidden = false;
      button.addEventListener("click", function () {
        var body = new URLSearchParams();
        body.set("kind", button.getAttribute("data-browse-kind") || "");
        body.set("current", field.value || "");
        say("The Open dialog is opening.");
        fetch("/browse", { method: "POST", body: body })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (data.path) {
              field.value = data.path;
              field.dispatchEvent(new Event("change", { bubbles: true }));
              field.focus();
              say("Chosen: " + data.path);
            } else {
              button.focus();
              say(data.problem
                  || "Nothing was chosen - the field is unchanged.");
            }
          })
          .catch(function () {
            button.focus();
            say("Lost contact with Orca-Accessible-Wrapper - type the path into "
                + "the field instead.");
          });
      });
    });

  /* -------------------------------------------------- uploads */

  // Without script the browser sends the form itself; it says little
  // about how far it is, but the result is the same.
  var sizeWords = function (bytes) {
    var mb = bytes / 1048576;
    return mb >= 1024 ? (mb / 1024).toFixed(1) + " GB"
                      : Math.max(mb, 0.1).toFixed(1) + " MB";
  };
  var uploading = false;
  Array.prototype.forEach.call(
    document.querySelectorAll("form[data-upload]"),
    function (form) {
      form.addEventListener("submit", function (e) {
        if (uploading) {
          e.preventDefault();
          say("An upload is still running. Wait for it, or cancel it.");
          return;
        }
        // form.elements also has the fields elsewhere on the page that
        // name this form.
        var files = [];
        Array.prototype.forEach.call(form.elements, function (field) {
          if (field.type === "file") {
            files = files.concat(Array.prototype.slice.call(field.files));
          }
        });
        if (!files.length) return;
        e.preventDefault();

        var total = files.reduce(function (n, f) { return n + f.size; }, 0);
        if (total > Number(form.getAttribute("data-max-bytes"))) {
          say("Not uploaded: " + sizeWords(total) + " is too big. "
              + form.getAttribute("data-max-words")
              + " is the most in one go.");
          return;
        }

        var button = e.submitter || document.activeElement;
        var send = function () {
          var data = new FormData(form);
          if (button && button.name) data.append(button.name, button.value);

          var line = document.createElement("p");
          line.className = "upload-line";
          var cancel = document.createElement("button");
          cancel.type = "button";
          cancel.textContent = "Cancel the upload";
          button.insertAdjacentElement("afterend", line);
          line.insertAdjacentElement("afterend", cancel);

          // The line beside the button is for the eyes; only the status
          // line is a live region, so nothing is spoken twice.
          var tell = function (text) {
            line.textContent = text;
            say(text);
          };
          var what = files.length === 1 ? files[0].name
                                        : files.length + " files";
          var percent = 0;
          var heartbeat = null;
          var request = new XMLHttpRequest();
          var end = function (text) {
            uploading = false;
            clearInterval(heartbeat);
            // Never take away the button that has the focus.
            if (document.activeElement === cancel) button.focus();
            cancel.remove();
            if (text) {
              line.remove();
              say(text);
            }
          };
          var lost = "The upload of " + what + " failed: lost contact with "
            + "Orca-Accessible-Wrapper. Nothing was kept. Try again.";

          request.upload.addEventListener("progress", function (event) {
            if (event.lengthComputable && event.total) {
              percent = Math.floor(100 * event.loaded / event.total);
              line.textContent = "Uploading " + what + ": " + percent
                + " percent.";
            }
          });
          request.upload.addEventListener("load", function () {
            clearInterval(heartbeat);
            if (document.activeElement === cancel) button.focus();
            cancel.remove();
            tell("The upload has finished. Orca-Accessible-Wrapper is "
                 + "reading " + what + " now.");
          });
          request.addEventListener("load", function () {
            var next = "";
            try { next = JSON.parse(request.responseText).next; }
            catch (err) { /* not an answer from the upload */ }
            if (next) {
              end("");
              window.location = next;
            } else {
              end("Problem: the upload of " + what + " was not accepted. "
                  + "The Diagnostics page may say why.");
            }
          });
          request.addEventListener("error", function () { end(lost); });
          request.addEventListener("abort", function () {
            end("The upload was cancelled. Nothing was kept.");
          });
          cancel.addEventListener("click", function () { request.abort(); });

          uploading = true;
          tell("Uploading " + what + ", " + sizeWords(total) + ".");
          heartbeat = setInterval(function () {
            say("Uploading: " + percent + " percent.");
          }, 15000);
          request.open("POST", form.getAttribute("action"));
          request.setRequestHeader("X-Upload-Script", "1");
          request.send(data);
        };

        // Ask about the project's name first: a file can take minutes, and
        // staying on this page keeps the chosen files. When there is no
        // answer, the upload itself finds out.
        var check = form.getAttribute("data-check-name");
        if (!check) { send(); return; }
        var name = document.getElementById("project-name");
        var problem = document.getElementById("project-name-problem");
        uploading = true;
        fetch(check + "?name=" + encodeURIComponent(name.value))
          .then(function (r) { return r.json(); })
          .catch(function () { return {}; })
          .then(function (data) {
            uploading = false;
            problem.textContent = data.problem || "";
            if (!data.problem) {
              name.removeAttribute("aria-invalid");
              send();
              return;
            }
            // The problem describes the field, so it is read with it.
            name.setAttribute("aria-invalid", "true");
            if (document.activeElement === name) say(data.problem);
            else name.focus();
          });
      });
    });

  /* ------------------------------------------ building-screen poll */

  // The new-job build's progress page: the slicing page's rhythm -
  // poll every second, speak the stage and time every 15 seconds,
  // move on the moment the build ends (the server then opens the
  // project, or the Start page says why not).
  var buildLine = document.getElementById("build-line");
  if (buildLine) {
    var buildTicks = 0;

    var buildPoll = function () {
      fetch("/api/build")
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.status !== "running") {
            window.location = data.next || "/building";
            return;
          }
          buildTicks += 1;
          if (buildTicks % 15 === 0 && data.text) {
            buildLine.textContent = data.text;
          }
          setTimeout(buildPoll, 1000);
        })
        .catch(function () {
          buildLine.textContent =
            "Lost contact with Orca-Accessible-Wrapper - is the program still " +
            "running?";
        });
    };

    setTimeout(buildPoll, 1000);
    return;
  }

  /* ------------------------------------------- slicing-screen poll */

  // The in-app slicing progress page: poll the job every second, speak
  // a heartbeat every 15 seconds (progress without constant chatter),
  // and move to the report the moment the engine ends. Works without
  // this too - the page's "Check progress" link reloads, and the
  // server redirects to the report once the job is over.
  var sliceLine = document.getElementById("slice-line");
  if (sliceLine) {
    var sliceTicks = 0;

    var slicePoll = function () {
      fetch("/api/slice")
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.status !== "running" && data.next) {
            window.location = data.next;
            return;
          }
          if (data.status === "none") {
            window.location = "/project/slice";
            return;
          }
          sliceTicks += 1;
          if (sliceTicks % 15 === 0 && data.text) {
            sliceLine.textContent = data.text;
          }
          setTimeout(slicePoll, 1000);
        })
        .catch(function () {
          sliceLine.textContent =
            "Lost contact with Orca-Accessible-Wrapper - is the program still " +
            "running?";
        });
    };

    setTimeout(slicePoll, 1000);
    return;
  }
})();
