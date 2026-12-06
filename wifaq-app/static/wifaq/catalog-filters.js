const toggle = document.querySelector(".catalog-filter-toggle");

if (toggle) {
  const panel = document.getElementById(toggle.getAttribute("aria-controls"));

  function setExpanded(expanded) {
    toggle.setAttribute("aria-expanded", String(expanded));
    panel.hidden = !expanded;
  }

  setExpanded(toggle.getAttribute("aria-expanded") === "true");
  toggle.hidden = false;
  toggle.addEventListener("click", () => setExpanded(toggle.getAttribute("aria-expanded") === "false"));
}
