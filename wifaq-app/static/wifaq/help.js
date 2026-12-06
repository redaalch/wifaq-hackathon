const helpFeed = document.querySelector("[data-help-feed]");
const helpSuggestions = document.querySelector("[data-help-suggestions]");
const helpTopics = document.querySelector("[data-help-topics]");
const helpQuestion = document.querySelector("[data-help-question]");
const helpThread = document.querySelector("[data-help-thread]");
const helpStatus = document.querySelector("[data-help-status]");
const helpError = document.querySelector("[data-help-error]");
const helpInput = helpQuestion.elements.question;
const helpButtons = [...helpTopics.querySelectorAll("button"), helpQuestion.querySelector("button")];
let askingForHelp = false;

function appendHelpTurn(speaker, message, isUser = false) {
  const turn = document.createElement("li");
  const label = document.createElement("strong");
  const content = document.createElement("p");
  turn.className = "help-turn";
  if (isUser) turn.dataset.speaker = "user";
  label.textContent = speaker;
  content.dir = "auto";
  content.textContent = message;
  turn.append(label, content);
  helpThread.append(turn);
}

async function askForHelp(event) {
  event.preventDefault();
  if (askingForHelp) return;
  askingForHelp = true;
  const form = event.currentTarget;
  const data = new FormData(form, event.submitter);
  helpError.hidden = true;
  helpButtons.forEach(button => { button.setAttribute("aria-disabled", "true"); });
  helpStatus.textContent = "Getting an answer…";
  try {
    const response = await fetch(form.action, {
      method: "POST", body: data, headers: { Accept: "application/json" },
    });
    if (response.redirected) {
      window.location.assign(response.url);
      return;
    }
    const result = await response.json();
    if (!response.ok) {
      helpError.textContent = result.error || "The question could not be sent. Try again.";
      helpError.hidden = false;
      return;
    }
    appendHelpTurn("You", result.question, true);
    appendHelpTurn(result.source === "gemini" ? "Wifaq Help · Gemini" : "Wifaq guide", result.answer);
    if (form === helpQuestion && helpInput.value === data.get("question")) helpInput.value = "";
    if (helpTopics.contains(document.activeElement)) helpSuggestions.querySelector("summary").focus({ preventScroll: true });
    helpSuggestions.open = false;
    helpFeed.scrollTop = helpFeed.scrollHeight;
  } catch {
    helpError.textContent = "The question could not be sent. Try again.";
    helpError.hidden = false;
  } finally {
    helpStatus.textContent = "";
    helpButtons.forEach(button => { button.removeAttribute("aria-disabled"); });
    askingForHelp = false;
  }
}

helpTopics.addEventListener("submit", askForHelp);
helpQuestion.addEventListener("submit", askForHelp);
helpInput.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    helpQuestion.requestSubmit();
  }
});

const helpLauncher = document.querySelector("[data-help-open]");
const helpDialog = document.querySelector("[data-help-dialog]");
if (helpLauncher && typeof helpDialog?.showModal === "function") {
  const viewport = window.visualViewport;
  const fitHelpDialog = () => {
    if (!helpDialog.open || !viewport) return;
    const keyboardOffset = Math.max(0, document.documentElement.clientHeight - viewport.height - viewport.offsetTop);
    helpDialog.style.setProperty("--help-viewport-height", `${viewport.height}px`);
    helpDialog.style.setProperty("--help-keyboard-offset", `${keyboardOffset}px`);
  };
  helpLauncher.setAttribute("role", "button");
  helpLauncher.setAttribute("aria-haspopup", "dialog");
  helpLauncher.setAttribute("aria-controls", helpDialog.id);
  helpLauncher.addEventListener("click", event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    helpDialog.showModal();
    fitHelpDialog();
  });
  helpLauncher.addEventListener("keydown", event => {
    if (event.key === " ") {
      event.preventDefault();
      helpLauncher.click();
    }
  });
  helpDialog.addEventListener("click", event => {
    if (event.target === helpDialog) helpDialog.close();
  });
  helpDialog.addEventListener("close", () => { helpLauncher.focus({ preventScroll: true }); });
  viewport?.addEventListener("resize", fitHelpDialog);
  viewport?.addEventListener("scroll", fitHelpDialog);
}
