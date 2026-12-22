// Small helpers for the page. Everything else is htmx attributes in the HTML.

function updateCounts() {
  document.querySelectorAll("[data-count]").forEach((el) => {
    const boxes = document.querySelectorAll(`input[name="${el.dataset.count}"]`);
    const checked = [...boxes].filter((b) => b.checked).length;
    el.textContent = boxes.length ? `${checked}/${boxes.length}` : "";
  });
  // All / Cohesive / Frictional stays selected only while the geology ticks still match it.
  document.querySelectorAll("[data-soil-type]").forEach((radio) => {
    radio.checked = [...document.querySelectorAll('input[name="geology"]')]
      .every((box) => box.checked === soilTypeWants(radio.value, box));
  });
}

// Which geology codes a soil type ticks: only its own (cohesive, frictional or limestone), never
// organic soils, fill or unknown codes.
function soilTypeWants(type, box) {
  return type === "all" || box.dataset.soil === type;
}

// "Generate" only works once there is a project (an uploaded file, or the database).
function updateReady() {
  const ready = !!document.querySelector('select[name="project"]');
  document.querySelector(".panel-footer .primary").disabled = !ready;
}

// Remember the ticked figures, tables and filters per project, in this browser only, so a rerun
// doesn't mean ticking everything again. A convenience: without storage everything starts ticked.
const REMEMBERED = ["figures", "tables", "background", "ranges", "locations", "geology", "weathering"];
const OFF_BY_DEFAULT = ["background", "ranges"];

function selectionKey() {
  const project = document.querySelector('select[name="project"]');
  return project ? `plottool:${project.value}` : null;
}

function saveSelections() {
  const key = selectionKey();
  if (!key) return;
  const saved = {};
  REMEMBERED.forEach((name) => {
    const boxes = [...document.querySelectorAll(`input[name="${name}"]`)];
    // what was offered too, so a value that is new next time (a new point) stays ticked
    saved[name] = { offered: boxes.map((b) => b.value), checked: boxes.filter((b) => b.checked).map((b) => b.value) };
  });
  try { localStorage.setItem(key, JSON.stringify(saved)); } catch { /* storage blocked: not remembered */ }
}

function restoreSelections() {
  const key = selectionKey();
  let saved = null;
  try { saved = key && JSON.parse(localStorage.getItem(key)); } catch { /* storage blocked or bad value */ }
  if (!saved) return;
  REMEMBERED.forEach((name) => {
    const s = saved[name];
    if (!s) return;
    document.querySelectorAll(`input[name="${name}"]`).forEach((box) => {
      if (s.offered.includes(box.value)) box.checked = s.checked.includes(box.value);
    });
  });
}

// The axes a user set under a figure (POST /axes), kept per project in this browser too, so the
// next run draws that figure with them again: sent with the form in the hidden "axes" field.
function axesKey(project) {
  return `plottool-axes:${project}`;
}

function loadAxes(project) {
  try { return JSON.parse(localStorage.getItem(axesKey(project))) || {}; } catch { return {}; }
}

function saveAxes(card) {
  const all = loadAxes(card.dataset.project);
  const settings = JSON.parse(card.dataset.axes);
  if (Object.keys(settings).length) all[card.dataset.figure] = settings;
  else delete all[card.dataset.figure];
  try { localStorage.setItem(axesKey(card.dataset.project), JSON.stringify(all)); } catch { /* not remembered */ }
  fillAxes();
}

function fillAxes() {
  const project = document.querySelector('select[name="project"]');
  document.getElementById("axes").value = project ? JSON.stringify(loadAxes(project.value)) : "";
}

// The language of the figures (EN | DA in the top bar), kept in this browser for every project. It is
// sent with each run; switching it points every figure and download on the page at that language,
// so the figures shown are drawn again in it without running again.
function setLanguage(lang) {
  document.getElementById("lang").value = lang;
  document.querySelectorAll(".lang-switch [data-lang]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.lang === lang));
  });
  try { localStorage.setItem("plottool-lang", lang); } catch { /* not remembered */ }
  document.querySelectorAll('#results img[src^="/fig/"], #results a[href^="/fig/"], #results a[href^="/download/"]')
    .forEach((el) => {
      const attr = el.tagName === "IMG" ? "src" : "href";
      const url = new URL(el.getAttribute(attr), location.origin);
      if (url.searchParams.get("lang") === (lang === "en" ? null : lang)) return;
      if (lang === "en") url.searchParams.delete("lang");
      else url.searchParams.set("lang", lang);
      el.setAttribute(attr, url.pathname + url.search);
      if (attr === "src") el.closest(".card").classList.remove("loaded", "failed");  // shimmer until redrawn
    });
}

