/* THE UNSENT — front-end.
 * Reads the JSON the autonomous agent publishes:
 *   data/latest.json          — the newest artifact
 *   data/index.json           — archive list + coverage + last-run activity
 *   data/archive/<date>.json  — a specific day's full artifact
 * The site is a pure static consumer; it never generates anything itself.
 */
(function () {
  "use strict";

  var DATA = "data/";
  var state = { artifacts: [], coverage: {}, lastRun: {} };

  // ---------- helpers ----------
  function $(id) { return document.getElementById(id); }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function getJSON(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error(url + " -> " + r.status);
      return r.json();
    });
  }

  function fmtDate(iso) {
    if (!iso) return "";
    var parts = String(iso).slice(0, 10).split("-");
    if (parts.length !== 3) return iso;
    var months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
    var m = parseInt(parts[1], 10) - 1;
    return parseInt(parts[2], 10) + " " + (months[m] || "") + " " + parts[0];
  }

  function pct(score) { return Math.round((Number(score) || 0) * 100); }

  // ---------- today's artifact ----------
  function renderArtifact(a) {
    $("today-loading").classList.add("hidden");
    var art = $("artifact");
    art.classList.remove("hidden");

    $("today-date").textContent = fmtDate(a.generation_date);
    $("content-label").textContent = a.content_label || "Fictional correspondence";
    $("artifact-title").textContent = a.title || "";

    $("novelty-signal").textContent = a.novelty_signal || "";
    $("novelty-fill").style.width = pct(a.novelty_score) + "%";
    $("novelty-pct").textContent = pct(a.novelty_score) + "% novel";

    $("letter-body").textContent = a.letter || "";
    $("reply-body").textContent = a.missing_reply || "";
    $("real-story").textContent = a.real_story || "";
    $("source-ref").textContent = a.source_reference ? "Source: " + a.source_reference : "";
    $("agent-note").textContent = a.agent_note || "";
    $("memory-delta").textContent = a.memory_delta || "";
    $("emotional-arc").textContent = (a.emotional_arc || []).join("  →  ");

    renderPerspective($("perspective-grid"), a.perspective || {});
  }

  function renderPerspective(grid, p) {
    grid.innerHTML = "";
    var rows = [
      ["Era", p.era],
      ["Location", p.geography],
      ["Role", p.role],
      ["Relationship", p.relationship],
      ["Theme", p.emotional_theme],
      ["Stance", p.narrative_perspective]
    ];
    rows.forEach(function (r) {
      if (!r[1]) return;
      grid.appendChild(el("dt", null, r[0]));
      grid.appendChild(el("dd", null, r[1]));
    });
  }

  // ---------- agent activity (proof of autonomy) ----------
  function renderActivity(run) {
    var grid = $("activity-grid");
    if (!run || !run.status) return;
    grid.innerHTML = "";
    var cells = [
      ["Last Run", fmtDate(run.generation_date) + (run.run_at_utc ? " · " + run.run_at_utc.slice(11, 16) + " UTC" : "")],
      ["Status", (run.status === "completed" ? "✓ Completed" : run.status), run.status === "completed"],
      ["Source", run.source || "—"],
      ["Perspective", run.perspective_summary || "—"],
      ["Novelty", (run.novelty_percent != null ? run.novelty_percent + "%" : "—")],
      ["Memory", (run.memory_count != null ? run.memory_count + " perspectives" : "—")],
      ["Attempts", (run.attempts != null ? String(run.attempts) : "—")],
      ["Output", run.output || "—", run.output === "Published"]
    ];
    cells.forEach(function (c) {
      var cell = el("div", "activity-cell");
      cell.appendChild(el("span", "k", c[0]));
      cell.appendChild(el("span", "v" + (c[2] ? " ok" : ""), c[1]));
      grid.appendChild(cell);
    });
  }

  // ---------- archive ----------
  function uniqueSorted(list) {
    return Object.keys(list.reduce(function (acc, v) { if (v) acc[v] = 1; return acc; }, {})).sort();
  }

  function fillSelect(sel, values, label) {
    sel.innerHTML = "";
    sel.appendChild(new Option(label, ""));
    values.forEach(function (v) { sel.appendChild(new Option(v, v)); });
  }

  function buildFilters() {
    var a = state.artifacts;
    fillSelect($("filter-era"), uniqueSorted(a.map(function (x) { return x.era; })), "All eras");
    fillSelect($("filter-geo"), uniqueSorted(a.map(function (x) { return x.geography; })), "All places");
    fillSelect($("filter-role"), uniqueSorted(a.map(function (x) { return x.role; })), "All roles");
    fillSelect($("filter-theme"), uniqueSorted(a.map(function (x) { return x.emotional_theme; })), "All themes");
  }

  function currentFilters() {
    return {
      text: ($("filter-text").value || "").toLowerCase().trim(),
      era: $("filter-era").value,
      geo: $("filter-geo").value,
      role: $("filter-role").value,
      theme: $("filter-theme").value
    };
  }

  function matches(item, f) {
    if (f.era && item.era !== f.era) return false;
    if (f.geo && item.geography !== f.geo) return false;
    if (f.role && item.role !== f.role) return false;
    if (f.theme && item.emotional_theme !== f.theme) return false;
    if (f.text) {
      var hay = [item.title, item.role, item.geography, item.relationship,
                 item.subject, item.emotional_theme].join(" ").toLowerCase();
      if (hay.indexOf(f.text) === -1) return false;
    }
    return true;
  }

  function renderArchive() {
    var list = $("archive-list");
    var f = currentFilters();
    list.innerHTML = "";
    var shown = 0;
    state.artifacts.forEach(function (item) {
      if (!matches(item, f)) return;
      shown++;
      var li = el("li", "archive-item");
      li.setAttribute("data-date", item.generation_date);

      li.appendChild(el("span", "date", fmtDate(item.generation_date)));

      var mid = el("div");
      mid.appendChild(el("div", "title", item.title));
      var tags = el("div", "tags");
      [item.era, item.geography, item.role, item.emotional_theme].forEach(function (t) {
        if (t) tags.appendChild(el("span", null, t));
      });
      mid.appendChild(tags);
      li.appendChild(mid);

      li.appendChild(el("span", "nv", pct(item.novelty_score) + "% novel"));

      li.addEventListener("click", function () { openArtifact(item.generation_date); });
      list.appendChild(li);
    });
    $("archive-count").textContent = state.artifacts.length;
    $("archive-empty").classList.toggle("hidden", shown !== 0);
  }

  // ---------- ledger visualization ----------
  var LEDGER_COLS = [
    ["era", "Eras"],
    ["narrative_perspective", "Perspectives"],
    ["emotional_theme", "Themes"],
    ["geography", "Places"]
  ];

  function renderLedger() {
    var grid = $("ledger-grid");
    grid.innerHTML = "";
    LEDGER_COLS.forEach(function (col) {
      var data = state.coverage[col[0]] || {};
      var entries = Object.keys(data).map(function (k) { return [k, data[k]]; });
      if (!entries.length) return;
      entries.sort(function (x, y) { return y[1] - x[1]; });
      var max = entries[0][1] || 1;

      var wrap = el("div", "ledger-col");
      wrap.appendChild(el("h3", null, col[1]));
      entries.forEach(function (e) {
        var row = el("div", "bar-row");
        var top = el("div", "bar-top");
        top.appendChild(el("span", "label", e[0]));
        top.appendChild(el("span", "count", String(e[1])));
        row.appendChild(top);
        var track = el("div", "bar-track");
        var fill = el("div", "bar-fill");
        fill.style.width = Math.max(6, (e[1] / max) * 100) + "%";
        track.appendChild(fill);
        row.appendChild(track);
        wrap.appendChild(row);
      });
      grid.appendChild(wrap);
    });
  }

  // ---------- modal ----------
  function openArtifact(date) {
    getJSON(DATA + "archive/" + date + ".json").then(function (a) {
      var c = $("modal-content");
      c.innerHTML = "";
      c.appendChild(el("span", "content-label", a.content_label || "Fictional correspondence"));
      c.appendChild(el("h2", "artifact-title", a.title));
      var meta = el("p", "mono muted");
      meta.textContent = fmtDate(a.generation_date) + "  ·  " + (a.novelty_signal || "") +
        "  ·  " + pct(a.novelty_score) + "% novel";
      c.appendChild(meta);

      c.appendChild(el("h3", "block-label", "The Unsent Letter"));
      var lb = el("div", "letter-body"); lb.textContent = a.letter; c.appendChild(lb);

      c.appendChild(el("h3", "block-label", "The Missing Reply"));
      var rb = el("div", "reply-body"); rb.textContent = a.missing_reply;
      var rw = el("div", "reply-block"); rw.appendChild(rb); c.appendChild(rw);

      c.appendChild(el("h3", "block-label", "The Real Story"));
      c.appendChild(el("p", null, a.real_story));
      if (a.source_reference) c.appendChild(el("p", "source-ref mono muted", "Source: " + a.source_reference));

      c.appendChild(el("h3", "block-label", "Agent's Note"));
      c.appendChild(el("p", "agent-note", a.agent_note));

      var grid = el("dl", "meta-grid");
      renderPerspective(grid, a.perspective || {});
      c.appendChild(el("h3", "block-label", "Perspective"));
      c.appendChild(grid);

      $("modal").classList.remove("hidden");
      document.body.style.overflow = "hidden";
    }).catch(function (err) {
      console.error(err);
    });
  }

  function closeModal() {
    $("modal").classList.add("hidden");
    document.body.style.overflow = "";
  }

  // ---------- wiring ----------
  function wireFilters() {
    ["filter-text", "filter-era", "filter-geo", "filter-role", "filter-theme"].forEach(function (id) {
      var e = $(id);
      e.addEventListener(id === "filter-text" ? "input" : "change", renderArchive);
    });
    $("filter-clear").addEventListener("click", function () {
      ["filter-text", "filter-era", "filter-geo", "filter-role", "filter-theme"].forEach(function (id) {
        $(id).value = "";
      });
      renderArchive();
    });
  }

  function wireModal() {
    document.querySelectorAll("[data-close]").forEach(function (n) {
      n.addEventListener("click", closeModal);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeModal();
    });
  }

  function showError(msg) {
    $("today-loading").classList.add("hidden");
    var n = $("today-error");
    n.classList.remove("hidden");
    n.textContent = msg;
  }

  function init() {
    wireFilters();
    wireModal();

    getJSON(DATA + "latest.json")
      .then(renderArtifact)
      .catch(function (err) {
        console.error(err);
        showError("No letter has been published yet. Run the agent (see the README) to populate the archive, then reload this page over a local web server.");
      });

    getJSON(DATA + "index.json")
      .then(function (idx) {
        state.artifacts = idx.artifacts || [];
        state.coverage = idx.coverage || {};
        state.lastRun = idx.last_run || {};
        buildFilters();
        renderArchive();
        renderLedger();
        renderActivity(state.lastRun);
      })
      .catch(function (err) { console.error(err); });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
