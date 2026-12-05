"""Stage 3: Histogram of Oriented Gradients (HOG) feature extraction (8,100-d L2 unit vector)."""

from typing import Dict, Optional, Tuple

import cv2
import numpy as np
from skimage.feature import hog

from app.config import settings


class HOGFeatureExtractor:
    """Extracts 8,100-dimensional L2-normalized HOG descriptors from 128x128 grayscale faces."""

    def __init__(
        self,
        orientations: int = 9,
        pixels_per_cell: Tuple[int, int] = (8, 8),
        cells_per_block: Tuple[int, int] = (2, 2),
        block_norm: str = "L2-Hys",
        target_size: int = 128,
    ):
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

    def extract_features(
        self,
        preprocessed_gray: np.ndarray,
        visualize: bool = False,
    ) -> Tuple[np.ndarray, Optional[np.ndarray]]:
        """Extracts fixed-length HOG feature vector from 128x128 grayscale image."""
        if preprocessed_gray.shape != (self.target_size, self.target_size):
            preprocessed_gray = cv2.resize(
                preprocessed_gray,
                (self.target_size, self.target_size),
                interpolation=cv2.INTER_LINEAR,
            )

        if visualize:
            features, hog_image = hog(
                preprocessed_gray,
                orientations=self.orientations,
                pixels_per_cell=self.pixels_per_cell,
                cells_per_block=self.cells_per_block,
                block_norm=self.block_norm,
                visualize=True,
            )
        else:
            features = hog(
                preprocessed_gray,
                orientations=self.orientations,
                pixels_per_cell=self.pixels_per_cell,
                cells_per_block=self.cells_per_block,
                block_norm=self.block_norm,
                visualize=False,
            )
            hog_image = None

        features = features.astype(np.float32)
        norm = float(np.linalg.norm(features))
        if norm > 1e-7:
            features = features / norm

        return features, hog_image

    def compute_gradients_manual(self, gray_image: np.ndarray) -> Dict[str, np.ndarray]:
        """Computes Gx, Gy, magnitude M, and orientation theta for visualization/inspection."""
        img_float = gray_image.astype(np.float32)

        kernel_x = np.array([[-1, 0, 1]], dtype=np.float32)
        kernel_y = np.array([[-1], [0], [1]], dtype=np.float32)

        gx = cv2.filter2D(img_float, -1, kernel_x)
        gy = cv2.filter2D(img_float, -1, kernel_y)
        magnitude = np.sqrt(gx**2 + gy**2)
        orientation = np.mod(np.arctan2(gy, gx) * (180.0 / np.pi), 180.0)

        return {
            "gx": gx,
            "gy": gy,
            "magnitude": magnitude,
            "orientation": orientation,
        }


hog_extractor = HOGFeatureExtractor(
    orientations=settings.hog_orientations,
    pixels_per_cell=(settings.hog_pixels_per_cell, settings.hog_pixels_per_cell),
    cells_per_block=(settings.hog_cells_per_block, settings.hog_cells_per_block),
    block_norm=settings.hog_block_norm,
    target_size=settings.target_face_size,
)
