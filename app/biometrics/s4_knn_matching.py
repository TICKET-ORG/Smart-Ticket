"""
Stage 4 of Biometric Pipeline: Feature Gallery Storage and KNN Face Matching.

Overall role in the system:
1. FeatureGallery stores enrolled 8,100-d HOG vectors (X) and owner user IDs (y)
   in storage/features/gallery.npz and gallery_meta.json.
2. FaceKNNClassifier compares a new live camera vector against all stored vectors
   using Euclidean distance to find the closest K matches.
"""

from collections import Counter
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.neighbors import KNeighborsClassifier, NearestNeighbors

from app.config import settings


# Gudang wajah terdaftar: matriks angka (.npz) + label pemilik (.json).
# Stores face vectors and owner IDs on disk.
# Enrollments must survive restarts and be shared by all features.
# Keeps X (N x 8,100) in gallery.npz and labels in gallery_meta.json.
class FeatureGallery:
    """
    Stores and loads enrolled participant face vectors (X) and their user_id labels (y).
    This is the data source for both live KNN matching and PSO training/validation splits.
    """

    # Tentukan lokasi dua file penyimpanan, lalu muat isinya dari disk.
    # Sets file paths and loads saved faces right away.
    # Callers expect a ready gallery, and tests need temp files.
    # Finds gallery.npz and its meta JSON, then calls load().
    def __init__(self, gallery_path: Optional[str] = None, meta_path: Optional[str] = None):
        """
        Set file paths for gallery.npz (numeric vectors) and gallery_meta.json (user IDs),
        then automatically load any existing enrolled faces from disk.
        """
        self.gallery_path = gallery_path or os.path.join(settings.features_dir, "gallery.npz")
        if meta_path:
            self.meta_path = meta_path
        elif gallery_path:
            base, _ = os.path.splitext(gallery_path)
            self.meta_path = f"{base}_meta.json"
        else:
            self.meta_path = os.path.join(settings.features_dir, "gallery_meta.json")

        # self.features holds matrix X of shape (N_samples, 8100).
        self.features: np.ndarray = np.empty((0, 8100), dtype=np.float32)
        # self.labels holds list y of N_samples user_ids matching each row in self.features.
        self.labels: List[str] = []
        self.sample_ids: List[str] = []
        self.load()

    # Baca gallery.npz + gallery_meta.json ke memori (dipanggil saat server start).
    # Loads vectors and labels from disk.
    # Restarts must not make people enroll again.
    # Reads the .npz file, normalizes rows, and reads labels from JSON.
    # Returns True if both files load, else False.
    def load(self) -> bool:
        """
        Load saved feature vectors and user labels from disk into memory.

        Output:
            True if files existed and loaded cleanly, False otherwise.
        """
        if os.path.exists(self.gallery_path) and os.path.exists(self.meta_path):
            try:
                data = np.load(self.gallery_path)
                self.features = data["features"].astype(np.float32)

                # Make sure every loaded vector has unit length (||x||_2 = 1.0).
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

    # Tulis ulang seluruh gallery ke disk: angka ke .npz, label ke .json.
    # Writes the gallery back to disk.
    # New enrollments and deletions must survive a restart.
    # Normalizes rows, saves X to .npz, and writes metadata to JSON.
    def save(self) -> None:
        """
        Save current feature matrix (X) to .npz and user labels (y) to .json on disk.
        """
        # Make sure the folder exists.
        os.makedirs(os.path.dirname(self.gallery_path), exist_ok=True)
        # Normalize rows in case they were added raw.
        if len(self.features) > 0:
            norms = np.linalg.norm(self.features, axis=1, keepdims=True)
            norms[norms < 1e-7] = 1.0
            self.features = (self.features / norms).astype(np.float32)

        # Compression keeps the file small.
        np.savez_compressed(self.gallery_path, features=self.features)  # matriks N x 8100 terkompresi -> storage/features/gallery.npz
        # Keep metadata readable for debugging.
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

    # Tambah 1 sample wajah baru, lalu langsung simpan ke disk.
    # Adds one face vector and saves right away.
    # A crash after enrollment must not lose the sample.
    # Normalizes the vector, adds it to X, adds the labels, then calls save().
    def add_features(self, user_id: str, sample_id: str, feature_vector: np.ndarray) -> None:
        """
        Append one newly enrolled 8,100-d HOG vector and its owner user_id to the gallery.

        Input:
            user_id: Owner ID (this becomes one entry in y / labels).
            sample_id: Unique ID of this face sample.
            feature_vector: 8,100-d HOG vector (this becomes one row in X / features).
        """
        # Reshape into 1x8100 row and normalize to unit length.
        # One row per sample.
        feat = feature_vector.reshape(1, -1).astype(np.float32)
        # Normalize before comparing.
        norm = float(np.linalg.norm(feat))
        if norm > 1e-7:
            feat = feat / norm

        # The first sample fills the empty matrix.
        if len(self.features) == 0:
            self.features = feat
        else:
            self.features = np.vstack([self.features, feat])

        # Keep rows and labels aligned.
        self.labels.append(user_id)
        self.sample_ids.append(sample_id)
        # Save now so enrollment is not lost.
        self.save()

    # Hapus semua sample milik satu user (mis. permintaan hapus data).
    # Deletes all face vectors for one user.
    # Supports account deletion and privacy requests.
    # Keeps rows with other labels, rebuilds the lists, then saves.
    def remove_user(self, user_id: str) -> None:
        """
        Delete all enrolled face vectors belonging to a specific user_id.
        """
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

    # Ambil semua vektor milik satu user.
    # Returns only the vectors for one user.
    # Owner checks must compare with that person's faces only.
    # Filters by label and returns the rows, or an empty array if none.
    def get_user_features(self, user_id: str) -> np.ndarray:
        """
        Return only the enrolled feature rows belonging to one user_id.
        """
        indices = [i for i, lbl in enumerate(self.labels) if lbl == user_id]
        if not indices:
            return np.empty((0, 8100), dtype=np.float32)
        return self.features[indices]

    # Serahkan seluruh gallery ke KNN / PSO.
    # Returns the full (X, y) dataset.
    # KNN and PSO need all vectors and labels.
    # Returns the stored arrays directly to avoid copying.
    def get_all(self) -> Tuple[np.ndarray, List[str]]:
        """
        Return the complete dataset (X, y) stored in the gallery.

        Output:
            (self.features, self.labels):
                - self.features: matrix X of shape (N, 8100)
                - self.labels: list y of N user_ids
        """
        return self.features, self.labels

    # Jumlah sample wajah terdaftar (bukan jumlah orang).
    # Returns the number of face samples, not the number of users.
    # Dashboards need a cheap size number.
    # Uses the length of the labels list.
    def count(self) -> int:
        """Return total number of enrolled face vectors in the gallery."""
        return len(self.labels)

    # Daftar user unik yang sudah punya wajah terdaftar.
    # Lists the users who have at least one face.
    # Admin views show completed enrollments, not sample count.
    # Turns the labels into a set, then back into a list.
    def unique_users(self) -> List[str]:
        """Return list of distinct user_ids currently enrolled."""
        return list(set(self.labels))


