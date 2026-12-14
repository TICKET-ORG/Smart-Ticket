"""
Stage 1 of Biometric Pipeline: Image Loading, Face Detection, and Quality Validation.

Overall role in the system:
1. Converts raw base64/byte image data from the browser camera into an OpenCV image.
2. Finds where the face is located in the image (bounding box: x, y, width, height).
3. Checks if the image is good enough (exactly 1 face, centered, sharp, good lighting).
4. Crops just the face area (ROI) to pass into Stage 2 (preprocessing).
"""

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

# Try loading MediaPipe; if not installed, we will use OpenCV Haar Cascade instead.
try:
    import mediapipe as mp  # type: ignore[import-not-found]
    from mediapipe.tasks import python as mp_python  # type: ignore[import-not-found]
    from mediapipe.tasks.python import vision as mp_vision  # type: ignore[import-not-found]

    HAS_MEDIAPIPE = True
except ImportError:
    HAS_MEDIAPIPE = False


# Byte gambar mentah -> array piksel BGR siap diolah OpenCV.
# Turns JPEG/PNG bytes into an OpenCV image.
# All later steps need pixels, not compressed bytes.
# Uses cv2.imdecode, which detects the format; returns None if bad.
def decode_image_from_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
    """
    Convert raw image bytes (e.g. from JPEG/PNG file) into an OpenCV BGR image array.

    Input:
        image_bytes: Raw binary data of an image.
    Output:
        OpenCV BGR numpy array, or None if bytes are empty/invalid.
    """
    if not image_bytes:
        return None
    # Wrap raw bytes as a 1D uint8 array, then decode into a 3-channel color image (BGR).
    nparr = np.frombuffer(image_bytes, np.uint8)
    return cv2.imdecode(nparr, cv2.IMREAD_COLOR)


# Pintu masuk semua gambar: data URL / base64 dari browser -> gambar BGR.
# Main image entry: base64 or Data URL -> OpenCV image.
# The webcam sends base64, but the pipeline needs pixels.
# Removes the data-URL prefix, decodes base64, then decodes the bytes.
# Returns (image, None) on success or (None, error) on failure.
def decode_base64_image(data_url_or_b64: str) -> Tuple[Optional[np.ndarray], Optional[str]]:
    """
    Decode a base64 string (or browser Data URL like 'data:image/jpeg;base64,...') into an image.

    Input:
        data_url_or_b64: Base64 string sent from the frontend webcam.
    Output:
        (image, error_message): image is numpy array on success (error is None),
                                or None on failure (with an error description).
    """
    if not data_url_or_b64:
        return None, "Empty image data received"

    # Strip the 'data:image/...;base64,' prefix if the browser included it.
    match = re.match(r"^data:image/([a-zA-Z0-9\+\-\.]+);base64,(.+)$", data_url_or_b64)
    b64_str = match.group(2) if match else data_url_or_b64

    # Convert base64 text back into binary image bytes.
    try:
        image_bytes = base64.b64decode(b64_str)
    except Exception as exc:
        return None, f"Failed to base64-decode image: {exc}"

    # Decode binary bytes into an OpenCV image matrix.
    image = decode_image_from_bytes(image_bytes)
    if image is None:
        return None, "Decoded bytes could not be parsed as a valid image"

    return image, None


# Arah sebaliknya: gambar -> data URL base64 (dipakai CV Lab).
# Turns an OpenCV image into a base64 Data URL.
# CV Lab needs images inside JSON, which cannot hold arrays.
# Encodes with cv2.imencode, then adds the correct MIME prefix.
def encode_image_to_base64(image: np.ndarray, ext: str = ".jpg") -> str:
    """
    Convert an OpenCV image back into a base64 Data URI string so it can be shown in HTML/JSON.

    Input:
        image: OpenCV image array.
        ext: Output format ('.jpg' or '.png').
    Output:
        Base64 Data URI string (e.g. 'data:image/jpeg;base64,...').
    """
    success, buffer = cv2.imencode(ext, image)
    if not success:
        return ""
    b64_data = base64.b64encode(buffer).decode("utf-8")
    mime = "image/png" if ext.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64,{b64_data}"


