// Small helpers for the page. Everything else is htmx attributes in the HTML.

function updateCounts() {
  document.querySelectorAll("[data-count]").forEach((el) => {
    const boxes = document.querySelectorAll(`input[name="${el.dataset.count}"]`);
    const checked = [...boxes].filter((b) => b.checked).length;
    el.textContent = boxes.length ? `${checked}/${boxes.length}` : "";
  });
}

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
  // "All / None" buttons: data-check = checkbox name, optional data-section, data-value = 1/0
  const button = event.target.closest("[data-check]");
  if (button) {
    event.preventDefault();  // the buttons sit inside <summary>; don't open/close the group
    const section = button.dataset.section;
    document.querySelectorAll(`input[name="${button.dataset.check}"]`).forEach((box) => {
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

document.addEventListener("change", (event) => {
  if (event.target.matches("input[type=checkbox]")) updateCounts();
});

document.body.addEventListener("htmx:afterSwap", (event) => {
  if (event.detail.target.id === "filters") {
    updateCounts();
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
    img.addEventListener("load", () => { img.closest(".card").classList.add("loaded"); done(); }, { once: true });
    img.addEventListener("error", () => { img.closest(".card").classList.add("failed"); done(); }, { once: true });
  });
});
