const passwordField = document.querySelector(".password-field");

if (passwordField) {
  const form = passwordField.closest("form");
  const password = form.elements.password1;
  const email = form.elements.email;
  const csrfToken = form.elements.csrfmiddlewaretoken.value;
  const help = passwordField.querySelector(".password-help");
  const rows = [...help.querySelectorAll(".password-rule-list li")];
  const segments = [...help.querySelectorAll(".password-track span")];
  const count = help.querySelector(".password-count");
  const status = passwordField.querySelector(".password-state");
  const progress = passwordField.querySelector(".password-progress");
  const failed = help.querySelector("[data-check-error]");
  let timer;
  let request;

  function showChecks(results, pending = false) {
    let passed = 0;
    rows.forEach((row, index) => {
      const result = results[index];
      row.dataset.state = result === true ? "met" : result === false ? "unmet" : "unchecked";
      row.querySelector(".password-rule-state").textContent =
        result === true ? "Met" : result === false ? "Not met" : "Not checked";
      if (result === true) passed++;
    });
    segments.forEach((segment, index) => segment.classList.toggle("filled", index < passed));
    count.textContent = `${passed} of ${rows.length}`;
    let state = "";
    if (password.value) {
      state = pending ? "pending" : results.length === 0 ? "unavailable" : passed === rows.length ? "valid" : "invalid";
    } else if (password.getAttribute("aria-invalid") === "true") {
      state = "invalid";
    }
    passwordField.dataset.passwordState = state;
    status.hidden = !state;
    status.textContent = {
      pending: "Checking…",
      unavailable: "Checks unavailable",
      valid: "Requirements met",
      invalid: "Requirements not met",
    }[state] || "";
    const message = pending ? "Checking password requirements" : `${passed} of ${rows.length} requirements met`;
    if (progress.textContent !== message) progress.textContent = message;
  }

  function scheduleCheck() {
    clearTimeout(timer);
    request?.abort();
    failed.hidden = true;
    const value = password.value;
    showChecks([], Boolean(value));
    if (!value) return;

    const controller = new AbortController();
    request = controller;
    timer = setTimeout(async () => {
      try {
        const response = await fetch(passwordField.dataset.checkUrl, {
          method: "POST",
          mode: "same-origin",
          cache: "no-store",
          headers: { "X-CSRFToken": csrfToken },
          body: new URLSearchParams({ password: value, email: email.value }),
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("Password check unavailable");
        const { rules } = await response.json();
        if (!controller.signal.aborted) showChecks(rules);
      } catch {
        if (!controller.signal.aborted) {
          showChecks([]);
          failed.hidden = false;
        }
      }
    }, 250);
  }

  password.addEventListener("input", scheduleCheck);
  email.addEventListener("input", scheduleCheck);
  window.addEventListener("pageshow", scheduleCheck);
  form.addEventListener("submit", () => {
    clearTimeout(timer);
    request?.abort();
  });
}