# Pembungkus dua mesin deteksi: MediaPipe BlazeFace, cadangan Haar Cascade.
# Finds faces and crops the face area from a frame.
# Detection tools differ per machine, so callers need one API.
# Tries MediaPipe first, then falls back to OpenCV Haar.
class FaceDetector:
    """
    Finds face locations in an image.
    Uses MediaPipe BlazeFace (.tflite) first, and safely falls back to OpenCV Haar Cascade
    if the MediaPipe model is unavailable or incompatible.
    """

    # Disiapkan sekali saat server start: pilih model, siapkan cadangan.
    # Sets up MediaPipe and the Haar fallback.
    # Loading models per frame is slow and can fail.
    # Loads the .tflite model if possible, and always prepares Haar.
    def __init__(
        self,
        model_path: Optional[str] = None,
        min_confidence: float = 0.5,
    ):
        """
        Initialize both MediaPipe detector (primary) and Haar Cascade (backup).
        """
        self.model_path = model_path or settings.face_detector_model_path
        self.mp_detector: Any = None
        self.cascade: Optional[cv2.CascadeClassifier] = None

        # 1. Try loading MediaPipe BlazeFace model from disk.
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

        # 2. Always load OpenCV's built-in frontal face Haar Cascade as a reliable fallback.
        haarcascades_dir = getattr(getattr(cv2, "data", None), "haarcascades", "")
        default_path = os.path.join(
            haarcascades_dir, "haarcascade_frontalface_default.xml"
        )
        self.cascade = cv2.CascadeClassifier(default_path)

    # Cari wajah di gambar -> daftar kotak (x, y, w, h) dalam piksel.
    # Finds all faces and returns boxes as (x, y, w, h).
    # Quality checks and cropping need boxes from one stable API.
    # Runs MediaPipe on RGB, keeps boxes inside the frame, and falls back to Haar.
    # Returns a list of boxes, or an empty list if no face is found.
    def detect_faces(self, image: np.ndarray, **kwargs) -> List[Tuple[int, int, int, int]]:
        """
        Detect all faces in the input image.

        Input:
            image: OpenCV BGR image.
        Output:
            List of bounding boxes [(x, y, w, h), ...] where (x, y) is top-left corner,
            w is width, and h is height in pixels.
        """
        # Try MediaPipe first if initialized.
        # Use MediaPipe if its model loaded.
        if self.mp_detector is not None:
            try:
                # MediaPipe expects RGB channel order, whereas OpenCV uses BGR.
                # MediaPipe needs RGB; OpenCV gives BGR.
                rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                result = self.mp_detector.detect(mp_image)

                img_h, img_w = image.shape[:2]
                boxes: List[Tuple[int, int, int, int]] = []
                # Keep every box inside the frame.
                for det in result.detections:
                    bbox = det.bounding_box
                    # Clamp coordinates so the box stays inside image boundaries.
                    x = max(0, int(bbox.origin_x))
                    y = max(0, int(bbox.origin_y))
                    w = min(img_w - x, int(bbox.width))
                    h = min(img_h - y, int(bbox.height))
                    if w > 0 and h > 0:
                        boxes.append((x, y, w, h))
                return boxes
            # Do not let a broken model stop the scanner.
            except RuntimeError:
                # Disable MediaPipe if runtime fails (e.g. model shape mismatch) and use Haar below.
                self.mp_detector = None

        # Fallback: OpenCV Haar Cascade on grayscale image.
        if self.cascade is None:
            return []
        # Haar works on a grayscale image.
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
        # These settings trade speed for fewer false faces.
        faces = self.cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
        )
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]

    # Potong area wajah + margin 10% agar dagu/dahi tidak hilang.
    # Crops the face area with some padding.
    # HOG should see the face, not the background or clothes.
    # Adds 10% padding per side, keeps it inside the image, then slices.
    def extract_face_roi(
        self,
        image: np.ndarray,
        box: Tuple[int, int, int, int],
        padding_ratio: float = 0.1,
    ) -> np.ndarray:
        """
        Crop only the face Region of Interest (ROI) from the full image.

        Input:
            image: Full OpenCV BGR image.
            box: Detected (x, y, w, h) bounding box.
            padding_ratio: Extra margin around the face (default 10% so chin/forehead aren't cut off).
        Output:
            Cropped BGR image containing just the face.
        """
        x, y, w, h = box
        # Keep padding inside the frame.
        img_h, img_w = image.shape[:2]
        # 10% margin keeps the chin and forehead.
        pad_x, pad_y = int(w * padding_ratio), int(h * padding_ratio)
        # Clamp the crop so it is always valid.
        return image[
            max(0, y - pad_y) : min(img_h, y + h + pad_y),
            max(0, x - pad_x) : min(img_w, x + w + pad_x),
        ]


# Ukur ketajaman: gambar blur punya tepi lemah -> varians Laplacian kecil.
# Checks if the face is sharp enough.
# Blur removes the edges HOG needs and makes matching unreliable.
# Runs the Laplacian and returns (is_sharp, score); higher is sharper.
def check_blur(gray_image: np.ndarray, min_variance: float = 40.0) -> Tuple[bool, float]:
    """
    Check if the face image is sharp enough (not blurry).
    Uses Laplacian variance: blurry images have smooth edges and low variance.

    Output:
        (is_sharp_enough, sharpness_score)
    """
    laplacian = cv2.Laplacian(gray_image, cv2.CV_64F)
    variance = float(laplacian.var())
    return (variance >= min_variance), variance


