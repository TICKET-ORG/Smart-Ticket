import os
import json
from typing import Dict, Any, Optional
from datetime import datetime
from app.config import settings


class ModelArtifactManager:
    """
    Manages active model parameters, algorithm versions, and experiment results.
    """
    def __init__(self, artifacts_dir: Optional[str] = None):
        self.artifacts_dir = artifacts_dir or settings.model_artifacts_dir
        self.active_config_path = os.path.join(self.artifacts_dir, "active_model.json")
        self.evaluation_report_path = os.path.join(self.artifacts_dir, "latest_evaluation.json")

    def get_active_model_info(self) -> Dict[str, Any]:
        """Returns the currently deployed model configuration."""
        if os.path.exists(self.active_config_path):
            try:
                with open(self.active_config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass

        # Return default active configuration based on reference study
        return {
            "version_id": "v1.0-pso-default",
            "algorithm": "HOG-KNN-PSO",
            "status": "ACTIVE",
            "hog": {
                "orientations": settings.hog_orientations,
                "pixels_per_cell": [settings.hog_pixels_per_cell, settings.hog_pixels_per_cell],
                "cells_per_block": [settings.hog_cells_per_block, settings.hog_cells_per_block],
                "block_norm": settings.hog_block_norm,
                "feature_dimension": 8100,
                "target_face_size": [settings.target_face_size, settings.target_face_size]
            },
            "knn": {
                "k": settings.knn_default_k,
                "metric": "euclidean",
                "weights": "uniform"
            },
            "pso": {
                "num_particles": settings.pso_num_particles,
                "max_iterations": settings.pso_max_iterations,
                "inertia_w": 0.7,
                "c1": 1.5,
                "c2": 1.5
            },
            "threshold": settings.recognition_threshold,
            "activated_at": datetime.utcnow().isoformat()
        }

    def save_active_model_info(self, config: Dict[str, Any]):
        os.makedirs(self.artifacts_dir, exist_ok=True)
        with open(self.active_config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)

    def save_evaluation_report(self, report: Dict[str, Any]):
        os.makedirs(self.artifacts_dir, exist_ok=True)
        with open(self.evaluation_report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

    def get_latest_evaluation_report(self) -> Optional[Dict[str, Any]]:
        if os.path.exists(self.evaluation_report_path):
            try:
                with open(self.evaluation_report_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return None


model_manager = ModelArtifactManager()