function storedLanguage() {
  try { return localStorage.getItem("plottool-lang") === "da" ? "da" : "en"; } catch { return "en"; }
}

function resetSelections() {
  const key = selectionKey();
  try { if (key) localStorage.removeItem(key); } catch { /* storage blocked */ }
  REMEMBERED.forEach((name) => {
    document.querySelectorAll(`input[name="${name}"]`).forEach((box) => (box.checked = !OFF_BY_DEFAULT.includes(name)));
  });
  updateCounts();
}

document.querySelector("form.panel").addEventListener("submit", saveSelections);
updateReady();
setLanguage(storedLanguage());

// Figure viewer: a click on a figure opens it large in a <dialog>. Ctrl/middle-click still opens
// the SVG in a new tab, because the figure is a normal link.
const viewer = document.getElementById("viewer");
let viewerIndex = 0;

function viewerCards() {
  return [...document.querySelectorAll("#results .card:not(.failed)")];
}

function showFigure(index) {
  const cards = viewerCards();
  if (!cards.length) return;
  viewerIndex = (index + cards.length) % cards.length;
  const card = cards[viewerIndex];
  document.getElementById("viewer-img").src = card.querySelector("img").src;
  document.getElementById("viewer-img").alt = card.querySelector("img").alt;
  document.getElementById("viewer-title").textContent = card.querySelector(".name").textContent;
  document.getElementById("viewer-downloads").innerHTML = card.querySelector(".downloads").innerHTML;
  document.getElementById("viewer-count").textContent = `${viewerIndex + 1} of ${cards.length}`;
  if (!viewer.open) viewer.showModal();
}

viewer.addEventListener("click", (event) => {
  if (event.target === viewer) return viewer.close();  // click on the backdrop
  const button = event.target.closest("[data-viewer]");
  if (!button) return;
  if (button.dataset.viewer === "close") viewer.close();
  else showFigure(viewerIndex + Number(button.dataset.viewer));
});

viewer.addEventListener("keydown", (event) => {
  if (event.key === "ArrowLeft") showFigure(viewerIndex - 1);
  if (event.key === "ArrowRight") showFigure(viewerIndex + 1);
});

document.addEventListener("click", (event) => {
  const figure = event.target.closest(".figure-link");
  if (figure && !(event.ctrlKey || event.metaKey || event.shiftKey || event.button)) {
    const index = viewerCards().indexOf(figure.closest(".card"));
    if (index >= 0) {
      event.preventDefault();
      showFigure(index);
    }
    return;
  }
  // "All / None" buttons: data-check = checkbox name, optional data-section, data-value = 1/0.
  // While a search hides some rows, they only tick or untick the rows still shown.
  const lang = event.target.closest(".lang-switch [data-lang]");
  if (lang) {
    setLanguage(lang.dataset.lang);
    return;
  }
  if (event.target.closest("[data-reset]")) {
    resetSelections();
    return;
  }
  const button = event.target.closest("[data-check]");
  if (button) {
    event.preventDefault();  // the buttons sit inside <summary>; don't open/close the group
    const section = button.dataset.section;
    document.querySelectorAll(`input[name="${button.dataset.check}"]`).forEach((box) => {
      if (box.closest(".check")?.hidden) return;
      if (!section || box.dataset.section === section) box.checked = button.dataset.value === "1";
    });
    updateCounts();
    return;
  }
  // "Copy table" above each table
  const copy = event.target.closest("[data-copy-table]");
  if (copy) {
    const table = copy.closest(".table-card").querySelector("table");
    if (!table) return;
    const label = copy.textContent;
    navigator.clipboard.write([tableClipboard(table)]).then(() => {
      copy.textContent = "Copied";
      setTimeout(() => (copy.textContent = label), 1500);
    });
  }
});

// One copy for both Word and Excel. Both paste the HTML table: Word shows the numbers as on screen
// (e.g. 1.234,56), Excel takes the full-precision value from each cell's x:num and keeps it a number.
// The plain text is tab-separated with decimal commas, for anything that doesn't read HTML.
function tableClipboard(table) {
  const copy = table.cloneNode(true);
  copy.querySelectorAll("td[data-v]").forEach((cell) => cell.setAttribute("x:num", String(Number(cell.dataset.v))));
  const html = `<table border="1" style="border-collapse:collapse">${copy.innerHTML}</table>`;
  const lines = [...table.rows].map((row) =>
    [...row.cells].map((cell) => {
      if (cell.dataset.v !== undefined) return String(Number(cell.dataset.v)).replace(".", ",");
      return cell.textContent.trim().replace(/\t|\n/g, " ");
    }).join("\t"));
  const tsv = lines.join("\r\n") + "\r\n";
  return new ClipboardItem({
    "text/html": new Blob([html], { type: "text/html" }),
    "text/plain": new Blob([tsv], { type: "text/plain" }),
  });
}

