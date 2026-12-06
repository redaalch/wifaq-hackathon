const helpTopics = document.querySelector("[data-help-topics]");
const helpQuestion = document.querySelector("[data-help-question]");
const helpThread = document.querySelector("[data-help-thread]");
const helpStatus = document.querySelector("[data-help-status]");
const helpError = document.querySelector("[data-help-error]");
const helpInput = helpQuestion.elements.question;
const helpButtons = [...helpTopics.querySelectorAll("button"), helpQuestion.querySelector("button")];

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
  return turn;
}

async function askForHelp(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form, event.submitter);
  helpError.hidden = true;
  helpButtons.forEach(button => { button.disabled = true; });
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
    const reply = appendHelpTurn(result.source === "gemini" ? "Wifaq Help · Gemini" : "Wifaq guide", result.answer);
    if (form === helpQuestion) helpInput.value = "";
    reply.scrollIntoView({ block: "nearest" });
  } catch {
    helpError.textContent = "The question could not be sent. Try again.";
    helpError.hidden = false;
  } finally {
    helpStatus.textContent = "";
    helpButtons.forEach(button => { button.disabled = false; });
  }
}

helpTopics.addEventListener("submit", askForHelp);
helpQuestion.addEventListener("submit", askForHelp);
