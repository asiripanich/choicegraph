// The tables are grids of divs. This says to a screen reader what their classes say to the eye, for every table of the
// page, whichever file draws it: a row with its head cells and cells, and how many columns a wide cell covers.
const HEADS = "bt hc sgh".split(" ");
const NAMES = "rh subname tl lastk".split(" ");

function put(el, name, value) {
  if (value === null) el.removeAttribute(name);
  else if (el.getAttribute(name) !== value) el.setAttribute(name, value);
}

function mark(page) {
  for (const row of page.querySelectorAll(".sheet .tr")) {
    const table = row.closest("section") || row.parentElement;
    const top = row.classList.contains("th");
    put(row, "role", "row");
    put(table, "role", "table");
    const title = row.querySelector(".bt") || (row.classList.contains("sgh") ? row.lastElementChild : null);
    if (top && title) put(table, "aria-label", (title.querySelector(".bname") || title).textContent.trim());
    for (const cell of row.children) {
      const is = (names) => names.some((n) => cell.classList.contains(n));
      put(cell, "role", top && (is(HEADS) || cell.textContent.trim()) ? "columnheader" : !top && is(NAMES) ? "rowheader" : "cell");
      const wide = /span (\d+)/.exec(cell.style.gridColumn);
      put(cell, "aria-colspan", wide ? wide[1] : null);
    }
  }
}

// keeps the roles as the page changes; gives what stops it
export function tableRoles(page) {
  mark(page);
  const seen = new MutationObserver(() => mark(page));
  seen.observe(page, { childList: true, subtree: true });
  return () => seen.disconnect();
}
