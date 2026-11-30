// app/static/js/modules/face-overlay.js
import {
  FaceDetector,
  FilesetResolver,
} from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";

const WASM_ROOT =
  "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";
const MODEL_URL = "/static/models/blaze_face_full_range_sparse.tflite";

export async function createLiveFaceOverlay(video, canvas, onStateChange) {
  const vision = await FilesetResolver.forVisionTasks(WASM_ROOT);
  const detector = await FaceDetector.createFromOptions(vision, {
    baseOptions: {
      modelAssetPath: MODEL_URL,
      delegate: "GPU", // otomatis fallback ke CPU jika WebGL tidak tersedia
    },
    runningMode: "VIDEO",
    minDetectionConfidence: 0.5,
  });

  const ctx = canvas.getContext("2d");
  let rafId = null;
  let lastVideoTime = -1;

  const drawLoop = () => {
    rafId = requestAnimationFrame(drawLoop);
    if (video.hidden || video.readyState < 2 || video.currentTime === lastVideoTime) {
      return;
    }
    lastVideoTime = video.currentTime;

    // Sinkronkan ukuran canvas dengan resolusi asli video
    if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
    }

    const result = detector.detectForVideo(video, performance.now());
    const detections = result.detections || [];
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    let ready = false;
    let message = "No face detected";

    if (detections.length === 1) {
      const box = detections[0].boundingBox;
      const cx = box.originX + box.width / 2;
      const cy = box.originY + box.height / 2;
      const sizeOk = box.width >= canvas.width * 0.12 && box.height >= canvas.height * 0.12;
      const centered =
        cx >= canvas.width * 0.15 && cx <= canvas.width * 0.85 &&
        cy >= canvas.height * 0.15 && cy <= canvas.height * 0.85;

      ready = sizeOk && centered;
      message = ready ? "Face locked — ready to capture" : "Move closer and center your face";

      // Gambar bounding box (Hijau jika siap, Kuning jika perlu geser)
      ctx.strokeStyle = ready ? "#22c55e" : "#eab308";
      ctx.lineWidth = 3;
      ctx.strokeRect(box.originX, box.originY, box.width, box.height);
    } else if (detections.length > 1) {
      message = "Multiple faces detected — one person only";
      ctx.strokeStyle = "#ef4444";
      ctx.lineWidth = 3;
      for (const det of detections) {
        const b = det.boundingBox;
        ctx.strokeRect(b.originX, b.originY, b.width, b.height);
      }
    }

    onStateChange?.({ ready, count: detections.length, message });
  };

  return {
    start() {
      canvas.hidden = false;
      if (!rafId) drawLoop();
    },
    stop() {
      if (rafId) cancelAnimationFrame(rafId);
      rafId = null;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      canvas.hidden = true;
    },
  };
}