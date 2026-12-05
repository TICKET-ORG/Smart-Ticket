"""Biometric facial recognition pipeline mirroring 01_hog_knn_pso_experiment.ipynb."""

from app.biometrics.pipeline import BiometricPipeline, biometric_pipeline, inference_engine
from app.biometrics.s1_detection import (
    decode_base64_image,
    decode_image_from_bytes,
    encode_image_to_base64,
    face_detector,
    validate_face_quality,
)
from app.biometrics.s2_preprocessing import (
    convert_to_grayscale,
    normalize_lighting,
    preprocess_face,
    resize_face,
)
from app.biometrics.s3_hog_features import HOGFeatureExtractor, hog_extractor
from app.biometrics.s4_knn_matching import FaceKNNClassifier, FeatureGallery, default_gallery
from app.biometrics.s5_pso_calibration import (
    ModelArtifactManager,
    ParticleSwarmOptimizer,
    ThresholdCalibrator,
    model_manager,
    threshold_calibrator,
)

__all__ = [
    "BiometricPipeline",
    "biometric_pipeline",
    "inference_engine",
    "decode_base64_image",
    "decode_image_from_bytes",
    "encode_image_to_base64",
    "face_detector",
    "validate_face_quality",
    "convert_to_grayscale",
    "normalize_lighting",
    "preprocess_face",
    "resize_face",
    "HOGFeatureExtractor",
    "hog_extractor",
    "FaceKNNClassifier",
    "FeatureGallery",
    "default_gallery",
    "ModelArtifactManager",
    "ParticleSwarmOptimizer",
    "ThresholdCalibrator",
    "model_manager",
    "threshold_calibrator",
]
