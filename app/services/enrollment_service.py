"""
Participant Face Enrollment Service.

Overall role in the system:
Handles saving face samples captured from the participant's webcam during enrollment:
1. Calls biometric_pipeline.extract_face_descriptor() (Stages 1-3) to detect, validate,
   preprocess, and extract an 8,100-d HOG vector.
2. Saves the cropped face ROI image on disk (storage/private_faces/).
3. Records FaceProfile, FaceSample, and FaceFeature metadata in the database.
4. Adds the 8,100-d vector + user_id into default_gallery (X, y) and refreshes KNN.
5. Marks enrollment as COMPLETED once >= 3 valid samples and user consent are given.
"""

from datetime import datetime
import os
from typing import Any, Dict
import uuid

import cv2
from sqlalchemy.orm import Session

from app.biometrics.pipeline import biometric_pipeline
from app.biometrics.s4_knn_matching import default_gallery
from app.config import settings
from app.domain.models import EnrollmentStatus, FaceFeature, FaceProfile, FaceSample


def save_sample_and_extract_feature(
    db: Session,
    user_id: str,
    image_b64: str,
    pose_label: str,
) -> Dict[str, Any]:
    """
    Process, quality-check, store, and extract HOG features for one enrollment frame.

    Inputs:
        db: Active database session.
        user_id: Logged-in participant's ID (used as label y in the gallery).
        image_b64: Base64 webcam frame from the browser.
        pose_label: Requested pose name (e.g. 'Frontal', 'Slight left').
    Output:
        Dict with success status, sample_id, total_samples count, and message.
    """
    # Step 1: Run Stages 1-3 (decode, detect face, quality check, preprocess, HOG 8,100-d).
    extracted = biometric_pipeline.extract_face_descriptor(image_b64, require_quality_check=True)
    if not extracted["ok"]:
        return {
            "success": False,
            "message": extracted["reason"],
            "details": extracted.get("details", {}),
        }

    roi = extracted["roi"]
    features = extracted["features"]

    # Step 2: Find existing FaceProfile or create a new PENDING one for this participant.
    profile = db.query(FaceProfile).filter(FaceProfile.user_id == user_id).first()
    if not profile:
        profile = FaceProfile(
            user_id=user_id,
            enrollment_status=EnrollmentStatus.PENDING,
            feature_version="v1.0",
        )
        db.add(profile)
        db.flush()

    # Step 3: Save the cropped face ROI image privately on disk.
    sample_id = str(uuid.uuid4())
    img_filename = f"{user_id}_{sample_id}.jpg"
    img_path = os.path.join(settings.private_faces_dir, img_filename)
    os.makedirs(settings.private_faces_dir, exist_ok=True)
    cv2.imwrite(img_path, roi)

    # Step 4: Save sample and feature metadata rows in the database.
    sample = FaceSample(
        id=sample_id,
        profile_id=profile.id,
        image_reference=img_filename,
        pose_label=pose_label,
        quality_status="PASSED",
        created_at=datetime.utcnow(),
    )
    db.add(sample)
    db.flush()

    feature_ref = f"{sample_id}_hog.npy"
    face_feature = FaceFeature(
        sample_id=sample.id,
        feature_reference=feature_ref,
        feature_version="v1.0",
        created_at=datetime.utcnow(),
    )
    db.add(face_feature)
    db.commit()

    # Step 5: Store the 8,100-d vector (X) and user_id (y) into default_gallery and refresh KNN.
    default_gallery.add_features(user_id, sample.id, features)
    biometric_pipeline.refresh_model()

    total_samples = db.query(FaceSample).filter(FaceSample.profile_id == profile.id).count()

    return {
        "success": True,
        "sample_id": sample.id,
        "pose_label": pose_label,
        "total_samples": total_samples,
        "message": "Sample captured and feature vector extracted successfully",
    }


def complete_user_enrollment(db: Session, user_id: str, consent: bool) -> FaceProfile:
    """
    Finalize a participant's facial enrollment after checking consent and sample count.

    Inputs:
        db: Active database session.
        user_id: Participant ID.
        consent: Must be True (biometric consent checkbox).
    Output:
        Updated FaceProfile with enrollment_status=COMPLETED.
    """
    if not consent:
        raise ValueError("Consent for biometric data processing is required")

    profile = db.query(FaceProfile).filter(FaceProfile.user_id == user_id).first()
    if not profile:
        raise ValueError("No enrollment session found for this user")

    # Require at least 3 valid face samples before allowing ticket issuance.
    count = db.query(FaceSample).filter(FaceSample.profile_id == profile.id).count()
    if count < 3:
        raise ValueError(
            f"At least 3 valid face samples are required to complete enrollment (captured: {count})"
        )

    profile.enrollment_status = EnrollmentStatus.COMPLETED
    profile.consent_timestamp = datetime.utcnow()
    db.commit()
    db.refresh(profile)

    # Refresh KNN so the newly completed user is ready for gate verification.
    biometric_pipeline.refresh_model()
    return profile
