const gatewayLink = document.querySelector("[data-gateway-handoff]");
if (gatewayLink) {
  window.setTimeout(() => window.location.replace(gatewayLink.href), 1100);
}

const entryForm = document.querySelector("[data-gateway-entry]");
if (entryForm) {
  const fixture = entryForm.querySelector("[data-demo-fixture]");
  const fields = [...entryForm.querySelectorAll("[data-demo-value]")];
  const samples = {
    approve: entryForm.querySelector("#approved-sample").textContent.trim(),
    decline: entryForm.querySelector("#declined-sample").textContent.trim(),
  };
  const normalize = value => value.trim().toUpperCase().replace(/[\s/]+/g, "");

  for (const input of [fixture, ...fields]) {
    input.addEventListener("input", () => input.setCustomValidity(""));
  }
  for (const fill of entryForm.querySelectorAll("[data-fill-fixture]")) {
    fill.addEventListener("click", () => {
      fixture.value = samples[fill.dataset.fillFixture];
      fixture.setCustomValidity("");
      for (const field of fields) {
        field.value = field.dataset.demoValue;
        field.setCustomValidity("");
      }
      fill.closest("details").open = false;
      fixture.focus();
    });
  }
  entryForm.addEventListener("submit", event => {
    const entered = normalize(fixture.value);
    const result = Object.keys(samples).find(key => normalize(samples[key]) === entered);
    fixture.setCustomValidity(result ? "" : "Enter one of the sample values above.");
    for (const field of fields) {
      const matches = normalize(field.value) === normalize(field.dataset.demoValue);
      field.setCustomValidity(matches ? "" : "Use the sample value shown above.");
    }
    if (!entryForm.reportValidity()) {
      event.preventDefault();
      return;
    }
    entryForm.elements.action.value = result;
    entryForm.querySelector("[type=submit]").disabled = true;
  });
  entryForm.hidden = false;
}

const statusForm = document.querySelector("[data-gateway-check]");
if (statusForm) {
  statusForm.closest(".payment-wait").setAttribute("data-checking", "");
  const statusTimer = window.setTimeout(() => statusForm.requestSubmit(), Number(statusForm.dataset.gatewayCheck));
  statusForm.addEventListener("submit", () => window.clearTimeout(statusTimer), { once: true });
}
