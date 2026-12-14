"""
Stage 3 of Biometric Pipeline: HOG (Histogram of Oriented Gradients) Feature Extraction.

Overall role in the system:
Converts a 128x128 grayscale face image into a fixed-length numeric vector (8,100 numbers)
that captures facial shape and edge directions (eyes, nose, jawline), then scales it
to unit length (L2 norm = 1.0) for reliable Euclidean distance comparison in Stage 4.
"""

from typing import Dict, Optional, Tuple

import cv2
import numpy as np
from skimage.feature import hog

from app.config import settings


# Ubah wajah 128x128 jadi 8100 angka: arah garis & bayangan per kotak kecil.
# Turns a 128x128 grayscale face into an 8,100-number HOG vector.
# Raw pixels change with light and position; HOG captures edge patterns.
# Builds histograms per 8x8 cell, groups 2x2 blocks, then L2-normalizes.
class HOGFeatureExtractor:
    """
    Extracts 8,100-dimensional HOG descriptors from 128x128 grayscale face images.
    """

    # Setelan HOG dari app/config.py + hitung dimensi hasil yang diharapkan.
    # Stores HOG settings and computes the expected vector length.
    # The gallery and KNN expect 8,100 numbers.
    # Derives cells, blocks, and values per block from the settings.
    def __init__(
        self,
        orientations: int = 9,
        pixels_per_cell: Tuple[int, int] = (8, 8),
        cells_per_block: Tuple[int, int] = (2, 2),
        block_norm: str = "L2-Hys",
        target_size: int = 128,
    ):
        """
        Store HOG parameters and calculate expected output vector size:
        - Image 128x128 divided into 8x8 cells = 16x16 cells.
        - Sliding 2x2 cell blocks = 15x15 = 225 blocks.
        - Each block has 2*2*9 = 36 histogram values.
        - Total = 225 * 36 = 8,100 numbers.
        """
        self.orientations = orientations
        self.pixels_per_cell = pixels_per_cell
        self.cells_per_block = cells_per_block
        self.block_norm = block_norm
        self.target_size = target_size

        cells_x = target_size // pixels_per_cell[0]
        cells_y = target_size // pixels_per_cell[1]
        blocks_x = cells_x - cells_per_block[0] + 1
        blocks_y = cells_y - cells_per_block[1] + 1
        self.expected_dim = (
            blocks_x * blocks_y * (cells_per_block[0] * cells_per_block[1]) * orientations
        )

    # Inti HOG: cell 8x8, 9 arah, normalisasi L2-Hys -> 8100 angka panjang 1.0.
    # Builds the normalized HOG vector for one face.
    # This is the only input KNN and PSO see, so it must be stable.
    # Resizes if needed, runs skimage HOG, then divides by the L2 norm.
    # Returns (features, hog_image); the image is only made when asked.
    def extract_features(
        self,
        preprocessed_gray: np.ndarray,
        visualize: bool = False,
    ) -> Tuple[np.ndarray, Optional[np.ndarray]]:
        """
        Compute the 8,100-d HOG feature vector from a 128x128 grayscale face.

        Input:
            preprocessed_gray: 128x128 grayscale image from Stage 2.
            visualize: If True, also returns a HOG edge visualization image (used in CV Lab / Notebook).
        Output:
            (features, hog_image):
                - features: 1D float32 unit vector of length 8,100.
                - hog_image: Visual HOG map if visualize=True, else None.
        """
        # Safety resize in case caller passed a non-128x128 image.
        # Resize if the input is not 128x128.
        if preprocessed_gray.shape != (self.target_size, self.target_size):
            preprocessed_gray = cv2.resize(
                preprocessed_gray,
                (self.target_size, self.target_size),
                interpolation=cv2.INTER_LINEAR,
            )

        # Compute cell histograms and block-normalized HOG descriptor.
        # CV Lab asks for the image; production skips it.
        if visualize:
            # Compute HOG and a picture of it.
            features, hog_image = hog(
                preprocessed_gray,
                orientations=self.orientations,
                pixels_per_cell=self.pixels_per_cell,
                cells_per_block=self.cells_per_block,
                block_norm=self.block_norm,
                visualize=True,
            )
        else:
            features = hog(  # cell 8x8 x 9 arah, diblok 2x2 -> 8.100 angka
                preprocessed_gray,
                orientations=self.orientations,
                pixels_per_cell=self.pixels_per_cell,
                cells_per_block=self.cells_per_block,
                block_norm=self.block_norm,
                visualize=False,
            )
            hog_image = None

        # Global L2 unit normalization: scales vector so ||features||_2 == 1.0.
        # This ensures Euclidean distance stays in a consistent range [0, 2].
        features = features.astype(np.float32)
        # Unit length keeps distances comparable.
        norm = float(np.linalg.norm(features))
        # Avoid dividing by zero on a black image.
        if norm > 1e-7:
            features = features / norm

        return features, hog_image

    # Hitung Gx/Gy/magnitudo/orientasi manual: untuk gambar CV Lab,
    # bukan bagian dari vektor fitur yang disimpan.
    # Computes Gx, Gy, strength, and direction for CV Lab.
    # These pictures explain HOG but are not saved as features.
    # Uses simple 1D kernels, then atan2 and sqrt.
    # Returns a dict with gx, gy, magnitude, and orientation.
    def compute_gradients_manual(self, gray_image: np.ndarray) -> Dict[str, np.ndarray]:
        """
        Manually compute pixel gradients (Gx, Gy), magnitude, and orientation angle.
        Used for educational visualization in CV Lab and the research notebook.

        Input:
            gray_image: 2D grayscale face image.
        Output:
            Dict containing 'gx', 'gy', 'magnitude', and 'orientation' (0 to 180 degrees).
        """
        img_float = gray_image.astype(np.float32)

        # 1D derivative kernels: right minus left (Gx), bottom minus top (Gy).
        kernel_x = np.array([[-1, 0, 1]], dtype=np.float32)
        kernel_y = np.array([[-1], [0], [1]], dtype=np.float32)

        gx = cv2.filter2D(img_float, -1, kernel_x)
        gy = cv2.filter2D(img_float, -1, kernel_y)

        # Edge strength and unsigned angle [0, 180) degrees.
        magnitude = np.sqrt(gx**2 + gy**2)
        orientation = np.mod(np.arctan2(gy, gx) * (180.0 / np.pi), 180.0)

        return {
            "gx": gx,
            "gy": gy,
            "magnitude": magnitude,
            "orientation": orientation,
        }


# Shared global HOG extractor configured from app/config.py settings.
hog_extractor = HOGFeatureExtractor(
    orientations=settings.hog_orientations,
    pixels_per_cell=(settings.hog_pixels_per_cell, settings.hog_pixels_per_cell),
    cells_per_block=(settings.hog_cells_per_block, settings.hog_cells_per_block),
    block_norm=settings.hog_block_norm,
    target_size=settings.target_face_size,
)
