"""
Intermediate Pipeline Visualization Helper for CV Lab.

Overall role in the system:
Generates base64 images for every visual step of the biometric pipeline
(bounding box, cropped ROI, 128x128 grayscale, equalized face, Gx/Gy gradients,
gradient magnitude, orientation angle, and HOG visualization) so it can be
displayed in the CV Lab inspection UI.
"""

from typing import Any, Dict, Tuple

import cv2
import numpy as np

from app.biometrics.s1_detection import encode_image_to_base64, face_detector
from app.biometrics.s2_preprocessing import (
    convert_to_grayscale,
    normalize_lighting,
    resize_face,
)
from app.biometrics.s3_hog_features import hog_extractor


# Bangun gambar tiap tahap (ROI, abu-abu, gradien, HOG) untuk layar CV Lab.
# Draws every pipeline step and summarizes the face vector.
# CV Lab must show how a face becomes 8,100 numbers and catch bad input.
# Reuses the real Stage 1-3 functions so the pictures match production.
# Returns base64 images and a feature_summary.
def generate_pipeline_visualizations(
    bgr_image: np.ndarray,
    box: Tuple[int, int, int, int],
) -> Dict[str, Any]:
    """
    Compute visual images and feature statistics for all preprocessing + HOG stages.

    Inputs:
        bgr_image: Full OpenCV BGR image.
        box: Detected face bounding box (x, y, w, h).
    Output:
        Dict of base64-encoded stage images and summary stats of the 8,100-d HOG vector.
    """
    # 1. Draw green bounding box on original image.
    # Draw on a copy; keep the original.
    annotated = bgr_image.copy()
    x, y, w, h = box
    cv2.rectangle(annotated, (x, y), (x + w, y + h), (0, 255, 0), 2)
    cv2.putText(
        annotated,
        "Face Detected",
        (x, max(20, y - 10)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (0, 255, 0),
        2,
    )
    b64_annotated = encode_image_to_base64(annotated)

    # 2. Crop face ROI with 10% padding.
    # Use the same crop as production.
    roi = face_detector.extract_face_roi(bgr_image, box)
    b64_roi = encode_image_to_base64(roi)

    # 3. Convert to grayscale and resize to 128x128.
    # Use the same grayscale step.
    gray_roi = convert_to_grayscale(roi)
    resized_gray = resize_face(gray_roi, target_size=128)
    b64_gray = encode_image_to_base64(cv2.cvtColor(resized_gray, cv2.COLOR_GRAY2BGR))

    # 4. Apply histogram equalization for lighting normalization.
    # Use the same light fix as production.
    equalized = normalize_lighting(resized_gray)
    b64_equalized = encode_image_to_base64(cv2.cvtColor(equalized, cv2.COLOR_GRAY2BGR))

    # 5. Compute manual gradients (Gx, Gy, magnitude, orientation) and color-map them.
    # Show the gradients HOG uses.
    grads = hog_extractor.compute_gradients_manual(equalized)
    gx_norm = cv2.normalize(grads["gx"], None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    gy_norm = cv2.normalize(grads["gy"], None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    mag_norm = cv2.normalize(grads["magnitude"], None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    ori_norm = (grads["orientation"] / 180.0 * 255.0).astype(np.uint8)

    b64_gx = encode_image_to_base64(cv2.applyColorMap(gx_norm, cv2.COLORMAP_JET))
    b64_gy = encode_image_to_base64(cv2.applyColorMap(gy_norm, cv2.COLORMAP_JET))
    b64_mag = encode_image_to_base64(cv2.applyColorMap(mag_norm, cv2.COLORMAP_INFERNO))
    b64_ori = encode_image_to_base64(cv2.applyColorMap(ori_norm, cv2.COLORMAP_HSV))

    # 6. Extract 8,100-d HOG vector + visual HOG edge representation.
    # Use the same HOG step.
    features, hog_img = hog_extractor.extract_features(equalized, visualize=True)
    if hog_img is not None:
        hog_norm = cv2.normalize(hog_img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
        b64_hog = encode_image_to_base64(cv2.applyColorMap(hog_norm, cv2.COLORMAP_HOT))
    else:
        b64_hog = ""

    # 7. Compute summary statistics of the 8,100-d feature vector.
    # Summarize the vector for a quick check.
    feature_summary = {
        "dimension": int(len(features)),
        "min": float(np.min(features)),
        "max": float(np.max(features)),
        "mean": float(np.mean(features)),
        "std": float(np.std(features)),
        "sparsity_zeros_pct": float(np.mean(features == 0) * 100),
        "first_20_values": [round(float(v), 4) for v in features[:20]],
    }

    return {
        "annotated_image": b64_annotated,
        "roi_image": b64_roi,
        "gray_image": b64_gray,
        "equalized_image": b64_equalized,
        "gx_image": b64_gx,
        "gy_image": b64_gy,
        "magnitude_image": b64_mag,
        "orientation_image": b64_ori,
        "hog_image": b64_hog,
        "feature_summary": feature_summary,
    }
