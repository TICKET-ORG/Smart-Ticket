"""Stage 4: Feature gallery persistence and Euclidean K-Nearest Neighbor matching."""

from collections import Counter
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.neighbors import KNeighborsClassifier, NearestNeighbors

from app.config import settings


class FeatureGallery:
    """Manages persisted facial feature vectors and labels under storage/features/gallery.npz."""

    def __init__(self, gallery_path: Optional[str] = None, meta_path: Optional[str] = None):
        self.gallery_path = gallery_path or os.path.join(settings.features_dir, "gallery.npz")
        if meta_path:
            self.meta_path = meta_path
        elif gallery_path:
            base, _ = os.path.splitext(gallery_path)
            self.meta_path = f"{base}_meta.json"
        else:
            self.meta_path = os.path.join(settings.features_dir, "gallery_meta.json")
        self.features: np.ndarray = np.empty((0, 8100), dtype=np.float32)
        self.labels: List[str] = []
        self.sample_ids: List[str] = []
        self.load()

    def load(self) -> bool:
        if os.path.exists(self.gallery_path) and os.path.exists(self.meta_path):
            try:
                data = np.load(self.gallery_path)
                self.features = data["features"].astype(np.float32)
                if len(self.features) > 0:
                    norms = np.linalg.norm(self.features, axis=1, keepdims=True)
                    norms[norms < 1e-7] = 1.0
                    self.features = self.features / norms
                with open(self.meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                    self.labels = meta.get("labels", [])
                    self.sample_ids = meta.get("sample_ids", [])
                return True
            except Exception as exc:
                print(f"Warning: Failed to load gallery: {exc}")
                return False
        return False

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.gallery_path), exist_ok=True)
        if len(self.features) > 0:
            norms = np.linalg.norm(self.features, axis=1, keepdims=True)
            norms[norms < 1e-7] = 1.0
            self.features = (self.features / norms).astype(np.float32)
        np.savez_compressed(self.gallery_path, features=self.features)
        with open(self.meta_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "labels": self.labels,
                    "sample_ids": self.sample_ids,
                    "count": len(self.labels),
                    "feature_dim": int(self.features.shape[1]) if len(self.features) > 0 else 8100,
                },
                f,
                indent=2,
            )

    def add_features(self, user_id: str, sample_id: str, feature_vector: np.ndarray) -> None:
        """Adds a single normalized feature vector for a user."""
        feat = feature_vector.reshape(1, -1).astype(np.float32)
        norm = float(np.linalg.norm(feat))
        if norm > 1e-7:
            feat = feat / norm
        if len(self.features) == 0:
            self.features = feat
        else:
            self.features = np.vstack([self.features, feat])
        self.labels.append(user_id)
        self.sample_ids.append(sample_id)
        self.save()

    def remove_user(self, user_id: str) -> None:
        """Removes all enrolled features of a specific user."""
        indices = [i for i, lbl in enumerate(self.labels) if lbl != user_id]
        if len(indices) == len(self.labels):
            return
        if len(indices) == 0:
            self.features = np.empty((0, 8100), dtype=np.float32)
            self.labels = []
            self.sample_ids = []
        else:
            self.features = self.features[indices]
            self.labels = [self.labels[i] for i in indices]
            self.sample_ids = [self.sample_ids[i] for i in indices]
        self.save()

    def get_user_features(self, user_id: str) -> np.ndarray:
        """Returns all feature vectors for a given user."""
        indices = [i for i, lbl in enumerate(self.labels) if lbl == user_id]
        if not indices:
            return np.empty((0, 8100), dtype=np.float32)
        return self.features[indices]

    def get_all(self) -> Tuple[np.ndarray, List[str]]:
        return self.features, self.labels

    def count(self) -> int:
        return len(self.labels)

    def unique_users(self) -> List[str]:
        return list(set(self.labels))


class FaceKNNClassifier:
    """K-Nearest Neighbor classifier using Euclidean distance on HOG feature vectors."""

    def __init__(self, k: int = 3, metric: str = "euclidean", weights: str = "uniform"):
        self.k = k
        self.metric = metric
        self.weights = weights
        self.classifier: Optional[KNeighborsClassifier] = None
        self.fitted_features: Optional[np.ndarray] = None
        self.fitted_labels: List[str] = []

    def fit(self, features: np.ndarray, labels: List[str]) -> None:
        """Fits the KNN model with enrolled gallery features and labels."""
        if len(labels) == 0:
            self.classifier = None
            self.fitted_features = None
            self.fitted_labels = []
            return

        self.fitted_features = np.asarray(features, dtype=np.float32)
        self.fitted_labels = list(labels)

        effective_k = max(1, min(self.k, len(self.fitted_labels)))
        self.classifier = KNeighborsClassifier(
            n_neighbors=effective_k,
            metric=self.metric,
            weights=self.weights,
        )
        self.classifier.fit(self.fitted_features, self.fitted_labels)

    def is_fitted(self) -> bool:
        return self.classifier is not None and len(self.fitted_labels) > 0

    def predict_with_distances(
        self,
        feature_vector: np.ndarray,
        k: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Calculates nearest neighbors and Euclidean distances."""
        if not self.is_fitted():
            return {
                "predicted_label": None,
                "min_distance": float("inf"),
                "neighbor_labels": [],
                "neighbor_distances": [],
                "confidence_score": 0.0,
            }

        feat = feature_vector.reshape(1, -1).astype(np.float32)
        effective_k = max(1, min(k or self.k, len(self.fitted_labels)))

        nn = NearestNeighbors(n_neighbors=effective_k, metric=self.metric)
        nn.fit(self.fitted_features)
        distances, indices = nn.kneighbors(feat)

        dist_list = [float(d) for d in distances[0]]
        neighbor_labels = [self.fitted_labels[idx] for idx in indices[0]]
        predicted_label, _ = Counter(neighbor_labels).most_common(1)[0]
        min_distance = dist_list[0]
        confidence = 1.0 / (1.0 + min_distance)

        return {
            "predicted_label": predicted_label,
            "min_distance": min_distance,
            "neighbor_labels": neighbor_labels,
            "neighbor_distances": dist_list,
            "confidence_score": float(confidence),
        }

    def compute_distance_to_claimed_user(
        self,
        feature_vector: np.ndarray,
        claimed_user_id: str,
    ) -> Dict[str, Any]:
        """Computes minimum Euclidean distance against enrolled samples of claimed_user_id."""
        if not self.is_fitted():
            return {
                "has_enrolled_samples": False,
                "min_distance": float("inf"),
                "mean_distance": float("inf"),
            }

        user_indices = [i for i, lbl in enumerate(self.fitted_labels) if lbl == claimed_user_id]
        if not user_indices:
            return {
                "has_enrolled_samples": False,
                "min_distance": float("inf"),
                "mean_distance": float("inf"),
            }

        user_feats = self.fitted_features[user_indices]
        feat = feature_vector.reshape(1, -1).astype(np.float32)
        dists = np.sqrt(np.sum((user_feats - feat) ** 2, axis=1))

        return {
            "has_enrolled_samples": True,
            "min_distance": float(np.min(dists)),
            "mean_distance": float(np.mean(dists)),
            "all_distances": [float(d) for d in dists],
        }


default_gallery = FeatureGallery()