# Pencocok wajah: bandingkan vektor baru dengan isi gallery pakai jarak Euclidean.
# Finds a face by comparing it with saved vectors.
# With normalized HOG vectors, nearest distance is cheap and easy to explain.
# Uses scikit-learn NearestNeighbors with Euclidean distance.
class FaceKNNClassifier:
    """
    K-Nearest Neighbor (KNN) model that identifies faces by measuring
    Euclidean distance between a live 8,100-d HOG vector and stored gallery vectors.
    """

    # Setelan awal: k=3 tetangga, metrik Euclidean, bobot seragam.
    # Stores KNN settings and clears the index.
    # PSO can change k and the metric, so they are not fixed.
    # Keeps k, metric, and weights; the index stays empty until fit().
    def __init__(self, k: int = 3, metric: str = "euclidean", weights: str = "uniform"):
        """
        Configure KNN hyperparameters (k neighbors, Euclidean distance).
        """
        self.k = k
        self.metric = metric
        self.weights = weights
        self.classifier: Optional[KNeighborsClassifier] = None
        self.fitted_features: Optional[np.ndarray] = None # x referensi 
        self.fitted_labels: List[str] = [] # y referensi 

    # 'Latih' model: KNN tidak belajar parameter, hanya menyimpan seluruh gallery.
    # Loads the gallery into the KNN index.
    # KNN does not learn weights; it just remembers the samples.
    # Clears the index if empty, else limits k and fits the classifier.
    def fit(self, features: np.ndarray, labels: List[str]) -> None:
        """
        Load gallery vectors (X) and labels (y) into the KNN index.

        Input:
            features: Enrolled HOG matrix of shape (N, 8100).
            labels: List of N owner user_ids.
        """
        # An empty gallery clears the index.
        if len(labels) == 0:
            self.classifier = None
            self.fitted_features = None
            self.fitted_labels = []
            return

        self.fitted_features = np.asarray(features, dtype=np.float32)
        self.fitted_labels = list(labels)

        # Ensure k is never larger than the total number of samples in gallery.
        # k cannot be larger than the sample count.
        effective_k = max(1, min(self.k, len(self.fitted_labels)))
        self.classifier = KNeighborsClassifier(
            n_neighbors=effective_k,
            metric=self.metric,
            weights=self.weights,
        )
        # KNN training only stores X and y.
        self.classifier.fit(self.fitted_features, self.fitted_labels)

    # Cek apakah gallery sudah berisi data.
    # Says if the matcher has usable face data.
    # Callers should return GALLERY_EMPTY instead of querying an empty index.
    # True only if a classifier exists and has at least one label.
    def is_fitted(self) -> bool:
        """Return True if at least 1 enrolled sample is loaded into KNN."""
        return self.classifier is not None and len(self.fitted_labels) > 0

    # Cari k wajah termirip, tentukan identitas lewat voting mayoritas.
    # Finds the K nearest faces and votes on the identity.
    # The gate needs the predicted owner and the raw distances.
    # Builds a NearestNeighbors index, asks for K neighbors, takes the
    # most common label, and sets confidence = 1/(1+min_distance).
    # Returns the label, distances, neighbor labels, and confidence.
    def predict_with_distances(
        self,
        feature_vector: np.ndarray,
        k: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Find the K closest enrolled faces to the live camera face and vote on the identity.

        Input:
            feature_vector: 8,100-d HOG vector from live camera.
            k: Optional override for number of neighbors.
        Output:
            Dict with predicted_label (majority vote), min_distance, neighbor_labels,
            neighbor_distances, and confidence_score = 1 / (1 + min_distance).
        """
        # Return an empty result if the gallery is empty.
        if not self.is_fitted():
            return {
                "predicted_label": None,
                "min_distance": float("inf"),
                "neighbor_labels": [],
                "neighbor_distances": [],
                "confidence_score": 0.0,
            }

        # Shape the input as (1, 8,100).
        feat = feature_vector.reshape(1, -1).astype(np.float32)
        # k cannot be larger than the sample count.
        effective_k = max(1, min(k or self.k, len(self.fitted_labels)))

        # Search top-k nearest neighbors by Euclidean distance.
        nn = NearestNeighbors(n_neighbors=effective_k, metric=self.metric)
        # Load the gallery first.
        nn.fit(self.fitted_features)
        # Get distances and row indices.
        distances, indices = nn.kneighbors(feat)  # jarak Euclidean ke k tetangga terdekat

        dist_list = [float(d) for d in distances[0]]
        neighbor_labels = [self.fitted_labels[idx] for idx in indices[0]]

        # Majority vote among the K closest samples.
        # The most common label wins.
        predicted_label, _ = Counter(neighbor_labels).most_common(1)[0]
        # The closest face sets the score.
        min_distance = dist_list[0]
        # Turn distance into a 0-1 score.
        confidence = 1.0 / (1.0 + min_distance)

        return {
            "predicted_label": predicted_label,
            "min_distance": min_distance,
            "neighbor_labels": neighbor_labels,
            "neighbor_distances": dist_list,
            "confidence_score": float(confidence),
        }

    # Jarak ke sample milik PEMILIK TIKET saja:
    # angka penentu diterima atau ditolak.
    # Measures the distance to the ticket owner's faces only.
    # A global nearest face could be someone else.
    # Filters rows by user ID, computes Euclidean distance to each, returns the smallest.
    # Returns has_enrolled_samples, min/mean distance, and all distances.
    def compute_distance_to_claimed_user(
        self,
        feature_vector: np.ndarray,
        claimed_user_id: str,
    ) -> Dict[str, Any]:
        """
        Measure Euclidean distance specifically between the live camera face
        and ONLY the enrolled samples of the ticket owner (claimed_user_id).

        Input:
            feature_vector: 8,100-d HOG vector from live camera.
            claimed_user_id: User ID printed on the scanned QR ticket.
        Output:
            Dict with has_enrolled_samples (bool), min_distance, mean_distance, all_distances.
        """
        # No gallery means nothing to compare.
        if not self.is_fitted():
            return {
                "has_enrolled_samples": False,
                "min_distance": float("inf"),
                "mean_distance": float("inf"),
            }

        # Filter gallery rows to only those owned by claimed_user_id.
        # Use only the ticket owner's faces.
        user_indices = [i for i, lbl in enumerate(self.fitted_labels) if lbl == claimed_user_id]
        # No faces means the owner did not enroll.
        if not user_indices:
            return {
                "has_enrolled_samples": False,
                "min_distance": float("inf"),
                "mean_distance": float("inf"),
            }

        # Take the owner's rows.
        user_feats = self.fitted_features[user_indices]
        # Shape the live vector for math.
        feat = feature_vector.reshape(1, -1).astype(np.float32)

        # Euclidean distance: sqrt(sum((stored - live)^2)) for each enrolled sample.
        # The smallest owner distance decides.
        dists = np.sqrt(np.sum((user_feats - feat) ** 2, axis=1))  # akar jumlah selisih kuadrat (Euclidean)

        return {
            "has_enrolled_samples": True,
            "min_distance": float(np.min(dists)),
            "mean_distance": float(np.mean(dists)),
            "all_distances": [float(d) for d in dists],
        }


# Shared global gallery instance used by enrollment, check-in, PSO, and CV Lab.
default_gallery = FeatureGallery()
