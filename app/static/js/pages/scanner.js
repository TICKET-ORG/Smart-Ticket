/**
 * Gate scanner: QR pass reading, live camera verification, and the on-page
 * "access granted" confirmation.
 *
 * Stage 01 accepts a pass token typed by hand or read straight from the QR with
 * the camera (jsQR, vendored under /static/vendor). Stage 02 frames the holder
 * and verifies the face automatically through /api/checkin/validate-qr and
 * /api/checkin/verify-face. On a match, a native <dialog> asks the operator to
 * acknowledge the entry before the page resets for the next pass.
 */

import { createLiveFaceOverlay } from "../modules/face-overlay.js";

const COOLDOWN_MS = 2200;
const FALLBACK_INTERVAL_MS = 1800;
const READY_FRAMES_REQUIRED = 2;
const QR_SCAN_INTERVAL_MS = 160;
const QR_MAX_DECODE_WIDTH = 640;

const NON_RETRYABLE_CODES = new Set([
  "TICKET_NOT_FOUND",
  "TICKET_ALREADY_USED",
  "TICKET_CANCELLED",
  "TICKET_NOT_ACTIVE",
  "WRONG_EVENT",
  "EVENT_CANCELLED",
  "CHECKIN_CLOSED",
  "REGISTRATION_NOT_CONFIRMED",
  "NO_ENROLLED_SAMPLES",
  "CONCURRENT_USAGE",
]);

