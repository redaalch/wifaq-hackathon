const scanner = document.querySelector("[data-handoff-scan]");

if (scanner && typeof window.jsQR === "function") {
  const controls = scanner.querySelector(".handoff-scan-controls");
  const start = scanner.querySelector("[data-camera-start]");
  const stop = scanner.querySelector("[data-camera-stop]");
  const photo = scanner.querySelector("[data-qr-photo]");
  const video = scanner.querySelector("video");
  const status = scanner.querySelector("[data-scan-status]");
  const input = scanner.querySelector('input[name="code"]');
  const context = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const cameraAvailable = Boolean(navigator.mediaDevices?.getUserMedia);
  let stream;
  let timer;
  let scanAttempt = 0;

  function readCode(source, width, height, maxSize) {
    const scale = Math.min(1, maxSize / Math.max(width, height));
    const canvasWidth = Math.max(1, Math.round(width * scale));
    const canvasHeight = Math.max(1, Math.round(height * scale));
    if (context.canvas.width !== canvasWidth || context.canvas.height !== canvasHeight) {
      context.canvas.width = canvasWidth;
      context.canvas.height = canvasHeight;
    }
    context.drawImage(source, 0, 0, canvasWidth, canvasHeight);
    const frame = context.getImageData(0, 0, canvasWidth, canvasHeight);
    return window.jsQR(frame.data, canvasWidth, canvasHeight, { inversionAttempts: "dontInvert" })?.data;
  }

  function showScannedCode(value) {
    const match = /^WIFAQ-HANDOFF:([0-9a-f-]{36}):([A-HJ-NP-Z2-9]{12})$/.exec(value);
    if (!match) {
      status.textContent = "Use a Wifaq delivery QR.";
      return;
    }
    if (match[1] !== scanner.dataset.handoffScan) {
      status.textContent = "This QR belongs to a different order.";
      return;
    }
    input.value = match[2].match(/.{4}/g).join("-");
    status.textContent = "Code found. Choose Check in to record the handoff.";
    input.focus();
  }

  function stopCamera() {
    scanAttempt++;
    window.clearInterval(timer);
    stream?.getTracks().forEach(track => track.stop());
    stream = undefined;
    video.srcObject = null;
    video.hidden = true;
    stop.hidden = true;
    start.disabled = false;
    start.hidden = !cameraAvailable;
  }

  start.addEventListener("click", async () => {
    const attempt = ++scanAttempt;
    input.value = "";
    start.disabled = true;
    stop.hidden = false;
    status.textContent = "Opening camera…";
    try {
      const granted = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 960 } },
        audio: false,
      });
      if (attempt !== scanAttempt) {
        granted.getTracks().forEach(track => track.stop());
        return;
      }
      stream = granted;
      video.srcObject = stream;
      video.hidden = false;
      start.hidden = true;
      await video.play();
      if (attempt !== scanAttempt) return;
      status.textContent = "Point the camera at the supplier’s QR.";
      timer = window.setInterval(() => {
        if (video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !video.videoWidth) return;
        const value = readCode(video, video.videoWidth, video.videoHeight, 720);
        if (value) {
          stopCamera();
          showScannedCode(value);
        }
      }, 200);
    } catch {
      if (attempt !== scanAttempt) return;
      stopCamera();
      status.textContent = "Camera unavailable. Use a QR photo or type the code.";
    }
  });

  stop.addEventListener("click", () => {
    stopCamera();
    status.textContent = "Camera stopped.";
  });
  window.addEventListener("pagehide", stopCamera);

  photo.addEventListener("change", async () => {
    const file = photo.files[0];
    photo.value = "";
    if (!file) return;
    stopCamera();
    input.value = "";
    const attempt = scanAttempt;
    if (file.size > 12 * 1024 * 1024) {
      status.textContent = "Choose a QR photo of 12 MB or less.";
      return;
    }
    const url = URL.createObjectURL(file);
    try {
      const image = new Image();
      image.src = url;
      await image.decode();
      if (attempt !== scanAttempt) return;
      const value = readCode(image, image.naturalWidth, image.naturalHeight, 1024);
      if (value) showScannedCode(value);
      else status.textContent = "No QR found. Try a clearer photo or type the code.";
    } catch {
      if (attempt === scanAttempt) status.textContent = "Couldn’t read that photo. Try another image or type the code.";
    } finally {
      URL.revokeObjectURL(url);
    }
  });

  if (context) {
    controls.hidden = false;
    start.hidden = !cameraAvailable;
  }
}
