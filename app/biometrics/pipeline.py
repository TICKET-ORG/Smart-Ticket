"""Unified biometric pipeline (s1 -> s2 -> s3 -> s4 -> s5) for enrollment, check-in, and CV Lab."""

import time
from typing import Any, Dict

from app.biometrics.s1_detection import (
    decode_base64_image,
    face_detector,
    validate_face_quality,
)
from app.biometrics.s2_preprocessing import preprocess_face
from app.biometrics.s3_hog_features import hog_extractor
from app.biometrics.s4_knn_matching import FaceKNNClassifier, default_gallery
from app.biometrics.s5_pso_calibration import model_manager
from app.config import settings


class BiometricPipeline:
    """Coordinates face detection, preprocessing, HOG extraction, KNN matching, and PSO params."""

    def __init__(self) -> None:
        self.knn = FaceKNNClassifier(k=settings.knn_default_k)
        self.active_threshold = settings.recognition_threshold
        self.refresh_model()

    def refresh_model(self) -> None:
        """Reloads active PSO parameters (if calibrated) and gallery features into KNN."""
        model_info = model_manager.get_active_model_info()
        self.knn.k = int(model_info.get("knn", {}).get("k", settings.knn_default_k))
        self.active_threshold = float(
            model_info.get("threshold", settings.recognition_threshold)
        )

        features, labels = default_gallery.get_all()
        if len(labels) > 0:
            self.knn.fit(features, labels)

    def extract_face_descriptor(
        self, image_data: str, require_quality_check: bool = True
    ) -> Dict[str, Any]:
        """Runs Stages 1-3: decode -> detect -> quality check -> preprocess -> 8100-d HOG."""
        image, err = decode_base64_image(image_data)
        if image is None:
            return {
                "ok": False,
                "failure_code": "INVALID_IMAGE",
                "reason": f"Image decoding error: {err}",
                "details": {},
            }

        boxes = face_detector.detect_faces(image)
        if require_quality_check:
            quality = validate_face_quality(image, boxes)
            if not quality["passed"]:
                return {
                    "ok": False,
                    "failure_code": "QUALITY_CHECK_FAILED",
                    "reason": quality["reason"],
                    "details": quality.get("details", {}),
                }
        elif len(boxes) == 0:
            return {
                "ok": False,
                "failure_code": "QUALITY_CHECK_FAILED",
                "reason": "No face detected in the image. Please face the camera directly.",
                "details": {"faces_found": 0},
            }

        roi = face_detector.extract_face_roi(image, boxes[0])
        preprocessed = preprocess_face(roi, target_size=settings.target_face_size)
        hog_features, _ = hog_extractor.extract_features(preprocessed)

        return {
            "ok": True,
            "image": image,
            "box": boxes[0],
            "roi": roi,
            "features": hog_features,
        }

    def verify_claimed_identity(
        self,
        image_data: str,
        claimed_user_id: str,
    ) -> Dict[str, Any]:
        """Verifies a live frame against the claimed ticket owner's enrolled gallery samples."""
        start_time = time.time()

        extracted = self.extract_face_descriptor(image_data, require_quality_check=True)
        if not extracted["ok"]:
            return {
                "verified": False,
                "reason": extracted["reason"],
                "failure_code": extracted["failure_code"],
                "details": extracted.get("details", {}),
            }

        hog_features = extracted["features"]

        self.refresh_model()
        if not self.knn.is_fitted():
            return {
                "verified": False,
                "reason": "System facial gallery is currently uninitialized",
                "failure_code": "GALLERY_EMPTY",
                "details": {},
            }

        knn_res = self.knn.predict_with_distances(hog_features)
        claimed_dist_res = self.knn.compute_distance_to_claimed_user(
            hog_features, claimed_user_id
        )
        latency_ms = (time.time() - start_time) * 1000

        if not claimed_dist_res["has_enrolled_samples"]:
            return {
                "verified": False,
                "reason": "Ticket owner has not completed facial enrollment",
                "failure_code": "NO_ENROLLED_SAMPLES",
                "latency_ms": latency_ms,
                "details": {},
            }

        owner_distance = claimed_dist_res["min_distance"]
        predicted_user_id = knn_res["predicted_label"]

        within_threshold = owner_distance <= self.active_threshold
        nearest_neighbor_id = (
            knn_res["neighbor_labels"][0] if knn_res["neighbor_labels"] else None
        )
        identity_matches = (predicted_user_id == claimed_user_id) or (
            nearest_neighbor_id == claimed_user_id
        )

        if identity_matches and within_threshold:
            return {
                "verified": True,
                "reason": "Facial verification successful: identity matched",
                "failure_code": None,
                "owner_distance": float(round(owner_distance, 4)),
                "threshold": float(self.active_threshold),
                "confidence": float(round(knn_res["confidence_score"], 4)),
                "latency_ms": latency_ms,
                "details": {
                    "predicted_id": predicted_user_id,
                    "claimed_id": claimed_user_id,
                    "neighbor_distances": knn_res["neighbor_distances"],
                },
            }

        failure_reason = "Face does not match the ticket owner"
        if not within_threshold:
            failure_reason = (
                f"Face distance ({owner_distance:.3f}) exceeds threshold ({self.active_threshold:.3f})"
            )
        elif not identity_matches:
            failure_reason = "Face classified as a different identity"

        return {
            "verified": False,
            "reason": failure_reason,
            "failure_code": "IDENTITY_MISMATCH",
            "owner_distance": float(round(owner_distance, 4)),
            "threshold": float(self.active_threshold),
            "confidence": float(round(knn_res["confidence_score"], 4)),
            "latency_ms": latency_ms,
            "details": {
                "predicted_id": predicted_user_id,
                "claimed_id": claimed_user_id,
                "neighbor_distances": knn_res["neighbor_distances"],
            },
        }


biometric_pipeline = BiometricPipeline()
inference_engine = biometric_pipeline
