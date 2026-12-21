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

// Which geology codes a soil type ticks: only its own (cohesive, frictional or rock/kalk), never
// organic soils, fill or unknown codes.
function soilTypeWants(type, box) {
  return type === "all" || box.dataset.soil === type;
}

// "Make figures" only works once there is a project (an uploaded file, or the database).
function updateReady() {
  const ready = !!document.querySelector('select[name="project"]');
  document.querySelector(".panel-footer .primary").disabled = !ready;
}

// Remember the ticked figures, tables and filters per project, in this browser only, so a rerun
// doesn't mean ticking everything again. A convenience: without storage everything starts ticked.
const REMEMBERED = ["figures", "tables", "background", "locations", "geology", "weathering"];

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

function resetSelections() {
  const key = selectionKey();
  try { if (key) localStorage.removeItem(key); } catch { /* storage blocked */ }
  REMEMBERED.forEach((name) => {
    document.querySelectorAll(`input[name="${name}"]`).forEach((box) => (box.checked = name !== "background"));
  });
  updateCounts();
}

document.querySelector("form.panel").addEventListener("submit", saveSelections);
updateReady();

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
  // "Copy for Word" / "Copy for Excel" above each table
  const copy = event.target.closest("[data-copy-table]");
  if (copy) {
    const table = copy.closest(".table-card").querySelector("table");
    if (!table) return;
    const label = copy.textContent;
    const item = copy.dataset.copyTable === "excel" ? excelClipboard(table) : wordClipboard(table);
    navigator.clipboard.write([item]).then(() => {
      copy.textContent = "Copied";
      setTimeout(() => (copy.textContent = label), 1500);
    });
  }
});

// Word: HTML table, which Word pastes as an editable table (numbers as shown, e.g. 1.234,56)
function wordClipboard(table) {
  const html = `<table border="1" style="border-collapse:collapse">${table.innerHTML}</table>`;
  return new ClipboardItem({
    "text/html": new Blob([html], { type: "text/html" }),
    "text/plain": new Blob([table.innerText], { type: "text/plain" }),
  });
}

// Excel: tab-separated text only, so Excel splits it into cells. Numbers are the full-precision
// values with a decimal comma and no thousands separator, so Danish Excel reads them as numbers.
function excelClipboard(table) {
  const lines = [...table.rows].map((row) =>
    [...row.cells].map((cell) => {
      if (cell.dataset.v !== undefined) return String(Number(cell.dataset.v)).replace(".", ",");
      return cell.textContent.trim().replace(/\t|\n/g, " ");
    }).join("\t"));
  const tsv = lines.join("\r\n") + "\r\n";
  return new ClipboardItem({ "text/plain": new Blob([tsv], { type: "text/plain" }) });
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

function showConnectionProblem(text) {
  connection.textContent = text;
  connection.hidden = false;
}

document.body.addEventListener("htmx:sendError", () => {
  showConnectionProblem("Lost the connection to the plot tool server. Check that it is still running, then try again.");
});

document.body.addEventListener("htmx:responseError", (event) => {
  const xhr = event.detail.xhr;
  let detail = "";
  try { detail = JSON.parse(xhr.responseText).detail || ""; } catch { /* not a JSON error */ }
  showConnectionProblem(typeof detail === "string" && detail
    ? detail
    : `The server ran into an error (${xhr.status}). Try again; if it keeps happening, check the server window.`);
});

document.body.addEventListener("htmx:afterRequest", (event) => {
  if (event.detail.successful) connection.hidden = true;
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
