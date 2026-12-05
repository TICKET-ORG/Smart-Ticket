"""Stage 1: Image decoding, face detection (MediaPipe BlazeFace / Haar fallback), and quality checks."""

import base64
import os
import re
from typing import Any, Dict, List, Optional, Tuple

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


def decode_image_from_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
    """Decodes raw image bytes into an OpenCV BGR numpy array."""
    if not image_bytes:
        return None
    nparr = np.frombuffer(image_bytes, np.uint8)
    return cv2.imdecode(nparr, cv2.IMREAD_COLOR)


def decode_base64_image(data_url_or_b64: str) -> Tuple[Optional[np.ndarray], Optional[str]]:
    """Decodes a base64 string or data URL into an OpenCV BGR image."""
    if not data_url_or_b64:
        return None, "Empty image data received"

    match = re.match(r"^data:image/([a-zA-Z0-9\+\-\.]+);base64,(.+)$", data_url_or_b64)
    b64_str = match.group(2) if match else data_url_or_b64

    try:
        image_bytes = base64.b64decode(b64_str)
    except Exception as exc:
        return None, f"Failed to base64-decode image: {exc}"

    image = decode_image_from_bytes(image_bytes)
    if image is None:
        return None, "Decoded bytes could not be parsed as a valid image"

    return image, None


def encode_image_to_base64(image: np.ndarray, ext: str = ".jpg") -> str:
    """Encodes an OpenCV image to base64 data URI string."""
    success, buffer = cv2.imencode(ext, image)
    if not success:
        return ""
    b64_data = base64.b64encode(buffer).decode("utf-8")
    mime = "image/png" if ext.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64,{b64_data}"


class FaceDetector:
    """Detects facial bounding boxes using MediaPipe BlazeFace with Haar Cascade fallback."""

    def __init__(
        self,
        model_path: Optional[str] = None,
        min_confidence: float = 0.5,
    ):
        self.model_path = model_path or settings.face_detector_model_path
        self.mp_detector: Any = None
        self.cascade: Optional[cv2.CascadeClassifier] = None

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

        haarcascades_dir = getattr(getattr(cv2, "data", None), "haarcascades", "")
        default_path = os.path.join(
            haarcascades_dir, "haarcascade_frontalface_default.xml"
        )
        self.cascade = cv2.CascadeClassifier(default_path)

    def detect_faces(self, image: np.ndarray, **kwargs) -> List[Tuple[int, int, int, int]]:
        """Returns a list of bounding boxes (x, y, w, h) in pixel coordinates."""
        if self.mp_detector is not None:
            try:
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
                self.mp_detector = None

        if self.cascade is None:
            return []
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
        faces = self.cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
        )
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]

    def extract_face_roi(
        self,
        image: np.ndarray,
        box: Tuple[int, int, int, int],
        padding_ratio: float = 0.1,
    ) -> np.ndarray:
        """Crops the detected face region with optional margin padding."""
        x, y, w, h = box
        img_h, img_w = image.shape[:2]
        pad_x, pad_y = int(w * padding_ratio), int(h * padding_ratio)
        return image[
            max(0, y - pad_y) : min(img_h, y + h + pad_y),
            max(0, x - pad_x) : min(img_w, x + w + pad_x),
        ]


def check_blur(gray_image: np.ndarray, min_variance: float = 40.0) -> Tuple[bool, float]:
    """Computes variance of the Laplacian to estimate focus/blur."""
    laplacian = cv2.Laplacian(gray_image, cv2.CV_64F)
    variance = float(laplacian.var())
    return (variance >= min_variance), variance


def check_brightness(
    gray_image: np.ndarray, min_mean: float = 30.0, max_mean: float = 235.0
) -> Tuple[bool, float]:
    """Checks if average lighting intensity is within acceptable range."""
    mean_val = float(np.mean(gray_image))
    is_ok = min_mean <= mean_val <= max_mean
    return is_ok, mean_val


def check_face_position(
    box: Tuple[int, int, int, int],
    frame_shape: Tuple[int, int],
) -> Tuple[bool, str]:
    """Validates that face is reasonably positioned and sized inside the frame."""
    h_frame, w_frame = frame_shape[:2]
    x, y, w, h = box

    if w < (w_frame * 0.1) or h < (h_frame * 0.1):
        return False, "Face is too far from camera"

    cx = x + w / 2.0
    cy = y + h / 2.0
    if not (0.1 * w_frame <= cx <= 0.9 * w_frame and 0.1 * h_frame <= cy <= 0.9 * h_frame):
        return False, "Face is too close to the edge of the camera"

    return True, "Face position is good"


def validate_face_quality(
    image: np.ndarray,
    detected_boxes: List[Tuple[int, int, int, int]],
) -> Dict[str, Any]:
    """Runs full image quality check suite: face count, position, blur, and brightness."""
    if len(detected_boxes) == 0:
        return {
            "passed": False,
            "reason": "No face detected in the frame",
            "details": {"faces_found": 0},
        }
    if len(detected_boxes) > 1:
        return {
            "passed": False,
            "reason": "Multiple faces detected. Please ensure only one person is in frame",
            "details": {"faces_found": len(detected_boxes)},
        }

    box = detected_boxes[0]
    pos_ok, pos_msg = check_face_position(box, image.shape)
    if not pos_ok:
        return {
            "passed": False,
            "reason": pos_msg,
            "details": {"box": box},
        }

    x, y, w, h = box
    face_roi = image[y : y + h, x : x + w]
    gray_roi = (
        cv2.cvtColor(face_roi, cv2.COLOR_BGR2GRAY)
        if len(face_roi.shape) == 3
        else face_roi
    )

    sharp_ok, lap_var = check_blur(gray_roi)
    if not sharp_ok:
        return {
            "passed": False,
            "reason": f"Image is too blurry (sharpness score: {lap_var:.1f}). Hold camera steady",
            "details": {"sharpness": lap_var},
        }

    bright_ok, bright_val = check_brightness(gray_roi)
    if not bright_ok:
        reason = (
            "Lighting is too dark"
            if bright_val < 30.0
            else "Lighting is too bright / washed out"
        )
        return {
            "passed": False,
            "reason": f"{reason} (brightness: {bright_val:.1f}). Adjust your light",
            "details": {"brightness": bright_val},
        }

    return {
        "passed": True,
        "reason": "Image quality is optimal",
        "details": {
            "faces_found": 1,
            "box": box,
            "sharpness": lap_var,
            "brightness": bright_val,
        },
    }


face_detector = FaceDetector(
    min_confidence=settings.face_detection_min_confidence
)
