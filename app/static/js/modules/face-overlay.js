// app/static/js/modules/face-overlay.js
//
// Advisory framing guide for the camera pages. Detects *where* a face is and
// draws a live bounding box so the person can line up; it never decides *who*
// the face belongs to and never blocks capture if the detector fails.

const BUNDLE_URL =
  "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";
const WASM_ROOT =
  "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";

// MediaPipe Tasks FaceDetector expects the 896-box short-range model.
// (blaze_face_full_range_sparse.tflite outputs 2304 boxes and fails with RET_CHECK 2304 vs. 896.)
const MODEL_CANDIDATES = [
  "/static/models/blaze_face_short_range.tflite",
  "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite",
];

async function createCompatibleDetector(FaceDetector, vision) {
  let lastError = null;

  for (const modelUrl of MODEL_CANDIDATES) {
    if (modelUrl.startsWith("/")) {
      try {
        const head = await fetch(modelUrl, { method: "HEAD" });
        if (!head.ok) {
          continue;
        }
      } catch {
        continue;
      }
    }

    for (const delegate of ["GPU", "CPU"]) {
      try {
        return await FaceDetector.createFromOptions(vision, {
          baseOptions: { modelAssetPath: modelUrl, delegate },
          runningMode: "VIDEO",
          minDetectionConfidence: 0.5,
        });
      } catch (err) {
        lastError = err;
      }
    }
  }

  throw lastError || new Error("No compatible BlazeFace model could be loaded.");
}

export async function createLiveFaceOverlay(video, canvas, onStateChange) {
  if (!video || !canvas) {
    throw new Error("The face overlay needs a video and a canvas element.");
  }

  const { FaceDetector, FilesetResolver } = await import(BUNDLE_URL);
  const vision = await FilesetResolver.forVisionTasks(WASM_ROOT);
  const detector = await createCompatibleDetector(FaceDetector, vision);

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
      onStateChange?.({ ready: false, count: 0, message: "Camera ready (framing guide unavailable)." });
      return;
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    let ready = false;
    let message = "No face detected — position your face in frame";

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
      message = ready ? "Face detected — ready to capture" : "Move closer and center your face";

      ctx.strokeStyle = ready ? "#22c55e" : "#eab308";
      ctx.lineWidth = 3;
      ctx.strokeRect(box.originX, box.originY, box.width, box.height);
    } else if (detections.length > 1) {
      message = "Multiple faces detected — one person at a time";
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
