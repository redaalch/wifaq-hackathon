(() => {
  const menu = document.querySelector("[data-account-menu]");
  if (!menu || typeof HTMLDialogElement === "undefined") return;

  const trigger = menu.querySelector("summary");
  const panel = menu.querySelector(".account-menu-panel");
  const heading = panel.querySelector(".account-menu-heading");
  const actions = panel.querySelector("[data-account-actions]");
  const confirmation = panel.querySelector("[data-account-confirm]");
  const close = panel.querySelector("[data-close-account]");
  const signOut = panel.querySelector("[data-ask-signout]");
  const cancel = panel.querySelector("[data-cancel-signout]");
  const dialog = document.createElement("dialog");
  const scrim = document.createElement("div");
  const motion = window.matchMedia("(prefers-reduced-motion: no-preference)");
  dialog.id = "account-menu-dialog";
  dialog.className = "account-menu-dialog";
  scrim.className = "account-menu-scrim";
  scrim.setAttribute("aria-hidden", "true");
  panel.replaceWith(dialog);
  dialog.append(scrim, panel);
  trigger.setAttribute("aria-controls", dialog.id);
  trigger.setAttribute("aria-haspopup", "dialog");
  close.hidden = false;
  signOut.hidden = false;
  cancel.hidden = false;
  confirmation.querySelector("h2").hidden = false;
  let openedByPointer = false;
  let closeTimer;
  let drag;

  function showConfirmation(show) {
    actions.hidden = show;
    confirmation.hidden = !show;
    dialog.setAttribute("aria-labelledby", show ? "account-signout-title" : "account-menu-title");
  }

  function cancelClose() {
    window.clearTimeout(closeTimer);
    delete dialog.dataset.closing;
  }

  function resetDrag() {
    const pointer = drag?.pointer;
    drag = undefined;
    if (pointer !== undefined && heading.hasPointerCapture(pointer)) {
      heading.releasePointerCapture(pointer);
    }
    delete dialog.dataset.dragging;
    panel.style.removeProperty("transform");
    scrim.style.removeProperty("opacity");
  }

  function closeDialog(animate) {
    if (!dialog.open) return;
    if (!animate || !motion.matches) {
      dialog.close();
      return;
    }
    if (dialog.hasAttribute("data-closing")) return;
    dialog.dataset.motion = "";
    dialog.dataset.closing = "";
    const duration = parseFloat(getComputedStyle(dialog).getPropertyValue("--account-exit-duration"));
    // A transition can be skipped when the sheet is already past its exit position.
    closeTimer = window.setTimeout(() => dialog.close(), duration + 35);
  }

  function dragTo(offset) {
    panel.style.transform = `translateY(${offset}px)`;
    scrim.style.opacity = String(1 - Math.max(0, offset) / drag.height);
  }

  showConfirmation(false);
  trigger.addEventListener("click", event => { openedByPointer = event.detail > 0; });
  menu.addEventListener("toggle", () => {
    if (!menu.open || dialog.open) return;
    dialog.toggleAttribute("data-motion", openedByPointer && motion.matches);
    dialog.showModal();
    (actions.querySelector("a") || close).focus({preventScroll: true});
  });
  close.addEventListener("click", event => closeDialog(event.detail > 0));
  scrim.addEventListener("click", () => closeDialog(true));
  panel.addEventListener("transitionend", event => {
    if (event.target === panel && event.propertyName === "transform" && dialog.hasAttribute("data-closing")) {
      dialog.close();
    }
  });
  dialog.addEventListener("close", () => {
    cancelClose();
    resetDrag();
    menu.open = false;
    showConfirmation(false);
    trigger.focus({preventScroll: true});
  });

  heading.addEventListener("pointerdown", event => {
    if (drag || !event.isPrimary || event.button !== 0 || event.target.closest("button")) return;
    // Catch the current position if the sheet is opening, snapping back, or closing.
    const transform = getComputedStyle(panel).transform;
    const offset = transform === "none" ? 0 : new DOMMatrixReadOnly(transform).m42;
    const height = panel.offsetHeight;
    if (!height) return;
    event.preventDefault();
    cancelClose();
    dialog.dataset.dragging = "";
    drag = {
      pointer: event.pointerId, height, offset,
      origin: event.clientY - offset,
      start: event.clientY, lastY: event.clientY, lastTime: event.timeStamp,
      velocity: 0,
    };
    heading.setPointerCapture(event.pointerId);
    dragTo(offset);
  });
  heading.addEventListener("pointermove", event => {
    if (drag?.pointer !== event.pointerId) return;
    const distance = event.clientY - drag.origin;
    drag.offset = distance < 0 ? distance * .2 : Math.min(distance, drag.height);
    const elapsed = event.timeStamp - drag.lastTime;
    if (elapsed > 0) drag.velocity = (event.clientY - drag.lastY) / elapsed;
    drag.lastY = event.clientY;
    drag.lastTime = event.timeStamp;
    dragTo(drag.offset);
  });
  heading.addEventListener("pointerup", event => {
    if (drag?.pointer !== event.pointerId) return;
    const travel = event.clientY - drag.start;
    const flick = travel > 16 && event.timeStamp - drag.lastTime < 90 && drag.velocity > .5;
    const shouldClose = (travel > 8 && drag.offset > drag.height * .4) || flick;
    dialog.toggleAttribute("data-motion", motion.matches);
    if (shouldClose) closeDialog(true);
    resetDrag();
  });
  function cancelDrag(event) {
    if (drag?.pointer !== event.pointerId) return;
    dialog.toggleAttribute("data-motion", motion.matches);
    resetDrag();
  }
  heading.addEventListener("pointercancel", cancelDrag);
  heading.addEventListener("lostpointercapture", cancelDrag);
  motion.addEventListener("change", event => {
    if (!event.matches && dialog.hasAttribute("data-closing")) closeDialog(false);
  });

  signOut.addEventListener("click", () => {
    showConfirmation(true);
    cancel.focus({preventScroll: true});
  });
  cancel.addEventListener("click", () => {
    showConfirmation(false);
    signOut.focus({preventScroll: true});
  });
})();
