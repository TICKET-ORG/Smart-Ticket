// app/static/js/modules/face-overlay.js
//
// Framing guide for the camera pages. It detects *where* a face is and draws a
// box so the person can line up; it never decides *who* the face belongs to and
// never returns a match.
//
// NOT WIRED YET. The pages currently show a plain camera preview, because the
// detector fails on the bundled model ("num_boxes" mismatch between the model
// and the tasks-vision bundle). Fix that pair before importing this module; when
// it does work, treat it as advisory and keep the capture button independent of
// the detection result. Everything below already degrades instead of throwing.

const BUNDLE_URL = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";
const WASM_ROOT = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";
const MODEL_URL = "/static/models/blaze_face_full_range_sparse.tflite";

export async function createLiveFaceOverlay(video, canvas, onStateChange) {
  if (!video || !canvas) {
    throw new Error("The face overlay needs a video and a canvas element.");
  }

  // Fail early when the model asset has not been installed, instead of asking
  // the detector to fetch a 404.
  const model = await fetch(MODEL_URL, { method: "HEAD" });
  if (!model.ok) {
    throw new Error("The face model asset is not installed.");
  }

  const { FaceDetector, FilesetResolver } = await import(BUNDLE_URL);
  const vision = await FilesetResolver.forVisionTasks(WASM_ROOT);
  const detector = await FaceDetector.createFromOptions(vision, {
    baseOptions: { modelAssetPath: MODEL_URL, delegate: "GPU" },
    runningMode: "VIDEO",
    minDetectionConfidence: 0.5,
  });

  const ctx = canvas.getContext("2d");
  let rafId = null;
  let lastVideoTime = -1;

  const stop = () => {
    if (rafId) {
      cancelAnimationFrame(rafId);
    }
    rafId = null;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    canvas.hidden = true;
  };

  const drawLoop = () => {
    rafId = requestAnimationFrame(drawLoop);

    if (video.hidden || video.readyState < 2 || video.currentTime === lastVideoTime) {
      return;
    }
    lastVideoTime = video.currentTime;

    if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
    }

    let detections = [];
    try {
      detections = detector.detectForVideo(video, performance.now()).detections || [];
    } catch {
      stop();
      onStateChange?.({ ready: false, count: 0, message: "Framing guide stopped." });
      return;
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    let ready = false;
    let message = "No face detected";

    if (detections.length === 1) {
      const box = detections[0].boundingBox;
      const cx = box.originX + box.width / 2;
      const cy = box.originY + box.height / 2;
      const sizeOk =
        box.width >= canvas.width * 0.12 && box.height >= canvas.height * 0.12;
      const centered =
        cx >= canvas.width * 0.15 &&
        cx <= canvas.width * 0.85 &&
        cy >= canvas.height * 0.15 &&
        cy <= canvas.height * 0.85;

      ready = sizeOk && centered;
      message = ready ? "Face in frame" : "Move closer and centre your face";

      ctx.strokeStyle = ready ? "#22c55e" : "#eab308";
      ctx.lineWidth = 3;
      ctx.strokeRect(box.originX, box.originY, box.width, box.height);
    } else if (detections.length > 1) {
      message = "More than one face — one person at a time";
      ctx.strokeStyle = "#ef4444";
      ctx.lineWidth = 3;
      for (const detection of detections) {
        const box = detection.boundingBox;
        ctx.strokeRect(box.originX, box.originY, box.width, box.height);
      }
    }

    onStateChange?.({ ready, count: detections.length, message });
  };

  return {
    start() {
      canvas.hidden = false;
      if (!rafId) {
        drawLoop();
      }
    },
    stop,
  };
}
