import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

# Values that ship in the repository and are therefore public. A deployment that
# still uses one of these has no working session protection: anyone who reads
# the source can sign their own cookie.
DEV_SECRET_KEYS = frozenset(
    {
        "dev-only-secret-change-in-production",
        "change-me-in-production-at-least-32-chars",
    }
)

MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Runtime configuration for the SmartTicket application.

    Values are read from environment variables and an optional ``.env`` file.
    """

    BASE_DIR: Path = BASE_DIR
    app_name: str = "SmartTicket"
    app_env: str = "development"
    app_debug: bool = True
    demo_mode: bool = True
    host: str = "127.0.0.1"
    port: int = 8000

    # Security
    secret_key: str = "dev-only-secret-change-in-production"
    session_cookie_name: str = "smartticket_session"
    session_max_age_seconds: int = 60 * 60 * 8
    secure_cookie: bool = False
    csrf_secret: str = "csrf-secret-key-32-chars-minimum-token-protection"

    # Database
    database_url: str = f"sqlite:///{BASE_DIR}/storage/smart_ticketing.db"

    # Storage paths
    private_faces_dir: str = str(BASE_DIR / "storage" / "private_faces")
    features_dir: str = str(BASE_DIR / "storage" / "features")
    model_artifacts_dir: str = str(BASE_DIR / "storage" / "model_artifacts")

    # Computer Vision / HOG Configuration
    hog_orientations: int = 9
    hog_pixels_per_cell: int = 8
    hog_cells_per_block: int = 2
    hog_block_norm: str = "L2-Hys"
    target_face_size: int = 128

    # ML parameters
    knn_default_k: int = 3
    recognition_threshold: float = 0.68
    pso_num_particles: int = 15
    pso_max_iterations: int = 20

    # Face detector
    face_detector_model_path: str = str(
        BASE_DIR / "app" / "static" / "models" / "blaze_face_full_range_sparse.tflite"
    )
    face_detection_min_confidence: float = 0.5

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def uses_dev_secret(self) -> bool:
        """True while the session key is one of the published defaults."""

        return self.secret_key in DEV_SECRET_KEYS or len(self.secret_key) < MIN_SECRET_LENGTH

    def validate_security(self) -> None:
        """Refuse to start a production process with insecure defaults.

        Development keeps working out of the box so the interface can be
        reviewed, but production must not inherit any of these settings.
        """

        if not self.is_production:
            return

        problems: list[str] = []
        if self.uses_dev_secret:
            problems.append(
                "SECRET_KEY must be set to a random value of at least "
                f"{MIN_SECRET_LENGTH} characters"
            )
        if self.demo_mode:
            problems.append("DEMO_MODE must be false")
        if not self.secure_cookie:
            problems.append("SECURE_COOKIE must be true")
        if self.app_debug:
            problems.append("APP_DEBUG must be false")

        if problems:
            raise RuntimeError(
                "Unsafe production configuration:\n  - " + "\n  - ".join(problems)
            )

    # Compatibility uppercase aliases for migrated backend modules
    @property
    def APP_NAME(self) -> str:
        return self.app_name

    @property
    def APP_ENV(self) -> str:
        return self.app_env

    @property
    def APP_DEBUG(self) -> bool:
        return self.app_debug

    @property
    def SECRET_KEY(self) -> str:
        return self.secret_key

    @property
    def SESSION_COOKIE_NAME(self) -> str:
        return self.session_cookie_name

    @property
    def SESSION_MAX_AGE_SECONDS(self) -> int:
        return self.session_max_age_seconds

    @property
    def SECURE_COOKIE(self) -> bool:
        return self.secure_cookie

    @property
    def DATABASE_URL(self) -> str:
        return self.database_url

    @property
    def PRIVATE_FACES_DIR(self) -> str:
        return self.private_faces_dir

    @property
    def FEATURES_DIR(self) -> str:
        return self.features_dir

    @property
    def MODEL_ARTIFACTS_DIR(self) -> str:
        return self.model_artifacts_dir

    @property
    def HOG_ORIENTATIONS(self) -> int:
        return self.hog_orientations

    @property
    def HOG_PIXELS_PER_CELL(self) -> int:
        return self.hog_pixels_per_cell

    @property
    def HOG_CELLS_PER_BLOCK(self) -> int:
        return self.hog_cells_per_block

    @property
    def HOG_BLOCK_NORM(self) -> str:
        return self.hog_block_norm

    @property
    def TARGET_FACE_SIZE(self) -> int:
        return self.target_face_size

    @property
    def KNN_DEFAULT_K(self) -> int:
        return self.knn_default_k

    @property
    def RECOGNITION_THRESHOLD(self) -> float:
        return self.recognition_threshold

    @property
    def PSO_NUM_PARTICLES(self) -> int:
        return self.pso_num_particles

    @property
    def PSO_MAX_ITERATIONS(self) -> int:
        return self.pso_max_iterations


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

# Ensure storage directories exist
os.makedirs(settings.private_faces_dir, exist_ok=True)
os.makedirs(settings.features_dir, exist_ok=True)
os.makedirs(settings.model_artifacts_dir, exist_ok=True)