// Search box above a check list: hides the rows whose value doesn't contain the text (any case).
// Hidden boxes keep their tick and are still sent with the form.
document.addEventListener("input", (event) => {
  if (!event.target.matches("[data-filter]")) return;
  const text = event.target.value.trim().toLowerCase();
  document.querySelectorAll(`input[name="${event.target.dataset.filter}"]`).forEach((box) => {
    box.closest(".check").hidden = !box.value.toLowerCase().includes(text);
  });
});

document.addEventListener("change", (event) => {
  if (event.target.matches('.axes-edit input[name$="_log"]')) {  // a log axis takes no tick step
    event.target.closest("fieldset").querySelector('input[name$="_step"]').disabled = event.target.checked;
    return;
  }
  if (event.target.matches("[data-soil-type]")) {
    document.querySelectorAll('input[name="geology"]').forEach((box) => (box.checked = soilTypeWants(event.target.value, box)));
    updateCounts();
    return;
  }
  if (event.target.matches("input[type=checkbox]")) updateCounts();
});

// htmx does nothing visible when a request fails, so say so in a banner under the top bar.
// It goes away again after the next request that works.
const connection = document.getElementById("connection");
let reconnectTimer = null;

function showConnectionProblem(text) {
  stopReconnecting();
  connection.textContent = text;
  connection.hidden = false;
}

function stopReconnecting() {
  clearInterval(reconnectTimer);
  reconnectTimer = null;
}

// Once a second, ask the server for a small static file; the dots count up to three and start over.
// The banner goes as soon as the server answers.
function startReconnecting() {
  if (reconnectTimer) return;
  let attempt = 0;
  const show = () => (connection.textContent = `Connection lost. Reconnecting${".".repeat(attempt % 3 + 1)}`);
  show();
  connection.hidden = false;
  reconnectTimer = setInterval(async () => {
    attempt += 1;
    show();
    try {
      await fetch("/static/style.css", { method: "HEAD", cache: "no-store" });
    } catch {
      return;  // still down
    }
    if (!reconnectTimer) return;  // something else took over the banner meanwhile
    stopReconnecting();
    connection.hidden = true;
  }, 1000);
}

document.body.addEventListener("htmx:sendError", startReconnecting);

document.body.addEventListener("htmx:responseError", (event) => {
  const xhr = event.detail.xhr;
  let detail = "";
  try { detail = JSON.parse(xhr.responseText).detail || ""; } catch { /* not a JSON error */ }
  showConnectionProblem(typeof detail === "string" && detail
    ? detail
    : `The server ran into an error (${xhr.status}). Try again; if it keeps happening, check the server window.`);
});

document.body.addEventListener("htmx:afterRequest", (event) => {
  if (!event.detail.successful) return;
  stopReconnecting();
  connection.hidden = true;
});

document.body.addEventListener("htmx:afterSwap", (event) => {
  if (event.detail.target.id === "filters") {
    restoreSelections();
    fillAxes();
    updateCounts();
    return;
  }
  if (event.detail.target.id === "source") {
    updateReady();
    if (!document.querySelector('select[name="project"]')) {  // the upload failed: no data any more
      document.getElementById("filters").innerHTML =
        '<p class="muted small">Upload an export file to choose project, points and filters.</p>';
    }
    return;
  }
  if (event.detail.target.id !== "results") return;
  // Measure how long until every figure has been drawn and shown.
  const images = [...event.detail.target.querySelectorAll(".card img")];
  const label = document.getElementById("render-time");
  if (!images.length || !label) return;
  const start = performance.now();
  let remaining = images.length;
  const done = () => {
    remaining -= 1;
    const seconds = ((performance.now() - start) / 1000).toFixed(1).replace(".", ",");
    label.textContent = remaining
      ? `drawing figures… ${images.length - remaining}/${images.length}`
      : `all figures drawn in ${seconds} s`;
  };
  images.forEach((img) => {
    img.addEventListener("load", done, { once: true });
    img.addEventListener("error", done, { once: true });
  });
});

// A figure is shown once its image has loaded (until then a placeholder shimmers), also after its
// axes changed. load and error don't bubble, so they are caught on the way down.
document.addEventListener("load", (event) => {
  if (event.target.matches?.(".card img")) event.target.closest(".card").classList.add("loaded");
}, true);
document.addEventListener("error", (event) => {
  if (event.target.matches?.(".card img")) event.target.closest(".card").classList.add("failed");
}, true);

// A figure drawn again with new axes (POST /axes swaps its card): remember them for the project.
document.body.addEventListener("htmx:load", (event) => {
  if (event.detail.elt.matches?.(".card[data-axes]")) saveAxes(event.detail.elt);
});
