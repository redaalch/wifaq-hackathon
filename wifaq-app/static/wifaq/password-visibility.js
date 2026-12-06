for (const button of document.querySelectorAll(".password-visibility")) {
  const password = document.getElementById(button.getAttribute("aria-controls"));
  if (!password) continue;

  button.hidden = false;
  button.addEventListener("click", () => {
    const show = password.type === "password";
    password.type = show ? "text" : "password";
    button.setAttribute("aria-label", show ? "Hide password" : "Show password");
  });
}
