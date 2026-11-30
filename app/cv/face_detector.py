import os
from typing import Any, List, Optional, Tuple
import cv2
import numpy as np
from app.config import settings

mp: Any = None
mp_python: Any = None
mp_vision: Any = None

try:
    import mediapipe as mp  # type: ignore[import-not-found]
    from mediapipe.tasks import python as mp_python  # type: ignore[import-not-found]
    from mediapipe.tasks.python import vision as mp_vision  # type: ignore[import-not-found]
    HAS_MEDIAPIPE = True
except ImportError:
    HAS_MEDIAPIPE = False


class FaceDetector:
    def __init__(
        self,
        model_path: Optional[str] = None,
        min_confidence: float = 0.5,
    ):
        self.model_path = model_path or settings.face_detector_model_path
        self.mp_detector: Any = None
        self.cascade: Optional[cv2.CascadeClassifier] = None

        # 1. Utamakan MediaPipe BlazeFace (.tflite)
        if HAS_MEDIAPIPE and os.path.exists(self.model_path):
            try:
                base_options = mp_python.BaseOptions(model_asset_path=self.model_path)
                options = mp_vision.FaceDetectorOptions(
                    base_options=base_options,
                    min_detection_confidence=min_confidence,
                )
                self.mp_detector = mp_vision.FaceDetector.create_from_options(options)
            except Exception:
                self.mp_detector = None

        # 2. Siapkan Haar Cascade sebagai fallback aman jika model/mediapipe gagal
        haarcascades_dir = getattr(getattr(cv2, "data", None), "haarcascades", "")
        default_path = os.path.join(
            haarcascades_dir, "haarcascade_frontalface_default.xml"
        )
        self.cascade = cv2.CascadeClassifier(default_path)

    def detect_faces(self, image: np.ndarray, **kwargs) -> List[Tuple[int, int, int, int]]:
        """Mengembalikan daftar bounding box (x, y, w, h) dalam koordinat piksel."""
        if self.mp_detector is not None:
            try:
                # MediaPipe membutuhkan format RGB
                rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                result = self.mp_detector.detect(mp_image)

                img_h, img_w = image.shape[:2]
                boxes: List[Tuple[int, int, int, int]] = []
                for det in result.detections:
                    bbox = det.bounding_box
                    x = max(0, int(bbox.origin_x))
                    y = max(0, int(bbox.origin_y))
                    w = min(img_w - x, int(bbox.width))
                    h = min(img_h - y, int(bbox.height))
                    if w > 0 and h > 0:
                        boxes.append((x, y, w, h))
                return boxes
            except RuntimeError:
                # Disable incompatible TFLite model (e.g. 2304 vs 896 num_boxes) and fall back
                self.mp_detector = None

        # Fallback Haar Cascade
        if self.cascade is None:
            return []
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
        faces = self.cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]

    def extract_face_roi(
        self,
        image: np.ndarray,
        box: Tuple[int, int, int, int],
        padding_ratio: float = 0.1,
    ) -> np.ndarray:
        x, y, w, h = box
        img_h, img_w = image.shape[:2]
        pad_x, pad_y = int(w * padding_ratio), int(h * padding_ratio)
        return image[
            max(0, y - pad_y) : min(img_h, y + h + pad_y),
            max(0, x - pad_x) : min(img_w, x + w + pad_x),
        ]


face_detector = FaceDetector(
    min_confidence=settings.face_detection_min_confidence
)