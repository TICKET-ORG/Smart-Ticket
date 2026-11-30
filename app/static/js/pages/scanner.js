/**
 * Gate scanner live camera verification.
 *
 * Automatically validates Stage 01 pass eligibility and verifies the framed
 * holder face via /api/checkin/validate-qr and /api/checkin/verify-face without
 * requiring a manual capture click.
 */

import { createLiveFaceOverlay } from "../modules/face-overlay.js";

const COOLDOWN_MS = 2200;
const FALLBACK_INTERVAL_MS = 1800;
const READY_FRAMES_REQUIRED = 2;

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

  const stepPass = document.querySelector("[data-step-pass]");
  const stepFace = document.querySelector("[data-step-face]");
  const stepVerdict = document.querySelector("[data-step-verdict]");
  const passBadge = document.querySelector("[data-pass-badge]");
  const tokenInput = document.querySelector("#scan-token");
  const eventSelect = document.querySelector("#scan-event");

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
    placeholder?.removeAttribute("hidden");
    startButton.hidden = false;
    if (stopButton) {
      stopButton.hidden = true;
    }
  };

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
    if (!stream || isVerifying || verdictLocked || !video.videoWidth) {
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

      const frame = captureFrame();
      const faceRes = await fetch("/api/checkin/verify-face", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionRes.sessionId,
          image_base64: frame,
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
  window.addEventListener("pagehide", stopStream);

  const initialPrecheck = checkEntryPreconditions();
  if (!initialPrecheck.ok) {
    verdictLocked = Boolean(initialPrecheck.lock);
    updateStepper("done", "idle", "done");
    showNotice(`ACCESS DENIED — ${initialPrecheck.message}`, "danger");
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
