"""
Unified Biometric Pipeline (Stages 1 -> 2 -> 3 -> 4 -> 5).

Overall role in the system:
This is the single entry point used by enrollment, gate check-in, and CV Lab.
It connects all 5 stages in order:
- Stage 1 (s1_detection): Decode image, detect face, check quality, crop ROI.
- Stage 2 (s2_preprocessing): Grayscale, 128x128 resize, histogram equalization.
- Stage 3 (s3_hog_features): Extract 8,100-d L2-normalized HOG feature vector.
- Stage 4 (s4_knn_matching): Match against enrolled gallery using Euclidean KNN.
- Stage 5 (s5_pso_calibration): Load active k and threshold from active_model.json.
"""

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


# Menyambung tahap 1-5: deteksi -> preprocessing -> HOG -> KNN -> keputusan.
class BiometricPipeline:
    """
    Main orchestrator that runs face feature extraction and identity verification.
    """

    # Siapkan mesin pencocok, lalu muat gallery + setelan dari disk.
    def __init__(self) -> None:
        """Initialize KNN classifier and load active model settings & gallery."""
        self.knn = FaceKNNClassifier(k=settings.knn_default_k)
        self.active_threshold = settings.recognition_threshold
        self.refresh_model()

    # Muat ulang setelan (k, threshold) dan semua wajah terdaftar.
    def refresh_model(self) -> None:
        """
        Reload active parameters (k, threshold) from active_model.json (or config defaults)
        and re-fit KNN using all current face vectors in default_gallery.
        """
        model_info = model_manager.get_active_model_info()
        self.knn.k = int(model_info.get("knn", {}).get("k", settings.knn_default_k))
        self.active_threshold = float(
            model_info.get("threshold", settings.recognition_threshold)
        )

        features, labels = default_gallery.get_all()
        if len(labels) > 0:
            self.knn.fit(features, labels)

    # Tahap 1-3 sekaligus: base64 -> deteksi -> quality check -> 128x128 -> 8100 angka.
    def extract_face_descriptor(
        self, image_data: str, require_quality_check: bool = True
    ) -> Dict[str, Any]:
        """
        Run Stages 1 to 3 on one base64 camera image:
        decode -> detect face -> quality check -> crop ROI -> preprocess -> 8,100-d HOG.

        Shared by:
        - enrollment_service (to enroll new participant face samples)
        - cv_lab (to inspect pipeline stages)
        - verify_claimed_identity (to verify a live gate frame)

        Output:
            Dict with ok=True, image, box, roi, and features (8,100-d vector),
            or ok=False with failure_code and reason.
        """
        # Stage 1A: Decode base64 image from browser.
        image, err = decode_base64_image(image_data)
        if image is None:
            return {
                "ok": False,
                "failure_code": "INVALID_IMAGE",
                "reason": f"Image decoding error: {err}",
                "details": {},
            }

        # Stage 1B: Detect faces and validate image quality.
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

        # Stage 1C: Crop face ROI with padding.
        roi = face_detector.extract_face_roi(image, boxes[0])

        # Stage 2: Grayscale + 128x128 resize + histogram equalization.
        preprocessed = preprocess_face(roi, target_size=settings.target_face_size)

        # Stage 3: Extract 8,100-d L2-normalized HOG feature vector.
        hog_features, _ = hog_extractor.extract_features(preprocessed)

        return {
            "ok": True,
            "image": image,
            "box": boxes[0],
            "roi": roi,
            "features": hog_features,
        }

    # Keputusan akhir: wajah di kamera milik pemilik tiket atau bukan.
    def verify_claimed_identity(
        self,
        image_data: str,
        claimed_user_id: str,
    ) -> Dict[str, Any]:
        """
        Verify if the person in front of the gate camera matches the ticket owner.

        Steps:
        1. Extract 8,100-d HOG vector from live camera frame (Stages 1-3).
        2. Refresh KNN gallery and run open-set KNN search (Stage 4).
        3. Measure Euclidean distance specifically to claimed_user_id's enrolled faces.
        4. Grant access ONLY if BOTH conditions pass:
           - KNN matches claimed_user_id (predicted label or nearest neighbor)
           - owner_distance <= active_threshold (Stage 5 threshold)

        Output:
            Dict with verified (bool), reason, failure_code, owner_distance, threshold, confidence.
        """
        start_time = time.time()

        # Run Stages 1-3 to get live face descriptor.
        extracted = self.extract_face_descriptor(image_data, require_quality_check=True)
        if not extracted["ok"]:
            return {
                "verified": False,
                "reason": extracted["reason"],
                "failure_code": extracted["failure_code"],
                "details": extracted.get("details", {}),
            }

        hog_features = extracted["features"]

        # Ensure KNN has the latest enrolled faces and threshold.
        self.refresh_model()
        if not self.knn.is_fitted():
            return {
                "verified": False,
                "reason": "System facial gallery is currently uninitialized",
                "failure_code": "GALLERY_EMPTY",
                "details": {},
            }

        # Stage 4: Run KNN classification and compute distance to claimed owner.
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

        # Stage 5 decision check: distance must be within threshold AND identity must match.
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


# Shared global pipeline instance (inference_engine kept as alias).
biometric_pipeline = BiometricPipeline()
inference_engine = biometric_pipeline
