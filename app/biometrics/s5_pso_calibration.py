"""Stage 5: PSO hyperparameter optimization (k, threshold), EER calibration, and artifact persistence."""

from datetime import datetime
import json
import os
import random
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.neighbors import KNeighborsClassifier

from app.config import settings


class Particle:
    """A single particle in the PSO swarm representing candidate hyperparameters x = [k, threshold]."""

    def __init__(
        self,
        bounds: List[Tuple[float, float]],
        seed: Optional[int] = None,
    ):
        if seed is not None:
            np.random.seed(seed)

        self.bounds = bounds
        self.dim = len(bounds)
        self.position = np.array(
            [np.random.uniform(b[0], b[1]) for b in bounds], dtype=np.float32
        )
        self.velocity = np.array(
            [
                np.random.uniform(-(b[1] - b[0]) * 0.1, (b[1] - b[0]) * 0.1)
                for b in bounds
            ],
            dtype=np.float32,
        )
        self.pbest_position = np.copy(self.position)
        self.pbest_fitness = -float("inf")
        self.current_fitness = -float("inf")


class ParticleSwarmOptimizer:
    """Particle Swarm Optimization for tuning KNN parameters (k and distance threshold)."""

    def __init__(
        self,
        num_particles: int = 15,
        max_iter: int = 20,
        w: float = 0.7,
        c1: float = 1.5,
        c2: float = 1.5,
        bounds: Optional[List[Tuple[float, float]]] = None,
        random_state: int = 42,
    ):
        self.num_particles = num_particles
        self.max_iter = max_iter
        self.w = w
        self.c1 = c1
        self.c2 = c2
        self.random_state = random_state
        self.bounds = bounds or [(1.0, 9.0), (0.40, 1.20)]

        self.gbest_position = None
        self.gbest_fitness = -float("inf")
        self.fitness_history: List[float] = []
        self.iteration_records: List[Dict[str, Any]] = []

    def optimize(
        self,
        X_train: np.ndarray,
        y_train: List[str],
        X_val: np.ndarray,
        y_val: List[str],
        X_unknown: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        """Executes PSO optimization to discover the optimal k and rejection threshold."""
        np.random.seed(self.random_state)
        random.seed(self.random_state)

        particles = [
            Particle(self.bounds, seed=self.random_state + i)
            for i in range(self.num_particles)
        ]

        self.gbest_position = np.copy(particles[0].position)
        self.gbest_fitness = -float("inf")
        self.fitness_history = []
        self.iteration_records = []

        def evaluate_fitness(k_val: int, thresh_val: float) -> Tuple[float, Dict[str, float]]:
            k_val = max(1, min(int(round(k_val)), len(y_train)))
            clf = KNeighborsClassifier(n_neighbors=k_val, metric="euclidean")
            clf.fit(X_train, y_train)

            dists, _ = clf.kneighbors(X_val)
            preds = clf.predict(X_val)

            correct = 0
            fr_count = 0
            for i in range(len(y_val)):
                min_d = dists[i][0]
                if min_d <= thresh_val and preds[i] == y_val[i]:
                    correct += 1
                elif min_d > thresh_val:
                    fr_count += 1

            known_acc = correct / len(y_val) if len(y_val) > 0 else 0.0

            unknown_rejected_rate = 1.0
            far = 0.0
            if X_unknown is not None and len(X_unknown) > 0:
                unk_dists, _ = clf.kneighbors(X_unknown)
                accepted_impostors = sum(1 for d in unk_dists if d[0] <= thresh_val)
                far = accepted_impostors / len(X_unknown)
                unknown_rejected_rate = 1.0 - far

            fitness = known_acc * 0.7 + unknown_rejected_rate * 0.3 - (1.5 * far)
            return fitness, {
                "accuracy": known_acc,
                "unknown_rejection": unknown_rejected_rate,
                "far": far,
                "fr_count": fr_count,
            }

        for it in range(self.max_iter):
            for p in particles:
                fit, _ = evaluate_fitness(int(round(p.position[0])), float(p.position[1]))
                p.current_fitness = fit

                if fit > p.pbest_fitness:
                    p.pbest_fitness = fit
                    p.pbest_position = np.copy(p.position)

                if fit > self.gbest_fitness:
                    self.gbest_fitness = fit
                    self.gbest_position = np.copy(p.position)

            self.fitness_history.append(float(self.gbest_fitness))

            for p in particles:
                r1 = np.random.uniform(0.0, 1.0, size=len(self.bounds))
                r2 = np.random.uniform(0.0, 1.0, size=len(self.bounds))
                cognitive = self.c1 * r1 * (p.pbest_position - p.position)
                social = self.c2 * r2 * (self.gbest_position - p.position)
                p.velocity = (self.w * p.velocity) + cognitive + social
                p.position = p.position + p.velocity

                for dim_idx, (low, high) in enumerate(self.bounds):
                    p.position[dim_idx] = np.clip(p.position[dim_idx], low, high)

            self.iteration_records.append(
                {
                    "iteration": it + 1,
                    "best_fitness": float(self.gbest_fitness),
                    "best_k": int(round(self.gbest_position[0])),
                    "best_threshold": float(round(self.gbest_position[1], 4)),
                }
            )

        return {
            "optimized_k": int(round(self.gbest_position[0])),
            "optimized_threshold": float(round(self.gbest_position[1], 4)),
            "best_fitness": float(self.gbest_fitness),
            "fitness_history": self.fitness_history,
            "iterations": self.iteration_records,
        }


class ThresholdCalibrator:
    """Calibrates Euclidean distance thresholds using Equal Error Rate (FAR vs FRR)."""

    def __init__(self, default_threshold: float = 0.65):
        self.threshold = default_threshold

    def evaluate_decision(
        self, min_distance: float, threshold: Optional[float] = None
    ) -> bool:
        thresh = threshold if threshold is not None else self.threshold
        return min_distance <= thresh

    def calibrate_from_distances(
        self,
        genuine_distances: List[float],
        impostor_distances: List[float],
        target_metric: str = "equal_error_rate",
    ) -> Dict[str, Any]:
        """Calibrates optimal threshold based on genuine and impostor distance distributions."""
        if not genuine_distances or not impostor_distances:
            return {
                "optimal_threshold": self.threshold,
                "eer": None,
                "thresholds_evaluated": [],
            }

        all_dists = sorted(list(genuine_distances) + list(impostor_distances))
        candidate_thresholds = np.linspace(min(all_dists), max(all_dists), 100)

        best_thresh = self.threshold
        min_diff = float("inf")
        best_eer = 1.0

        gen_arr = np.array(genuine_distances)
        imp_arr = np.array(impostor_distances)

        records = []
        for t in candidate_thresholds:
            frr = float(np.mean(gen_arr > t))
            far = float(np.mean(imp_arr <= t))
            records.append(
                {
                    "threshold": float(t),
                    "far": far,
                    "frr": frr,
                    "diff": abs(far - frr),
                }
            )

            if abs(far - frr) < min_diff:
                min_diff = abs(far - frr)
                best_thresh = float(t)
                best_eer = float((far + frr) / 2.0)

        self.threshold = best_thresh
        return {
            "optimal_threshold": best_thresh,
            "eer": best_eer,
            "records": records,
        }


class ModelArtifactManager:
    """Manages active model parameters, algorithm versions, and experiment results."""

    def __init__(self, artifacts_dir: Optional[str] = None):
        self.artifacts_dir = artifacts_dir or settings.model_artifacts_dir
        self.active_config_path = os.path.join(self.artifacts_dir, "active_model.json")
        self.evaluation_report_path = os.path.join(
            self.artifacts_dir, "latest_evaluation.json"
        )

    def get_active_model_info(self) -> Dict[str, Any]:
        """Returns the currently deployed model configuration."""
        if os.path.exists(self.active_config_path):
            try:
                with open(self.active_config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass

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
                "target_face_size": [settings.target_face_size, settings.target_face_size],
            },
            "knn": {
                "k": settings.knn_default_k,
                "metric": "euclidean",
                "weights": "uniform",
            },
            "pso": {
                "num_particles": settings.pso_num_particles,
                "max_iterations": settings.pso_max_iterations,
                "inertia_w": 0.7,
                "c1": 1.5,
                "c2": 1.5,
            },
            "threshold": settings.recognition_threshold,
            "activated_at": datetime.utcnow().isoformat(),
        }

    def save_active_model_info(self, config: Dict[str, Any]) -> None:
        os.makedirs(self.artifacts_dir, exist_ok=True)
        with open(self.active_config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)

    def save_evaluation_report(self, report: Dict[str, Any]) -> None:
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


threshold_calibrator = ThresholdCalibrator(default_threshold=0.65)
model_manager = ModelArtifactManager()