export function initScanner() {
  const root = document.querySelector("[data-gate]");

  if (!root) {
    return;
  }

  const video = root.querySelector("[data-gate-video]");
  const overlayCanvas = root.querySelector("[data-gate-overlay]");
  const placeholder = root.querySelector("[data-gate-placeholder]");
  const startButton = root.querySelector("[data-gate-start]");
  const stopButton = root.querySelector("[data-gate-stop]");
  const status = root.querySelector("[data-gate-status]");
  const notice = root.querySelector("[data-gate-notice]");
  const frame = root.querySelector("[data-gate-frame]");

  const stepPass = document.querySelector("[data-step-pass]");
  const stepFace = document.querySelector("[data-step-face]");
  const stepVerdict = document.querySelector("[data-step-verdict]");
  const passBadge = document.querySelector("[data-pass-badge]");
  const gatePassCard = document.querySelector("[data-gate-pass]");
  const tokenInput = document.querySelector("#scan-token");
  const eventSelect = document.querySelector("#scan-event");
  const scanForm = document.querySelector("[data-scan-form]");

  const qrToggle = document.querySelector("[data-qr-toggle]");
  const qrReader = document.querySelector("[data-qr-reader]");
  const qrVideo = document.querySelector("[data-qr-video]");
  const qrCanvas = document.querySelector("[data-qr-canvas]");
  const qrStatus = document.querySelector("[data-qr-status]");
  const qrStop = document.querySelector("[data-qr-stop]");

  const dialog = document.querySelector("[data-gate-dialog]");
  const dialogHolder = document.querySelector("[data-gate-dialog-holder]");
  const dialogEvent = document.querySelector("[data-gate-dialog-event]");
  const dialogToken = document.querySelector("[data-gate-dialog-token]");
  const dialogTime = document.querySelector("[data-gate-dialog-time]");
  const dialogOk = document.querySelector("[data-gate-dialog-ok]");

  if (!video || !startButton) {
    return;
  }

  let stream = null;
  let overlay = null;
  let fallbackTimer = null;
  let overlayActive = false;
  let isVerifying = false;
  let verdictLocked = false;
  let readyStreak = 0;
  let lastAttemptAt = 0;
  let cachedSession = null;

  let qrStream = null;
  let qrTimer = null;
  let qrContext = null;

  const getPassToken = () =>
    tokenInput?.value?.trim() || root.dataset.passCode?.trim() || "";

  const getSelectedEventId = () =>
    eventSelect?.value?.trim() || root.dataset.selectedEvent?.trim() || "";

  const getPassStatus = () => {
    const token = getPassToken();
    const initialCode = root.dataset.passCode?.trim() || "";
    if (!token || (initialCode && token !== initialCode)) {
      return "";
    }
    return (root.dataset.passStatus || "").trim().toUpperCase();
  };

  const hasVenueMismatch = () => {
    const token = getPassToken();
    const initialCode = root.dataset.passCode?.trim() || "";
    const passEvent = root.dataset.passEvent?.trim() || "";
    const selectedEvent = getSelectedEventId();
    if (!token || (initialCode && token !== initialCode) || !passEvent || !selectedEvent) {
      return false;
    }
    return passEvent !== selectedEvent;
  };

  const setStatus = (message, tone = "") => {
    if (!status) {
      return;
    }
    status.textContent = message;
    if (tone) {
      status.dataset.tone = tone;
    } else {
      delete status.dataset.tone;
    }
  };

  const setFrameLive = (live) => {
    frame?.classList.toggle("scan-frame--live", Boolean(live));
  };

  const updateStepper = (passState, faceState, verdictState) => {
    if (stepPass) stepPass.dataset.state = passState;
    if (stepFace) stepFace.dataset.state = faceState;
    if (stepVerdict) stepVerdict.dataset.state = verdictState;
  };

  const updatePassBadge = (label, tone) => {
    if (!passBadge) {
      return;
    }
    const badge = document.createElement("span");
    badge.className = `badge badge--${tone}`;
    badge.textContent = label;
    passBadge.replaceChildren(badge);
  };

  const showNotice = (text, tone = "info") => {
    if (!notice) {
      return;
    }
    notice.className = `alert alert--${tone}`;
    const span = notice.querySelector("span");
    if (span) {
      span.textContent = text;
    }
    notice.removeAttribute("hidden");
  };

  const hideNotice = () => {
    notice?.setAttribute("hidden", "");
  };

  const clearFallbackTimer = () => {
    if (fallbackTimer !== null) {
      window.clearInterval(fallbackTimer);
      fallbackTimer = null;
    }
  };

  const stopStream = () => {
    clearFallbackTimer();
    overlay?.stop();
    overlay = null;
    overlayActive = false;
    stream?.getTracks().forEach((track) => track.stop());
    stream = null;
    video.srcObject = null;
    video.hidden = true;
    setFrameLive(false);
    placeholder?.removeAttribute("hidden");
    startButton.hidden = false;
    if (stopButton) {
      stopButton.hidden = true;
    }
  };

  // QR reader -------------------------------------------------------

  const setQrStatus = (message, tone = "") => {
    if (!qrStatus) {
      return;
    }
    qrStatus.textContent = message;
    if (tone) {
      qrStatus.dataset.tone = tone;
    } else {
      delete qrStatus.dataset.tone;
    }
  };

  const stopQrScanner = () => {
    if (qrTimer !== null) {
      window.clearTimeout(qrTimer);
      qrTimer = null;
    }
    qrStream?.getTracks().forEach((track) => track.stop());
    qrStream = null;
    if (qrVideo) {
      qrVideo.srcObject = null;
    }
    if (qrReader) {
      qrReader.hidden = true;
    }
    if (qrToggle) {
      qrToggle.hidden = false;
      qrToggle.setAttribute("aria-expanded", "false");
    }
  };

  const acceptQrToken = (raw) => {
    const token = (raw || "").trim();
    if (!token) {
      return;
    }

    stopQrScanner();
    if (tokenInput) {
      tokenInput.value = token;
    }
    resetVerificationState();
    setStatus(`Token read from QR: ${token}`, "ready");

    if (scanForm?.requestSubmit) {
      scanForm.requestSubmit();
    } else {
      scanForm?.submit();
    }
  };

  const readQrFrame = () => {
    if (!qrStream || !qrVideo || !qrCanvas || qrVideo.readyState < 2) {
      return;
    }

    const sourceWidth = qrVideo.videoWidth;
    const sourceHeight = qrVideo.videoHeight;
    if (!sourceWidth || !sourceHeight) {
      return;
    }

    const scale = Math.min(1, QR_MAX_DECODE_WIDTH / sourceWidth);
    const width = Math.round(sourceWidth * scale);
    const height = Math.round(sourceHeight * scale);

    if (qrCanvas.width !== width) {
      qrCanvas.width = width;
    }
    if (qrCanvas.height !== height) {
      qrCanvas.height = height;
    }

    qrContext ||= qrCanvas.getContext("2d", { willReadFrequently: true });
    qrContext.drawImage(qrVideo, 0, 0, width, height);

    const pixels = qrContext.getImageData(0, 0, width, height);
    const found = window.jsQR(pixels.data, width, height, {
      inversionAttempts: "dontInvert",
    });

    if (!found?.data) {
      return;
    }

    acceptQrToken(found.data);
  };

  const scheduleQrRead = () => {
    qrTimer = window.setTimeout(() => {
      qrTimer = null;
      if (!qrStream) {
        return;
      }

      try {
        readQrFrame();
      } catch {
        setQrStatus("QR reader error — type the token by hand instead.", "error");
      }

      if (qrStream) {
        scheduleQrRead();
      }
    }, QR_SCAN_INTERVAL_MS);
  };

  const startQrScanner = async () => {
    if (qrStream) {
      return;
    }

    if (!qrVideo) {
      return;
    }

    if (typeof window.jsQR !== "function") {
      showNotice(
        "The QR reader could not load. Type the token by hand, or reload the page.",
        "warning",
      );
      return;
    }

    if (!navigator.mediaDevices?.getUserMedia) {
      showNotice(
        "This browser cannot reach a camera. Type the token by hand instead.",
        "warning",
      );
      return;
    }

    // Only one camera stream at a time: release the face camera first.
    stopStream();
    clearFallbackTimer();
    verdictLocked = false;

    if (qrReader) {
      qrReader.hidden = false;
    }
    if (qrToggle) {
      qrToggle.hidden = true;
      qrToggle.setAttribute("aria-expanded", "true");
    }
    setQrStatus("Requesting camera access…");

    try {
      qrStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "environment",
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });

      qrVideo.srcObject = qrStream;
      await qrVideo.play();

      setQrStatus("Point the pass QR inside the frame.", "ready");
      scheduleQrRead();
    } catch (error) {
      stopQrScanner();
      setQrStatus(friendlyCameraError(error), "error");
      showNotice(friendlyCameraError(error), "warning");
    }
  };

  // Granted confirmation --------------------------------------------

  const resetForNextPass = () => {
    stopStream();
    stopQrScanner();
    verdictLocked = false;
    cachedSession = null;
    readyStreak = 0;
    lastAttemptAt = 0;

    if (tokenInput) {
      tokenInput.value = "";
    }
    root.dataset.passCode = "";
    root.dataset.passStatus = "";
    root.dataset.passEvent = "";
    gatePassCard?.setAttribute("hidden", "");

    updateStepper("active", "idle", "idle");
    hideNotice();
    setStatus("Ready for the next pass — type a token or scan a QR.", "ready");

    // Drop the consumed token from the URL so a refresh cannot revive it.
    if (window.history?.replaceState) {
      const params = new URLSearchParams();
      const eventId = getSelectedEventId();
      if (eventId) {
        params.set("event", eventId);
      }
      const query = params.toString();
      window.history.replaceState({}, "", window.location.pathname + (query ? `?${query}` : ""));
    }

    tokenInput?.focus();
  };

  const showGrantedDialog = ({ holder, eventTitle, token, time }) => {
    if (!dialog) {
      return;
    }

    if (dialogHolder) {
      dialogHolder.textContent = holder || "Pass holder";
    }
    if (dialogEvent) {
      dialogEvent.textContent = eventTitle || "";
    }
    if (dialogToken) {
      dialogToken.textContent = token || "—";
    }
    if (dialogTime) {
      dialogTime.textContent = time || new Date().toLocaleTimeString();
    }

    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  };

  const closeGrantedDialog = () => {
    if (!dialog?.open) {
      return;
    }
    if (typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.removeAttribute("open");
    }
  };

  dialog?.addEventListener("close", resetForNextPass);
  dialog?.addEventListener("click", (event) => {
    // Clicking the backdrop (the dialog element itself) dismisses the card.
    if (event.target === dialog) {
      closeGrantedDialog();
    }
  });
  dialogOk?.addEventListener("click", closeGrantedDialog);

  const resetVerificationState = () => {
    cachedSession = null;
    verdictLocked = false;
    readyStreak = 0;
    lastAttemptAt = 0;
    hideNotice();
    const hasToken = Boolean(getPassToken());
    updateStepper(hasToken ? "done" : "active", hasToken ? "active" : "idle", "idle");
  };

  const captureFrame = () => {
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const context = canvas.getContext("2d");
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.85);
  };

  const ensureSession = async (qrToken, eventId, forceRefresh = false) => {
    if (
      !forceRefresh &&
      cachedSession &&
      cachedSession.token === qrToken &&
      cachedSession.eventId === eventId
    ) {
      return { valid: true, sessionId: cachedSession.sessionId };
    }

    const res = await fetch("/api/checkin/validate-qr", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        qr_token: qrToken,
        event_id: eventId || null,
      }),
    });
    const data = await res.json().catch(() => ({}));

    if (!res.ok || !data.valid) {
      return {
        valid: false,
        message: data.message || data.detail || "Pass validation failed.",
        failureCode: data.failure_code,
      };
    }

    cachedSession = {
      sessionId: data.session_id,
      token: qrToken,
      eventId,
    };
    return { valid: true, sessionId: data.session_id };
  };

  const handleEntryDenial = (message, failureCode = "") => {
    setStatus(`ACCESS DENIED — ${message}`, "error");
    showNotice(`ACCESS DENIED — ${message}`, "danger");
    if (NON_RETRYABLE_CODES.has(failureCode)) {
      verdictLocked = true;
      cachedSession = null;
      updateStepper("done", "idle", "done");
    }
  };

  const checkEntryPreconditions = () => {
    const checkinState = (root.dataset.checkinState || "open").trim().toLowerCase();
    if (checkinState && checkinState !== "open") {
      return {
        ok: false,
        lock: true,
        message:
          checkinState === "closed"
            ? "Check-in for this event has already closed."
            : "Check-in for this event has not opened yet.",
      };
    }

    const passStatus = getPassStatus();
    if (passStatus === "USED" || passStatus === "CANCELLED") {
      return {
        ok: false,
        lock: true,
        message: `This pass is ${passStatus} and cannot be admitted.`,
      };
    }
    if (hasVenueMismatch()) {
      return {
        ok: false,
        lock: true,
        message: "Pass does not belong to the selected gate venue.",
      };
    }
    return { ok: true };
  };

  const verifyLiveFrame = async (forceRefreshSession = false) => {
    if (!stream || isVerifying || verdictLocked || !video.videoWidth || dialog?.open) {
      return;
    }

    const now = Date.now();
    if (!forceRefreshSession && now - lastAttemptAt < COOLDOWN_MS) {
      return;
    }

    const qrToken = getPassToken();
    if (!qrToken) {
      lastAttemptAt = now;
      setStatus("Enter or look up a pass token in Stage 01 first.", "error");
      showNotice(
        "Entry validation blocked: look up or paste a ticket token before scanning a face.",
        "warning",
      );
      return;
    }

    const precheck = checkEntryPreconditions();
    if (!precheck.ok) {
      if (precheck.lock) {
        verdictLocked = true;
      }
      updateStepper("done", "idle", "done");
      setStatus(`ACCESS DENIED — ${precheck.message}`, "error");
      showNotice(`ACCESS DENIED — ${precheck.message}`, "danger");
      return;
    }

    isVerifying = true;
    lastAttemptAt = now;
    readyStreak = 0;

    const eventId = getSelectedEventId();
    updateStepper("done", "active", "idle");
    setStatus("Face detected — validating pass & verifying holder live…", "ready");

    try {
      const sessionRes = await ensureSession(qrToken, eventId, forceRefreshSession);
      if (!sessionRes.valid) {
        handleEntryDenial(sessionRes.message, sessionRes.failureCode);
        return;
      }

      const frameImage = captureFrame();
      const faceRes = await fetch("/api/checkin/verify-face", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionRes.sessionId,
          image_base64: frameImage,
        }),
      });
      const faceData = await faceRes.json().catch(() => ({}));

      if (
        !faceData.authorized &&
        (faceData.failure_code === "SESSION_EXPIRED" ||
          faceData.failure_code === "SESSION_NOT_FOUND")
      ) {
        cachedSession = null;
        if (!forceRefreshSession) {
          isVerifying = false;
          await verifyLiveFrame(true);
          return;
        }
      }

      if (faceRes.ok && faceData.authorized) {
        verdictLocked = true;
        clearFallbackTimer();
        root.dataset.passStatus = "USED";
        updatePassBadge("USED", "danger");
        updateStepper("done", "done", "done");

        const distInfo =
          faceData.owner_distance != null
            ? ` (distance ${faceData.owner_distance} <= ${faceData.threshold})`
            : "";
        const holder = faceData.owner_name || "Holder";
        setStatus(`ACCESS GRANTED — ${holder}${distInfo}`, "ready");
        showNotice(
          `ACCESS GRANTED — ${holder}: ${faceData.message || "Welcome to the venue!"}`,
          "success",
        );

        stopStream();
        showGrantedDialog({
          holder,
          eventTitle: gatePassCard?.querySelector(".gate-pass__title")?.textContent?.trim() || "",
          token: qrToken,
          time: new Date().toLocaleTimeString(),
        });
      } else {
        const msg = faceData.message || faceData.detail || "Face verification failed.";
        handleEntryDenial(msg, faceData.failure_code);
      }
    } catch {
      setStatus("Network error while verifying face. Retrying…", "error");
    } finally {
      isVerifying = false;
    }
  };

  const startCamera = async (isAutoStart = false) => {
    if (stream) {
      return;
    }

    if (!navigator.mediaDevices?.getUserMedia) {
      setStatus(
        "This browser cannot reach a camera. The scanner needs a browser with camera support on localhost or HTTPS.",
        "error",
      );
      return;
    }

    // The face camera and the QR camera share one device.
    stopQrScanner();

    const precheck = checkEntryPreconditions();
    if (!precheck.ok) {
      if (precheck.lock) {
        verdictLocked = true;
      }
      updateStepper("done", "idle", "done");
      setStatus(`Entry blocked — ${precheck.message}`, "error");
      showNotice(`ACCESS DENIED — ${precheck.message}`, "danger");
      return;
    }

    setStatus("Requesting camera access…");

    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: {
          width: { ideal: 1280 },
          height: { ideal: 960 },
          facingMode: "environment",
        },
        audio: false,
      });

      video.srcObject = stream;
      await video.play();

      video.hidden = false;
      setFrameLive(true);
      placeholder?.setAttribute("hidden", "");
      startButton.hidden = true;
      if (stopButton) {
        stopButton.hidden = false;
      }
      if (!verdictLocked) {
        hideNotice();
      }
      setStatus("Live scanner active. Position one face inside the frame.", "ready");

      if (overlayCanvas) {
        createLiveFaceOverlay(video, overlayCanvas, ({ ready, count, message }) => {
          if (!stream || verdictLocked) {
            return;
          }

          if (count > 1) {
            readyStreak = 0;
            setStatus(
              "Multiple faces detected — ensure only one holder is in frame.",
              "error",
            );
            return;
          }

          if (ready && count === 1) {
            readyStreak += 1;
            if (!isVerifying) {
              setStatus(
                readyStreak >= READY_FRAMES_REQUIRED
                  ? "Face locked — verifying automatically…"
                  : message,
                "ready",
              );
            }
            if (readyStreak >= READY_FRAMES_REQUIRED) {
              verifyLiveFrame();
            }
          } else {
            readyStreak = 0;
            if (!isVerifying) {
              setStatus(message, "");
            }
          }
        })
          .then((instance) => {
            if (!stream) {
              instance.stop();
              return;
            }
            overlay = instance;
            overlay.start();
            overlayActive = true;
          })
          .catch(() => {
            if (!stream || verdictLocked) {
              return;
            }
            setStatus(
              "Live scanner active (auto-check mode). Hold steady in front of the camera.",
              "ready",
            );
            clearFallbackTimer();
            fallbackTimer = window.setInterval(() => {
              if (!overlayActive && stream && !isVerifying && !verdictLocked) {
                verifyLiveFrame();
              }
            }, FALLBACK_INTERVAL_MS);
          });
      }
    } catch (error) {
      stopStream();
      if (isAutoStart && (error?.name === "NotAllowedError" || error?.name === "PermissionDeniedError")) {
        setStatus("Pass active. Click Start live camera to verify automatically.");
        return;
      }
      setStatus(friendlyCameraError(error), "error");
    }
  };

  tokenInput?.addEventListener("input", resetVerificationState);
  eventSelect?.addEventListener("change", resetVerificationState);
  startButton.addEventListener("click", () => startCamera(false));
  stopButton?.addEventListener("click", stopStream);
  qrToggle?.addEventListener("click", startQrScanner);
  qrStop?.addEventListener("click", () => {
    stopQrScanner();
    setStatus("QR camera stopped. Type the token, or start the face camera.", "");
  });
  window.addEventListener("pagehide", () => {
    stopStream();
    stopQrScanner();
  });

  const initialPrecheck = checkEntryPreconditions();
  if (!initialPrecheck.ok) {
    verdictLocked = Boolean(initialPrecheck.lock);
    // A closed window is not a verdict on the pass: keep Stage 01 as the
    // active step instead of painting a completed/denied run.
    const windowBlocked = (root.dataset.checkinState || "open") !== "open";
    updateStepper(windowBlocked ? "active" : "done", "idle", windowBlocked ? "idle" : "done");
    showNotice(`Check-in unavailable — ${initialPrecheck.message}`, "danger");
  } else if (getPassStatus() === "ACTIVE" && getPassToken()) {
    startCamera(true);
  }
}

function friendlyCameraError(error) {
  switch (error?.name) {
    case "NotAllowedError":
    case "PermissionDeniedError":
      return "Camera permission was denied. Allow access in the browser, then try again.";
    case "NotFoundError":
    case "DevicesNotFoundError":
      return "No camera was found on this device. The scanner needs a reader camera.";
    case "NotReadableError":
      return "The camera is busy in another app. Close it and try again.";
    default:
      return `Camera could not start: ${error?.message ?? "unknown error"}.`;
  }
}

initScanner();
