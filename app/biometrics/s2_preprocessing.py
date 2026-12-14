"""
Stage 2 of Biometric Pipeline: Image Preprocessing.

Overall role in the system:
Takes the cropped color face ROI from Stage 1 and standardizes it so every face
has the exact same format before feature extraction:
1. Grayscale conversion (removes color differences).
2. Resize to 128x128 pixels (so HOG always outputs 8,100 features).
3. Histogram equalization (balances dark/bright lighting).
"""

import cv2
import numpy as np


# Tahap 2a: warna -> abu-abu, bobot BT.601 (mata lebih peka hijau).
# Turns a color image into grayscale.
# HOG only needs brightness, and color adds noise from light and camera.
# Uses BT.601 weights and clips the result to 0-255.
def convert_to_grayscale(bgr_image: np.ndarray) -> np.ndarray:
    """
    Convert a 3-channel BGR color image into a 1-channel grayscale image.
    Uses the standard luminance formula: Gray = 0.2989*R + 0.5870*G + 0.1140*B.

    Input:
        bgr_image: Color image array (height, width, 3) or already grayscale (height, width).
    Output:
        2D uint8 grayscale array with pixel values in [0, 255].
    """
    if len(bgr_image.shape) == 2:
        return bgr_image

    # OpenCV stores channels in B, G, R order (not R, G, B).
    b = bgr_image[:, :, 0].astype(np.float32)
    g = bgr_image[:, :, 1].astype(np.float32)
    r = bgr_image[:, :, 2].astype(np.float32)

    gray = 0.2989 * r + 0.5870 * g + 0.1140 * b
    return np.clip(gray, 0, 255).astype(np.uint8)


# Tahap 2b: paksa 128x128 agar jumlah fitur HOG selalu 8100.
# Resizes the face to a fixed 128x128 square.
# HOG output length depends on size, and KNN needs equal lengths.
# Uses bilinear scaling to keep edges smooth.
def resize_face(image: np.ndarray, target_size: int = 128) -> np.ndarray:
    """
    Resize the face image to a fixed square size (default 128x128 pixels)
    using bilinear interpolation so all face vectors have identical dimensions.

    Input:
        image: Grayscale face ROI of any size.
        target_size: Width and height in pixels (default 128).
    Output:
        Resized 128x128 image array.
    """
    return cv2.resize(image, (target_size, target_size), interpolation=cv2.INTER_LINEAR)


# Tahap 2c: ratakan kontras agar tahan beda pencahayaan.
# Spreads brightness values to improve contrast.
# One face under different light should give similar HOG features.
# Uses cv2.equalizeHist, which remaps values from the histogram.
def normalize_lighting(gray_image: np.ndarray) -> np.ndarray:
    """
    Spread out pixel contrast using Histogram Equalization.
    This helps keep facial features visible even under dim or uneven lighting.

    Input:
        gray_image: 2D uint8 grayscale image.
    Output:
        Contrast-normalized 2D uint8 grayscale image.
    """
    return cv2.equalizeHist(gray_image)


# Gabungan 2a->2b->2c: ROI wajah -> 128x128 abu-abu siap masuk HOG.
# Runs the full Stage 2 steps in order.
# Keeping the order here prevents enroll and check from differing.
# Grayscale -> resize -> equalize, then returns a clean 128x128 image.
def preprocess_face(
    bgr_roi: np.ndarray, target_size: int = 128, equalize: bool = True
) -> np.ndarray:
    """
    Run the complete Stage 2 preprocessing sequence on a cropped face ROI:
    Step 1: Convert BGR color image to grayscale.
    Step 2: Resize to 128x128 pixels.
    Step 3: Apply histogram equalization (if equalize=True).

    Input:
        bgr_roi: Cropped color face image from Stage 1.
        target_size: Standard face size (default 128).
        equalize: Whether to apply lighting normalization.
    Output:
        Clean 128x128 grayscale face ready for Stage 3 (HOG extraction).
    """
    # Remove color; HOG uses brightness only.
    gray = convert_to_grayscale(bgr_roi)
    # Fixed size keeps the vector at 8,100 values.
    resized = resize_face(gray, target_size=target_size)
    # Some callers may skip this step.
    if equalize:
        # Balance light before HOG.
        return normalize_lighting(resized)
    return resized
