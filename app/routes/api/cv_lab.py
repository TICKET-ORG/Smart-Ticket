import time

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.biometrics.pipeline import biometric_pipeline
from app.biometrics.s4_knn_matching import default_gallery
from app.biometrics.s5_pso_calibration import model_manager
from app.biometrics.visualization import generate_pipeline_visualizations
from app.domain.database import get_db
from app.domain.models import User
from app.domain.schemas import CVLabInspectRequest

router = APIRouter(prefix="/api/cv-lab", tags=["api-cv-lab"])


@router.get("/model-info")
def get_model_info_api():
    return JSONResponse(
        content={
            "model": model_manager.get_active_model_info(),
            "gallery_samples": default_gallery.count(),
            "enrolled_users": len(default_gallery.unique_users()),
        }
    )


@router.post("/inspect")
def inspect_image_api(req: CVLabInspectRequest, db: Session = Depends(get_db)):
    start_time = time.time()

    extracted = biometric_pipeline.extract_face_descriptor(
        req.image_base64, require_quality_check=False
    )
    if not extracted["ok"]:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": extracted["reason"]},
        )

    vis_dict = generate_pipeline_visualizations(extracted["image"], extracted["box"])

    biometric_pipeline.refresh_model()
    ml_decision = None
    if biometric_pipeline.knn.is_fitted():
        knn_res = biometric_pipeline.knn.predict_with_distances(extracted["features"])

        user_obj = None
        if knn_res["predicted_label"]:
            user_obj = db.query(User).filter(User.id == knn_res["predicted_label"]).first()

        within_threshold = knn_res["min_distance"] <= biometric_pipeline.active_threshold

        ml_decision = {
            "predicted_user_id": knn_res["predicted_label"],
            "predicted_label": user_obj.name if user_obj else knn_res["predicted_label"],
            "min_distance": float(round(knn_res["min_distance"], 4)),
            "active_threshold": float(biometric_pipeline.active_threshold),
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
