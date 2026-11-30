import time
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.cv.face_detector import face_detector
from app.cv.hog_extractor import hog_extractor
from app.cv.image_loader import decode_base64_image
from app.cv.preprocessing import preprocess_face
from app.cv.visualization import generate_pipeline_visualizations
from app.database.connection import get_db
from app.database.models import User
from app.ml.dataset import default_gallery
from app.ml.inference import inference_engine
from app.ml.model_manager import model_manager
from app.schemas.schemas import CVLabInspectRequest

router = APIRouter(prefix="/api/cv-lab", tags=["api-cv-lab"])


@router.get("/model-info")
def get_model_info_api():
    return JSONResponse(content={
        "model": model_manager.get_active_model_info(),
        "gallery_samples": default_gallery.count(),
        "enrolled_users": len(default_gallery.unique_users()),
    })


@router.post("/inspect")
def inspect_image_api(req: CVLabInspectRequest, db: Session = Depends(get_db)):
    start_time = time.time()

    # Step 1: Decode
    image, err = decode_base64_image(req.image_base64)
    if image is None:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": f"Failed to decode image: {err}"},
        )

    # Step 2: Detect faces
    boxes = face_detector.detect_faces(image)
    if len(boxes) == 0:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "No face detected in the image. Please face the camera directly.",
            },
        )

    # Step 3: Compute complete visualization maps
    vis_dict = generate_pipeline_visualizations(image, boxes[0])

    # Step 4: ML Prediction if gallery is populated
    inference_engine.refresh_model()
    ml_decision = None
    if inference_engine.knn.is_fitted():
        roi = face_detector.extract_face_roi(image, boxes[0])
        preprocessed = preprocess_face(roi)
        feats, _ = hog_extractor.extract_features(preprocessed)
        knn_res = inference_engine.knn.predict_with_distances(feats)

        user_obj = None
        if knn_res["predicted_label"]:
            user_obj = db.query(User).filter(User.id == knn_res["predicted_label"]).first()

        within_threshold = knn_res["min_distance"] <= inference_engine.active_threshold

        ml_decision = {
            "predicted_user_id": knn_res["predicted_label"],
            "predicted_label": user_obj.name if user_obj else knn_res["predicted_label"],
            "min_distance": float(round(knn_res["min_distance"], 4)),
            "active_threshold": float(inference_engine.active_threshold),
            "is_within_threshold": within_threshold,
            "confidence": float(round(knn_res["confidence_score"], 4)),
        }

    latency_ms = (time.time() - start_time) * 1000

    return JSONResponse(
        content={
            "success": True,
            "latency_ms": latency_ms,
            "visualizations": vis_dict,
            "ml_decision": ml_decision,
        }
    )
