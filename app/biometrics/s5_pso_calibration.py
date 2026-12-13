"""
Stage 5 of Biometric Pipeline: PSO Hyperparameter Optimization, Threshold Calibration, and Model Artifacts.

Overall role in the system:
1. ParticleSwarmOptimizer searches for the best KNN neighbor count (k) and
   distance acceptance threshold (tau) using enrolled train/validation data.
2. ThresholdCalibrator computes Equal Error Rate (EER) between genuine and impostor distances.
3. ModelArtifactManager saves/loads the active parameters in storage/model_artifacts/active_model.json
   so the live gate scanner uses the calibrated k and threshold.
"""

from datetime import datetime
import json
import os
import random
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.neighbors import KNeighborsClassifier

from app.config import settings


# Satu tebakan setelan [k, threshold] yang bergerak mencari nilai terbaik.
class Particle:
    """
    Represents one candidate solution in the PSO swarm:
    position = [k, threshold], where k is number of neighbors and threshold is max allowed distance.
    """

    # Posisi & kecepatan awal diacak di dalam rentang yang diizinkan.
    def __init__(
        self,
        bounds: List[Tuple[float, float]],
        seed: Optional[int] = None,
    ):
        """
        Randomly initialize particle position and velocity within search bounds.
        """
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


# Kawanan partikel yang bergerak ke arah tebakan berskor terbaik.
class ParticleSwarmOptimizer:
    """
    Runs Particle Swarm Optimization (PSO) to find optimal (k, threshold)
    that maximizes genuine recognition accuracy while rejecting unknown impostors.
    """

    # Setelan kawanan: jumlah partikel, iterasi, bobot momentum & tarikan.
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
        """
        Set PSO parameters: swarm size, iterations, inertia (w), cognitive (c1), social (c2),
        and search bounds (default: k in [1, 9], threshold in [0.40, 1.20]).
        """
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

    # Jalankan PSO: nilai tiap partikel -> simpan rekor -> geser posisi, ulangi.
    def optimize(
        self,
        X_train: np.ndarray,
        y_train: List[str],
        X_val: np.ndarray,
        y_val: List[str],
        X_unknown: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        """
        Execute the PSO search loop to find the best (k, threshold).

        Inputs:
            X_train, y_train: Reference enrolled face vectors & user_ids (used to fit KNN).
            X_val, y_val: Validation genuine face vectors & user_ids (used to score accuracy).
            X_unknown: Optional impostor face vectors (used to penalize False Acceptance Rate).
        Output:
            Dict with optimized_k, optimized_threshold, best_fitness, fitness_history, iterations.
        """
        np.random.seed(self.random_state)
        random.seed(self.random_state)

        # Step 1: Create initial swarm of particles.
        particles = [
            Particle(self.bounds, seed=self.random_state + i)
            for i in range(self.num_particles)
        ]

        self.gbest_position = np.copy(particles[0].position)
        self.gbest_fitness = -float("inf")
        self.fitness_history = []
        self.iteration_records = []

        # Skor satu pasangan [k, threshold]: akurasi orang dikenal
        # dikurangi hukuman kalau orang asing ikut lolos.
        def evaluate_fitness(k_val: int, thresh_val: float) -> Tuple[float, Dict[str, float]]:
            """Score one candidate (k, threshold) on validation & unknown samples."""
            k_val = max(1, min(int(round(k_val)), len(y_train)))
            clf = KNeighborsClassifier(n_neighbors=k_val, metric="euclidean")
            clf.fit(X_train, y_train)

            # Test genuine validation faces.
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

            # Test unknown/impostor faces if provided (measures False Acceptance Rate).
            unknown_rejected_rate = 1.0
            far = 0.0
            if X_unknown is not None and len(X_unknown) > 0:
                unk_dists, _ = clf.kneighbors(X_unknown)
                accepted_impostors = sum(1 for d in unk_dists if d[0] <= thresh_val)
                far = accepted_impostors / len(X_unknown)
                unknown_rejected_rate = 1.0 - far

            # Higher fitness = high accuracy + high impostor rejection - heavy FAR penalty.
            fitness = known_acc * 0.7 + unknown_rejected_rate * 0.3 - (1.5 * far)  # akurasi 0.7 + tolak asing 0.3 - denda FAR 1.5
            return fitness, {
                "accuracy": known_acc,
                "unknown_rejection": unknown_rejected_rate,
                "far": far,
                "fr_count": fr_count,
            }

        # Step 2: Run optimization iterations.
        for it in range(self.max_iter):
            # Evaluate every particle and update personal best (pbest) & global best (gbest).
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

            # Move each particle toward its own best (cognitive) and the swarm's best (social).
            for p in particles:
                r1 = np.random.uniform(0.0, 1.0, size=len(self.bounds))
                r2 = np.random.uniform(0.0, 1.0, size=len(self.bounds))
                cognitive = self.c1 * r1 * (p.pbest_position - p.position)
                social = self.c2 * r2 * (self.gbest_position - p.position)
                p.velocity = (self.w * p.velocity) + cognitive + social
                p.position = p.position + p.velocity

                # Keep particle inside allowed parameter bounds.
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


# Cari batas jarak terbaik dari sebaran jarak orang asli vs orang asing.
class ThresholdCalibrator:
    """
    Finds the Equal Error Rate (EER) distance threshold where
    False Acceptance Rate (FAR) and False Rejection Rate (FRR) are balanced.
    """

    # Batas awal sebelum dikalibrasi.
    def __init__(self, default_threshold: float = 0.65):
        self.threshold = default_threshold

    # Aturan tunggal: jarak <= batas = diterima, lebih besar = orang asing.
    def evaluate_decision(
        self, min_distance: float, threshold: Optional[float] = None
    ) -> bool:
        """Return True if min_distance <= threshold (accepted), else False (rejected)."""
        thresh = threshold if threshold is not None else self.threshold
        return min_distance <= thresh

    # Uji 100 kandidat batas, ambil yang FAR dan FRR-nya paling seimbang (EER).
    def calibrate_from_distances(
        self,
        genuine_distances: List[float],
        impostor_distances: List[float],
        target_metric: str = "equal_error_rate",
    ) -> Dict[str, Any]:
        """
        Sweep 100 candidate thresholds between min and max distances to find EER.

        Output:
            Dict with optimal_threshold, eer, and per-threshold FAR/FRR records.
        """
        if not genuine_distances or not impostor_distances:
            return {
                "optimal_threshold": self.threshold,
                "eer": None,
                "thresholds_evaluated": [],
            }

        all_dists = sorted(list(genuine_distances) + list(impostor_distances))
        candidate_thresholds = np.linspace(min(all_dists), max(all_dists), 100)  # 100 kandidat batas antara jarak min & max

        best_thresh = self.threshold
        min_diff = float("inf")
        best_eer = 1.0

        gen_arr = np.array(genuine_distances)
        imp_arr = np.array(impostor_distances)

        records = []
        for t in candidate_thresholds:
            # FRR = genuine faces wrongly rejected; FAR = impostor faces wrongly accepted.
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

            # Pick threshold where FAR and FRR are closest (Equal Error Rate point).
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


# Penyimpan setelan model aktif & laporan evaluasi di storage/model_artifacts.
class ModelArtifactManager:
    """
    Saves and loads active biometric configuration (HOG, KNN k, PSO threshold)
    in storage/model_artifacts/active_model.json.
    """

    # Tentukan path active_model.json dan latest_evaluation.json.
    def __init__(self, artifacts_dir: Optional[str] = None):
        self.artifacts_dir = artifacts_dir or settings.model_artifacts_dir
        self.active_config_path = os.path.join(self.artifacts_dir, "active_model.json")
        self.evaluation_report_path = os.path.join(
            self.artifacts_dir, "latest_evaluation.json"
        )

    # Baca setelan hasil PSO; kalau belum ada, pakai default dari config.
    def get_active_model_info(self) -> Dict[str, Any]:
        """
        Return the active model configuration from active_model.json if present,
        otherwise fall back to default values from app/config.py.
        """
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

    # Simpan k & threshold terpilih -> active_model.json.
    def save_active_model_info(self, config: Dict[str, Any]) -> None:
        """Persist updated model config (e.g. after PSO calibration) to active_model.json."""
        os.makedirs(self.artifacts_dir, exist_ok=True)
        with open(self.active_config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)

    # Simpan laporan evaluasi terakhir -> latest_evaluation.json.
    def save_evaluation_report(self, report: Dict[str, Any]) -> None:
        """Save latest PSO/evaluation metrics report to latest_evaluation.json."""
        os.makedirs(self.artifacts_dir, exist_ok=True)
        with open(self.evaluation_report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

    # Baca laporan evaluasi terakhir untuk dashboard admin.
    def get_latest_evaluation_report(self) -> Optional[Dict[str, Any]]:
        """Load the latest saved evaluation report if it exists."""
        if os.path.exists(self.evaluation_report_path):
            try:
                with open(self.evaluation_report_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return None


# Shared global instances.
threshold_calibrator = ThresholdCalibrator(default_threshold=0.65)
model_manager = ModelArtifactManager()
