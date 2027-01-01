// Version picker: reads versions.json one folder above this version's site.
document.addEventListener("DOMContentLoaded", () => {
  const box = document.getElementById("cg-versions");
  if (!box) return;
  const rel = document.documentElement.dataset.content_root;
  const here = new URL(rel, location.href);
  const root = new URL("../", here);
  const current = here.pathname.split("/").filter(Boolean).pop();
  const page = location.pathname.slice(here.pathname.length);
  fetch(new URL("versions.json", root))
    .then((r) => (r.ok ? r.json() : Promise.reject()))
    .then((versions) => {
      const select = document.createElement("select");
      select.setAttribute("aria-label", "Documentation version");
      for (const v of versions) {
        const o = document.createElement("option");
        o.value = v.name;
        o.textContent = v.label;
        o.selected = v.name === current;
        select.appendChild(o);
      }
      select.addEventListener("change", () => {
        const target = new URL(select.value + "/" + page, root);
        fetch(target, { method: "HEAD" }).then((r) => {
          location.href = r.ok ? target : new URL(select.value + "/", root);
        });
      });
      box.appendChild(select);
    })
    .catch(() => {}); // no versions.json (local build): keep the plain label
});