# Pastikan kecerahan wajah di rentang wajar (tidak gelap, tidak wash out).
# Checks if the face is too dark or too bright.
# Bad light changes pixel values and makes matching less accurate.
# Takes the mean gray value and returns (is_ok, mean) for the 30-235 range.
def check_brightness(
    gray_image: np.ndarray, min_mean: float = 30.0, max_mean: float = 235.0
) -> Tuple[bool, float]:
    """
    Check if lighting is neither too dark (< 30) nor overexposed/too bright (> 235).

    Output:
        (is_lighting_ok, average_brightness)
    """
    mean_val = float(np.mean(gray_image))
    is_ok = min_mean <= mean_val <= max_mean
    return is_ok, mean_val


# Wajah harus cukup besar dan berada di area tengah frame.
# Checks if the face is big enough and near the center.
# Small or edge-cut faces lose detail and make vectors unstable.
# Rejects boxes under 10% of the frame, then checks the center against the middle 80%.
# Returns (is_ok, message) so the UI can guide the user.
def check_face_position(
    box: Tuple[int, int, int, int],
    frame_shape: Tuple[int, int],
) -> Tuple[bool, str]:
    """
    Ensure the face is large enough (>= 10% of frame) and near the center of the camera.

    Output:
        (is_position_ok, message)
    """
    h_frame, w_frame = frame_shape[:2]
    x, y, w, h = box

    # Reject if person is standing too far away.
    # A small face means the person is too far.
    if w < (w_frame * 0.1) or h < (h_frame * 0.1):
        return False, "Face is too far from camera"

    # Reject if face center is too close to the border (risk of cropped face).
    # Use the box center, not the corner.
    cx = x + w / 2.0
    cy = y + h / 2.0
    # Keep the face in the middle 80% of the frame.
    if not (0.1 * w_frame <= cx <= 0.9 * w_frame and 0.1 * h_frame <= cy <= 0.9 * h_frame):
        return False, "Face is too close to the edge of the camera"

    return True, "Face position is good"


# Gerbang kualitas: tepat 1 wajah, posisi wajar, tajam, terang.
# Gagal di sini = proses berhenti, tidak ada yang disimpan.
# One gate for face count, position, sharpness, and light.
# Bad frames would create bad enrollment vectors.
# Needs exactly one face, then runs the position, blur, and light checks.
# Returns passed, reason, and details, and stops at the first failure.
def validate_face_quality(
    image: np.ndarray,
    detected_boxes: List[Tuple[int, int, int, int]],
) -> Dict[str, Any]:
    """
    Run all quality checks before accepting a face for enrollment or gate check-in:
    1. Must have exactly 1 face (0 faces or multiple faces are rejected).
    2. Face must be well-positioned and big enough.
    3. Face must be sharp (not blurry).
    4. Lighting must be balanced (not too dark/bright).

    Output:
        Dict with keys: 'passed' (bool), 'reason' (str), and 'details' (dict).
    """
    # Exactly one face is required.
    if len(detected_boxes) == 0:
        return {
            "passed": False,
            "reason": "No face detected in the frame",
            "details": {"faces_found": 0},
        }
    # More than one face is not allowed.
    if len(detected_boxes) > 1:
        return {
            "passed": False,
            "reason": "Multiple faces detected. Please ensure only one person is in frame",
            "details": {"faces_found": len(detected_boxes)},
        }

    box = detected_boxes[0]
    # Check the position first.
    pos_ok, pos_msg = check_face_position(box, image.shape)
    if not pos_ok:
        return {
            "passed": False,
            "reason": pos_msg,
            "details": {"box": box},
        }

    # Crop face region in grayscale to measure sharpness and brightness only on the face.
    x, y, w, h = box
    # Check the face area, not the background.
    face_roi = image[y : y + h, x : x + w]
    gray_roi = (
        cv2.cvtColor(face_roi, cv2.COLOR_BGR2GRAY)
        if len(face_roi.shape) == 3
        else face_roi
    )

    # Blur ruins HOG edges, so reject it.
    sharp_ok, lap_var = check_blur(gray_roi)
    if not sharp_ok:
        return {
            "passed": False,
            "reason": f"Image is too blurry (sharpness score: {lap_var:.1f}). Hold camera steady",
            "details": {"sharpness": lap_var},
        }

    # Bad light also makes vectors unstable.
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


# Shared global face detector instance used by the pipeline.
face_detector = FaceDetector(
    min_confidence=settings.face_detection_min_confidence
)
