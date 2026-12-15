# Walkthrough Per-Line: Pipeline Biometrik Smart-Ticket

Sumber: `app/biometrics/` — 6 file, 1.823 baris.
Urutan presentasi: **pipeline.py (orkestrator) → s1 → s2 → s3 → s4 → s5**.
Setiap baris dijelaskan; baris kosong & isi docstring panjang digabung.

---

# 0. Peta 5 tahap

| Tahap | File | Masuk | Keluar |
|---|---|---|---|
| 1 | `s1_detection.py` | base64 gambar | `(x,y,w,h)` + lulus quality gate |
| 2 | `s2_preprocessing.py` | ROI BGR | 128×128 grayscale |
| 3 | `s3_hog_features.py` | 128×128 | vektor float32 8.100, ‖x‖₂=1 |
| 4 | `s4_knn_matching.py` | vektor + gallery | label + jarak Euclidean |
| 5 | `s5_pso_calibration.py` | data train/val | `k`, `threshold` → `active_model.json` |

---

# 1. `app/biometrics/pipeline.py` — 273 baris

Peran: satu-satunya pintu masuk. Dipakai enrollment, gate check-in, dan CV Lab,
supaya vektor yang dibandingkan selalu dibuat dengan langkah yang sama.

## L1-12 — Docstring modul
```
 1  """                                        # awal docstring
 2  Unified Biometric Pipeline (Stages 1 -> 2 -> 3 -> 4 -> 5).
 4  Overall role in the system:
 5  This is the single entry point used by enrollment, gate check-in, and CV Lab.
 6  It connects all 5 stages in order:
 7  - Stage 1 (s1_detection): Decode image, detect face, check quality, crop ROI.
 8  - Stage 2 (s2_preprocessing): Grayscale, 128x128 resize, histogram equalization.
 9  - Stage 3 (s3_hog_features): Extract 8,100-d L2-normalized HOG feature vector.
10  - Stage 4 (s4_knn_matching): Match against enrolled gallery using Euclidean KNN.
11  - Stage 5 (s5_pso_calibration): Load active k and threshold from active_model.json.
12  """
```
→ Kalimat kunci untuk slide: **satu jalur untuk enroll dan verifikasi**, kalau beda jalur, vektor tidak sebanding.

## L14-26 — Import
```
14  import time                                        # → stopwatch latency_ms
15  from typing import Any, Dict                       # → tipe balikan dict
17  from app.biometrics.s1_detection import (          # → tahap 1
18      decode_base64_image,                           #    base64 → gambar BGR
19      face_detector,                                 #    instance detektor (singleton)
20      validate_face_quality,                         #    gerbang kualitas
21  )
22  from app.biometrics.s2_preprocessing import preprocess_face   # → tahap 2
23  from app.biometrics.s3_hog_features import hog_extractor      # → tahap 3
24  from app.biometrics.s4_knn_matching import FaceKNNClassifier, default_gallery  # → tahap 4
25  from app.biometrics.s5_pso_calibration import model_manager   # → tahap 5
26  from app.config import settings                    # → angka default (k, threshold, 128)
```
→ Urutan import = urutan pipeline. Tidak ada tahap yang melompat.

## L29-46 — `class BiometricPipeline` + `__init__`
```
29  # Menyambung tahap 1-5: deteksi -> preprocessing -> HOG -> KNN -> keputusan.
30  # Runs the full face flow: detect, clean, extract, match.
31  # All callers use this one path so vectors stay comparable.
32  # Owns the KNN matcher, the threshold, and the face gallery.
33  class BiometricPipeline:
38  # Siapkan mesin pencocok, lalu muat gallery + setelan dari disk.
39  # Sets up the matcher and loads the saved settings.
40  # Startup must use the latest PSO result and enrolled faces.
41  # Builds KNN with the configured k, then calls refresh_model().
42      def __init__(self) -> None:
44          self.knn = FaceKNNClassifier(k=settings.knn_default_k)   # pencocok KNN, k awal = 3 dari config
45          self.active_threshold = settings.recognition_threshold   # ambang awal = 0.68 dari config
46          self.refresh_model()                                     # langsung timpa dengan nilai dari active_model.json
```
→ L46 penting: nilai config hanya **cadangan**. Kalau hasil PSO ada, itu yang dipakai. Ini jawaban kalau ditanya "PSO-nya kepakai atau tidak?" → kepakai, lewat `refresh_model()`.

## L48-65 — `refresh_model()`
```
48  # Muat ulang setelan (k, threshold) dan semua wajah terdaftar.
49  # Reloads k, threshold, and enrolled faces from disk.
50  # Enrollment and PSO can change them while the app runs.
51  # Reads active_model.json, then refits KNN on the gallery.
52      def refresh_model(self) -> None:
57          model_info = model_manager.get_active_model_info()       # baca storage/model_artifacts/active_model.json
58          self.knn.k = int(model_info.get("knn", {}).get("k", settings.knn_default_k))   # k hasil PSO (fallback config)
59          self.active_threshold = float(
60              model_info.get("threshold", settings.recognition_threshold)                # threshold hasil PSO (fallback 0.68)
61          )
63          features, labels = default_gallery.get_all()             # X: matriks N×8100, y: list user_id
64          if len(labels) > 0:                                      # gallery kosong → JANGAN fit (biar GALLERY_EMPTY)
65              self.knn.fit(features, labels)                       # tanam semua sampel ke index KNN
```
→ Dipanggil di 3 tempat: L46 (startup), L184 (tiap verifikasi), dan oleh enrollment service setelah sampel baru masuk. Efeknya: peserta yang baru enrollment langsung bisa check-in tanpa restart.

## L67-139 — `extract_face_descriptor()` = tahap 1+2+3 sekaligus
```
67  # Tahap 1-3 sekaligus: base64 -> deteksi -> quality check -> 128x128 -> 8100 angka.
72      def extract_face_descriptor(
73          self, image_data: str, require_quality_check: bool = True    # flag: CV Lab boleh lewati quality check
74      ) -> Dict[str, Any]:
88          # Stage 1A: Decode base64 image from browser.
89          image, err = decode_base64_image(image_data)                  # string base64 → array BGR
90          # Stop if the image cannot be decoded.
91          if image is None:
92              return {
93                  "ok": False,
94                  "failure_code": "INVALID_IMAGE",                      # kode gagal: gambar rusak
95                  "reason": f"Image decoding error: {err}",             # pesan untuk log
96                  "details": {},
97              }
99          # Stage 1B: Detect faces and validate image quality.
101         boxes = face_detector.detect_faces(image)                    # daftar kotak (x,y,w,h); bisa 0/1/banyak
103         if require_quality_check:
104             quality = validate_face_quality(image, boxes)            # tepat 1 wajah + posisi + blur + cahaya
105             if not quality["passed"]:
106                 return {
107                     "ok": False,
108                     "failure_code": "QUALITY_CHECK_FAILED",          # dibedakan dari mismatch identitas
109                     "reason": quality["reason"],                     # pesan siap tampil di UI
110                     "details": quality.get("details", {}),           # skor sharpness & brightness
111                 }
113         elif len(boxes) == 0:                                        # mode tanpa quality check tetap wajib ada wajah
114             return {
115                 "ok": False,
116                 "failure_code": "QUALITY_CHECK_FAILED",
117                 "reason": "No face detected in the image. Please face the camera directly.",
118                 "details": {"faces_found": 0},
119             }
121         # Stage 1C: Crop face ROI with padding.
123         roi = face_detector.extract_face_roi(image, boxes[0])        # ambil wajah pertama + margin 10%
125         # Stage 2: Grayscale + 128x128 resize + histogram equalization.
127         preprocessed = preprocess_face(roi, target_size=settings.target_face_size)   # 128×128 abu-abu, kontras rata
129         # Stage 3: Extract 8,100-d L2-normalized HOG feature vector.
131         hog_features, _ = hog_extractor.extract_features(preprocessed)               # _ = hog_image dibuang
133         return {
134             "ok": True,
135             "image": image,                                          # gambar asli (dipakai CV Lab)
136             "box": boxes[0],                                         # kotak wajah (digambar sebagai overlay)
137             "roi": roi,                                              # potongan wajah (ditampilkan CV Lab)
138             "features": hog_features,                                # vektor 8100 → masuk tahap 4
139         }
```
→ Aman memakai `boxes[0]` karena L104/L113 sudah memastikan tepat satu wajah.

## L141-268 — `verify_claimed_identity()` = tahap 4+5 + keputusan
```
141 # Keputusan akhir: wajah di kamera milik pemilik tiket atau bukan.
146     def verify_claimed_identity(
147         self,
148         image_data: str,                 # frame kamera base64
149         claimed_user_id: str,            # user_id dari QR tiket
150     ) -> Dict[str, Any]:
165         # Start timing before any image work.
166         start_time = time.time()                                  # stopwatch mulai
168         # Run Stages 1-3 to get live face descriptor.
169         extracted = self.extract_face_descriptor(image_data, require_quality_check=True)
171         if not extracted["ok"]:                                   # gagal decode / quality → teruskan apa adanya
172             return {
173                 "verified": False,
174                 "reason": extracted["reason"],
175                 "failure_code": extracted["failure_code"],
176                 "details": extracted.get("details", {}),
177             }
180         hog_features = extracted["features"]                      # tahap 4 hanya butuh vektor
182         # Ensure KNN has the latest enrolled faces and threshold.
184         self.refresh_model()                                      # muat ulang gallery + k + threshold
186         if not self.knn.is_fitted():                              # gallery kosong
187             return {
188                 "verified": False,
189                 "reason": "System facial gallery is currently uninitialized",
190                 "failure_code": "GALLERY_EMPTY",                  # fail-closed, bukan fail-open
191                 "details": {},
192             }
194         # Stage 4: Run KNN classification and compute distance to claimed owner.
196         knn_res = self.knn.predict_with_distances(hog_features)   # 1:N — "ini siapa" (k=3, voting)
198         claimed_dist_res = self.knn.compute_distance_to_claimed_user(
199             hog_features, claimed_user_id                         # 1:1 — jarak HANYA ke wajah pemilik tiket
200         )
202         latency_ms = (time.time() - start_time) * 1000            # latency sebelum menyusun respons
205         if not claimed_dist_res["has_enrolled_samples"]:          # pemilik tiket belum enrollment
206             return {
207                 "verified": False,
208                 "reason": "Ticket owner has not completed facial enrollment",
209                 "failure_code": "NO_ENROLLED_SAMPLES",
210                 "latency_ms": latency_ms,
211                 "details": {},
212             }
215         owner_distance = claimed_dist_res["min_distance"]         # jarak terdekat ke gallery pemilik
216         predicted_user_id = knn_res["predicted_label"]            # hasil voting mayoritas KNN
218         # Stage 5 decision check: distance must be within threshold AND identity must match.
220         within_threshold = owner_distance <= self.active_threshold            # syarat A: ≤ threshold hasil PSO
222         nearest_neighbor_id = (
223             knn_res["neighbor_labels"][0] if knn_res["neighbor_labels"] else None   # tetangga ke-1
224         )
226         identity_matches = (predicted_user_id == claimed_user_id) or (
227             nearest_neighbor_id == claimed_user_id                            # syarat B: voting ATAU tetangga-1
228         )
231         if identity_matches and within_threshold:                 # DAN — dua-duanya wajib lolos
232             return {
233                 "verified": True,
234                 "reason": "Facial verification successful: identity matched",
235                 "failure_code": None,                             # None = sukses
236                 "owner_distance": float(round(owner_distance, 4)),# angka keputusan (audit)
237                 "threshold": float(self.active_threshold),        # ambang yang dipakai ikut dicatat
238                 "confidence": float(round(knn_res["confidence_score"], 4)),   # 1/(1+d), heuristik
239                 "latency_ms": latency_ms,
240                 "details": {
241                     "predicted_id": predicted_user_id,            # kata KNN
242                     "claimed_id": claimed_user_id,                # kata tiket
243                     "neighbor_distances": knn_res["neighbor_distances"],   # 3 jarak terdekat
244                 },
245             }
247         failure_reason = "Face does not match the ticket owner"   # default
248         if not within_threshold:
249             failure_reason = (
250                 f"Face distance ({owner_distance:.3f}) exceeds threshold ({self.active_threshold:.3f})"
251             )                                                     # sebab 1: wajah terlalu jauh dari gallery
252         elif not identity_matches:
253             failure_reason = "Face classified as a different identity"   # sebab 2: KNN bilang orang lain
255         return {
256             "verified": False,
257             "reason": failure_reason,
258             "failure_code": "IDENTITY_MISMATCH",
259             "owner_distance": float(round(owner_distance, 4)),
260             "threshold": float(self.active_threshold),
261             "confidence": float(round(knn_res["confidence_score"], 4)),
262             "latency_ms": latency_ms,
263             "details": {
264                 "predicted_id": predicted_user_id,
265                 "claimed_id": claimed_user_id,
266                 "neighbor_distances": knn_res["neighbor_distances"],
267             },
268         }
```
→ L124-127 urutan penting: jarak dulu, identitas kedua. Pesan beda untuk dua sebab berbeda, supaya operator tahu harus memperbaiki pose atau mencurigai tiket dipinjamkan.

## L271-273 — Singleton
```
271 # Shared global pipeline instance (inference_engine kept as alias).
272 biometric_pipeline = BiometricPipeline()      # dibuat sekali saat modul di-import
273 inference_engine = biometric_pipeline         # alias nama lama, kompatibilitas
```
→ Alias penting: `checkin_service.py` memanggil `inference_engine`, `cv_lab` memanggil `biometric_pipeline`. Objeknya sama.

---

# 2. `app/biometrics/s2_preprocessing.py` — 105 baris

Peran: menyeragamkan wajah sebelum HOG. Tanpa tahap ini, ukuran & warna beda → vektor beda panjang.

## L16-39 — `convert_to_grayscale()`
```
20  def convert_to_grayscale(bgr_image: np.ndarray) -> np.ndarray:
30      if len(bgr_image.shape) == 2:            # sudah grayscale (2 dimensi) → langsung balikan
31          return bgr_image
34      b = bgr_image[:, :, 0].astype(np.float32)   # kanal 0 = Blue (urutan OpenCV BGR)
35      g = bgr_image[:, :, 1].astype(np.float32)   # kanal 1 = Green
36      r = bgr_image[:, :, 2].astype(np.float32)   # kanal 2 = Red
38      gray = 0.2989 * r + 0.5870 * g + 0.1140 * b   # rumus luminans BT.601 (mata peka hijau)
39      return np.clip(gray, 0, 255).astype(np.uint8) # jepit ke 0-255, balikan ke uint8
```
→ Kalau ditanya "kenapa tidak `cv2.cvtColor` saja?": rumusnya sama (BT.601), tapi ditulis manual supaya bisa dijelaskan di laporan. `float32` mencegah overflow sebelum clip.

## L42-57 — `resize_face()`
```
46  def resize_face(image: np.ndarray, target_size: int = 128) -> np.ndarray:
57      return cv2.resize(image, (target_size, target_size), interpolation=cv2.INTER_LINEAR)
```
→ `INTER_LINEAR` = bilinear: rata-rata 4 piksel terdekat, tepi tetap halus. Ini yang mengunci HOG selalu 8.100 angka.

## L60-74 — `normalize_lighting()`
```
64  def normalize_lighting(gray_image: np.ndarray) -> np.ndarray:
74      return cv2.equalizeHist(gray_image)      # regangkan histogram → kontras rata
```
→ Tujuan: wajah sama di ruangan gelap dan terang menghasilkan vektor mirip. Ini menekan FRR di venue.

## L77-105 — `preprocess_face()` (gabungan)
```
81  def preprocess_face(
82      bgr_roi: np.ndarray, target_size: int = 128, equalize: bool = True
83  ) -> np.ndarray:
98      gray = convert_to_grayscale(bgr_roi)              # 1) buang warna
100     resized = resize_face(gray, target_size=target_size)   # 2) paksa 128×128
102     if equalize:                                      # 3) opsional
104         return normalize_lighting(resized)            #    ratakan kontras
105     return resized                                    #    atau balikan tanpa equalize
```
→ Urutan 1-2-3 tidak boleh ditukar: equalize setelah resize supaya statistik histogram berlaku pada ukuran final.

---

# 3. `app/biometrics/s3_hog_features.py` — 169 baris

Peran: 128×128 → 8.100 angka yang menangkap arah tepi (mata, hidung, rahang), lalu diskalakan ke panjang 1.

## L32-59 — `__init__` + turunan dimensi
```
32  def __init__(
34      orientations: int = 9,                 # 9 bin arah (0°-180°, gradien tak bertanda)
35      pixels_per_cell: Tuple[int, int] = (8, 8),      # 1 cell = 8×8 piksel
36      cells_per_block: Tuple[int, int] = (2, 2),      # normalisasi lintas 2×2 cell
37      block_norm: str = "L2-Hys",            # L2 → clip 0.2 → L2
38      target_size: int = 128,
39  ):
47      self.orientations = orientations
48      self.pixels_per_cell = pixels_per_cell
49      self.cells_per_block = cells_per_block
50      self.block_norm = block_norm
51      self.target_size = target_size
53      cells_x = target_size // pixels_per_cell[0]        # 128 // 8 = 16 cell per baris
54      cells_y = target_size // pixels_per_cell[1]        # 16 cell per kolom
55      blocks_x = cells_x - cells_per_block[0] + 1        # 16 - 2 + 1 = 15 posisi block
56      blocks_y = cells_y - cells_per_block[1] + 1        # 15
57      self.expected_dim = (
58          blocks_x * blocks_y * (cells_per_block[0] * cells_per_block[1]) * orientations
59      )                                                  # 15×15×4×9 = 8100
```
→ Angka 8.100 bisa diturunkan di depan dosen: `15 × 15 × 4 × 9`. Kalau salah satu setelan diubah, `expected_dim` berubah dan gallery lama jadi tidak kompatibel — itu sebabnya nilai ini disimpan di config, bukan hardcode.

## L66-123 — `extract_features()`
```
66  def extract_features(
68      preprocessed_gray: np.ndarray,        # input 128×128 grayscale
69      visualize: bool = False,              # True hanya untuk CV Lab
70  ) -> Tuple[np.ndarray, Optional[np.ndarray]]:
84      if preprocessed_gray.shape != (self.target_size, self.target_size):   # pengaman
85          preprocessed_gray = cv2.resize(
86              preprocessed_gray,
87              (self.target_size, self.target_size),
88              interpolation=cv2.INTER_LINEAR,
89          )
93      if visualize:                          # jalur CV Lab
95          features, hog_image = hog(
96              preprocessed_gray,
97              orientations=self.orientations,     # 9 arah
98              pixels_per_cell=self.pixels_per_cell,
99              cells_per_block=self.cells_per_block,
100             block_norm=self.block_norm,
101             visualize=True,                     # sekalian gambar peta HOG
102         )
103     else:                                   # jalur produksi
104         features = hog(                     # cell 8x8 x 9 arah, blok 2x2 → 8.100 angka
105             preprocessed_gray,
106             orientations=self.orientations,
107             pixels_per_cell=self.pixels_per_cell,
108             cells_per_block=self.cells_per_block,
109             block_norm=self.block_norm,
110             visualize=False,
111         )
112         hog_image = None                    # produksi tidak butuh gambar
116     features = features.astype(np.float32)  # float32: hemat memori, cukup presisi
118     norm = float(np.linalg.norm(features))  # panjang vektor sebelum normalisasi
120     if norm > 1e-7:                         # hindari bagi nol (gambar hitam total)
121         features = features / norm          # → ‖features‖₂ = 1.0
123     return features, hog_image
```
→ L120-121 baris terpenting untuk ambang: setelah normalisasi, jarak Euclidean maksimum dua vektor = √2 ≈ 1,414. Itu alasan threshold di kisaran 0,4–1,2 masuk akal.

## L131-159 — `compute_gradients_manual()` (hanya visualisasi)
```
131 def compute_gradients_manual(self, gray_image: np.ndarray) -> Dict[str, np.ndarray]:
141     img_float = gray_image.astype(np.float32)
144     kernel_x = np.array([[-1, 0, 1]], dtype=np.float32)     # turunan horizontal: kanan - kiri
145     kernel_y = np.array([[-1], [0], [1]], dtype=np.float32) # turunan vertikal: bawah - atas
147     gx = cv2.filter2D(img_float, -1, kernel_x)             # konvolusi Gx
148     gy = cv2.filter2D(img_float, -1, kernel_y)             # konvolusi Gy
151     magnitude = np.sqrt(gx**2 + gy**2)                     # kekuatan tepi
152     orientation = np.mod(np.arctan2(gy, gx) * (180.0 / np.pi), 180.0)  # arah 0-180°
154     return {
155         "gx": gx, "gy": gy,
157         "magnitude": magnitude,
158         "orientation": orientation,
159     }
```
→ Jujur kalau ditanya: fungsi ini **tidak** dipakai membentuk vektor fitur. Hanya untuk gambar penjelas di CV Lab dan lampiran metodologi. Pipeline produksi memakai `skimage.hog`.

## L163-169 — Singleton extractor
```
163 hog_extractor = HOGFeatureExtractor(
164     orientations=settings.hog_orientations,
165     pixels_per_cell=(settings.hog_pixels_per_cell, settings.hog_pixels_per_cell),
166     cells_per_block=(settings.hog_cells_per_block, settings.hog_cells_per_block),
167     block_norm=settings.hog_block_norm,
168     target_size=settings.target_face_size,
169 )
```
→ Semua parameter dari `app/config.py`. Ubah config → dimensi vektor berubah → gallery harus dibangun ulang.

---

# 4. `app/biometrics/s1_detection.py` — 408 baris

Peran: base64 → gambar → cari wajah → cek kualitas → potong ROI. Semua kegagalan di sini menghentikan pipeline lebih awal (murah).

## L1-9 — Docstring: 4 tugas tahap 1
```
 1  """
 5  1. Converts raw base64/byte image data from the browser camera into an OpenCV image.
 6  2. Finds where the face is located in the image (bounding box: x, y, width, height).
 7  3. Checks if the image is good enough (exactly 1 face, centered, sharp, good lighting).
 8  4. Crops just the face area (ROI) to pass into Stage 2 (preprocessing).
 9  """
```

## L11-33 — Import + deteksi ketersediaan MediaPipe
```
11  import base64          # decode string base64
12  import os              # cek path model
13  import re              # regex buang prefix data-URL
14  from typing import ... # tipe
16  import cv2             # OpenCV: decode, deteksi Haar, filter, resize
17  import numpy as np     # operasi array
19  from app.config import settings    # path model & confidence dari config
21  mp: Any = None                     # placeholder modul MediaPipe
22  mp_python: Any = None              # placeholder submodul python
23  mp_vision: Any = None              # placeholder submodul vision
26  try:
27      import mediapipe as mp                        # engine deteksi utama (BlazeFace)
28      from mediapipe.tasks import python as mp_python
29      from mediapipe.tasks.python import vision as mp_vision
31      HAS_MEDIAPIPE = True                          # tersedia → boleh dicoba
32  except ImportError:
33      HAS_MEDIAPIPE = False                         # tidak ada → langsung pakai Haar
```
→ Poin presentasi: sistem **tidak wajib** MediaPipe. Kalau library tidak ada di mesin dosen, deteksi tetap jalan lewat Haar Cascade. Ini pilihan desain untuk portabilitas, bukan kekurangan.

## L40-53 — `decode_image_from_bytes()`
```
40  def decode_image_from_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
49      if not image_bytes:                          # byte kosong → gagal
50          return None
52      nparr = np.frombuffer(image_bytes, np.uint8) # byte → array 1D uint8
53      return cv2.imdecode(nparr, cv2.IMREAD_COLOR) # decode otomatis format → BGR 3 kanal
```
→ `cv2.imdecode` menebak format dari header file (JPEG/PNG). Tidak perlu tahu ekstensi.

## L61-89 — `decode_base64_image()`
```
61  def decode_base64_image(data_url_or_b64: str) -> Tuple[Optional[np.ndarray], Optional[str]]:
71      if not data_url_or_b64:                      # string kosong
72          return None, "Empty image data received"
75      match = re.match(r"^data:image/([a-zA-Z0-9\+\-\.]+);base64,(.+)$", data_url_or_b64)
76      b64_str = match.group(2) if match else data_url_or_b64   # ambil bagian setelah koma
79      try:
80          image_bytes = base64.b64decode(b64_str)  # teks base64 → byte gambar
81      except Exception as exc:
82          return None, f"Failed to base64-decode image: {exc}"  # base64 rusak
85      image = decode_image_from_bytes(image_bytes) # byte → matriks piksel
86      if image is None:
87          return None, "Decoded bytes could not be parsed as a valid image"
89      return image, None                           # (gambar, None) = sukses
```
→ Dua format diterima: data-URL penuh (`data:image/jpeg;base64,...`) atau base64 polos. Alasannya, browser kadang mengirim `canvas.toDataURL()` dan kadang string mentah.

## L96-111 — `encode_image_to_base64()`
```
96  def encode_image_to_base64(image: np.ndarray, ext: str = ".jpg") -> str:
106     success, buffer = cv2.imencode(ext, image)   # gambar → byte terkompresi
107     if not success:
108         return ""                                # gagal encode → string kosong
109     b64_data = base64.b64encode(buffer).decode("utf-8")   # byte → teks base64
110     mime = "image/png" if ext.lower() == ".png" else "image/jpeg"
111     return f"data:{mime};base64,{b64_data}"      # bungkus jadi data-URL
```
→ Arah sebaliknya. Dipakai CV Lab untuk mengirim gambar antar-tahap ke browser (JSON tidak bisa memuat array numpy).

## L118-158 — `class FaceDetector.__init__`
```
118 class FaceDetector:
129     def __init__(
131         model_path: Optional[str] = None,          # path .tflite BlazeFace
132         min_confidence: float = 0.5,               # ambang keyakinan deteksi
133     ):
137         self.model_path = model_path or settings.face_detector_model_path   # dari config
138         self.mp_detector: Any = None               # kosong = belum siap
139         self.cascade: Optional[cv2.CascadeClassifier] = None
142         if HAS_MEDIAPIPE and os.path.exists(self.model_path):    # syarat: library ada DAN model ada
143             try:
144                 base_options = mp_python.BaseOptions(model_asset_path=self.model_path)
145                 options = mp_vision.FaceDetectorOptions(
146                     base_options=base_options,
147                     min_detection_confidence=min_confidence,     # 0.5
148                 )
149                 self.mp_detector = mp_vision.FaceDetector.create_from_options(options)
150             except Exception:
151                 self.mp_detector = None            # gagal load → diam-diam pakai Haar
154         haarcascades_dir = getattr(getattr(cv2, "data", None), "haarcascades", "")
155         default_path = os.path.join(
156             haarcascades_dir, "haarcascade_frontalface_default.xml"   # model bawaan OpenCV
157         )
158         self.cascade = cv2.CascadeClassifier(default_path)           # cadangan SELALU disiapkan
```
→ L150-151 sengaja tidak melempar error: model deteksi gagal dimuat bukan alasan menghentikan aplikasi. Cadangan Haar sudah ada di L158. Kalau dosen tanya "kalau MediaPipe error saat jalan?", jawabannya ada di L199-201.

## L165-212 — `detect_faces()`
```
165     def detect_faces(self, image: np.ndarray, **kwargs) -> List[Tuple[int, int, int, int]]:
177         if self.mp_detector is not None:                     # jalur utama
178             try:
181                 rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)  # MediaPipe butuh RGB, OpenCV BGR
182                 mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
183                 result = self.mp_detector.detect(mp_image)    # inferensi BlazeFace
185                 img_h, img_w = image.shape[:2]                # ukuran frame
186                 boxes: List[Tuple[int, int, int, int]] = []
188                 for det in result.detections:                 # tiap wajah terdeteksi
189                     bbox = det.bounding_box
191                     x = max(0, int(bbox.origin_x))            # jepit kiri
192                     y = max(0, int(bbox.origin_y))            # jepit atas
193                     w = min(img_w - x, int(bbox.width))       # jepit lebar agar tidak keluar frame
194                     h = min(img_h - y, int(bbox.height))      # jepit tinggi
195                     if w > 0 and h > 0:                       # buang kotak tak valid
196                         boxes.append((x, y, w, h))
197                 return boxes                                  # selesai, tidak lanjut ke Haar
199             except RuntimeError:
201                 self.mp_detector = None                       # matikan MediaPipe, jatuh ke Haar
204         if self.cascade is None:                              # tidak ada cadangan
205             return []                                         # → dianggap tidak ada wajah
207         gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
209         faces = self.cascade.detectMultiScale(
210             gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
211         )
212         return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]
```
Arti tiga parameter Haar:
- `scaleFactor=1.1` → tiap putaran gambar diperkecil 10%; makin kecil makin teliti, makin lambat.
- `minNeighbors=5` → butuh 5 kotak bertumpuk agar dianggap wajah; menekan deteksi palsu.
- `minSize=(60,60)` → wajah < 60 px tidak diproses (terlalu jauh / tidak berguna untuk HOG).

## L218-243 — `extract_face_roi()`
```
218     def extract_face_roi(
220         image: np.ndarray,
221         box: Tuple[int, int, int, int],     # (x, y, w, h)
222         padding_ratio: float = 0.1,         # margin 10% per sisi
223     ) -> np.ndarray:
234         x, y, w, h = box
236         img_h, img_w = image.shape[:2]      # batas frame
238         pad_x, pad_y = int(w * padding_ratio), int(h * padding_ratio)   # 10% lebar & tinggi
240         return image[
241             max(0, y - pad_y) : min(img_h, y + h + pad_y),    # baris (atas-bawah), dijepit
242             max(0, x - pad_x) : min(img_w, x + w + pad_x),    # kolom (kiri-kanan), dijepit
243         ]
```
→ Padding 10% memasukkan dagu & dahi. HOG membaca tepi; wajah yang terpotong tepat di tulang pipi kehilangan informasi bentuk.

## L250-260 — `check_blur()`
```
250 def check_blur(gray_image: np.ndarray, min_variance: float = 40.0) -> Tuple[bool, float]:
258     laplacian = cv2.Laplacian(gray_image, cv2.CV_64F)   # turunan kedua: deteksi tepi
259     variance = float(laplacian.var())                   # varians = ukuran ketajaman
260     return (variance >= min_variance), variance         # lulus kalau ≥ 40
```
→ Gambar blur = tepi hilang = varians kecil. Ambang 40 adalah nilai empiris untuk frame webcam; sebutkan itu kalau ditanya asal angkanya.

## L267-278 — `check_brightness()`
```
267 def check_brightness(
268     gray_image: np.ndarray, min_mean: float = 30.0, max_mean: float = 235.0
269 ) -> Tuple[bool, float]:
276     mean_val = float(np.mean(gray_image))     # rata-rata intensitas 0-255
277     is_ok = min_mean <= mean_val <= max_mean  # 30 ≤ rata-rata ≤ 235
278     return is_ok, mean_val
```
→ Batas bawah 30 = terlalu gelap, batas atas 235 = wash out (nyaris putih total).

## L286-312 — `check_face_position()`
```
286 def check_face_position(
287     box: Tuple[int, int, int, int],
288     frame_shape: Tuple[int, int],
289 ) -> Tuple[bool, str]:
296     h_frame, w_frame = frame_shape[:2]
297     x, y, w, h = box
301     if w < (w_frame * 0.1) or h < (h_frame * 0.1):
302         return False, "Face is too far from camera"        # wajah < 10% frame = terlalu jauh
306     cx = x + w / 2.0                                       # titik tengah wajah
307     cy = y + h / 2.0
309     if not (0.1 * w_frame <= cx <= 0.9 * w_frame and 0.1 * h_frame <= cy <= 0.9 * h_frame):
310         return False, "Face is too close to the edge of the camera"   # di luar area tengah 80%
312     return True, "Face position is good"
```
→ Pesan error spesifik, bukan "gagal". Operator di gate langsung tahu harus mundur, maju, atau bergeser.

## L321-402 — `validate_face_quality()`
```
321 def validate_face_quality(
322     image: np.ndarray,
323     detected_boxes: List[Tuple[int, int, int, int]],
324 ) -> Dict[str, Any]:
336     if len(detected_boxes) == 0:
337         return {"passed": False, "reason": "No face detected in the frame",
340                 "details": {"faces_found": 0}}
343     if len(detected_boxes) > 1:
344         return {"passed": False,
346                 "reason": "Multiple faces detected. Please ensure only one person is in frame",
347                 "details": {"faces_found": len(detected_boxes)}}   # tolak, bukan pilih yang terbesar
350     box = detected_boxes[0]                       # lolos cek jumlah → ambil satu-satunya
352     pos_ok, pos_msg = check_face_position(box, image.shape)
353     if not pos_ok:
354         return {"passed": False, "reason": pos_msg, "details": {"box": box}}
361     x, y, w, h = box
363     face_roi = image[y : y + h, x : x + w]        # crop wajah saja
364     gray_roi = (
365         cv2.cvtColor(face_roi, cv2.COLOR_BGR2GRAY)
366         if len(face_roi.shape) == 3
367         else face_roi                              # sudah grayscale
368     )
371     sharp_ok, lap_var = check_blur(gray_roi)
372     if not sharp_ok:
373         return {"passed": False,
375                 "reason": f"Image is too blurry (sharpness score: {lap_var:.1f}). Hold camera steady",
376                 "details": {"sharpness": lap_var}}
380     bright_ok, bright_val = check_brightness(gray_roi)
381     if not bright_ok:
382         reason = ("Lighting is too dark" if bright_val < 30.0
385                   else "Lighting is too bright / washed out")
387         return {"passed": False,
389                 "reason": f"{reason} (brightness: {bright_val:.1f}). Adjust your light",
390                 "details": {"brightness": bright_val}}
393     return {"passed": True, "reason": "Image quality is optimal",
396             "details": {"faces_found": 1, "box": box,
399                        "sharpness": lap_var, "brightness": bright_val}}
```
→ Empat cek berurutan, **berhenti di kegagalan pertama** (murah → mahal). L363 mengukur blur & cahaya **hanya di area wajah**, bukan seluruh frame: latar gelap tidak boleh membuat wajah yang terang ikut ditolak.

## L406-408 — Singleton detektor
```
406 face_detector = FaceDetector(
407     min_confidence=settings.face_detection_min_confidence
408 )
```
→ Dibuat sekali saat import, dipakai bersama oleh enrollment, check-in, dan CV Lab. Model dimuat sekali, bukan per frame.

---

# 5. `app/biometrics/s4_knn_matching.py` — 406 baris

Peran: dua kelas. `FeatureGallery` = gudang data (X: N×8100, y: user_id). `FaceKNNClassifier` = mesin pencari tetangga terdekat.

## L26-55 — `class FeatureGallery.__init__`
```
26  class FeatureGallery:
36      def __init__(self, gallery_path: Optional[str] = None, meta_path: Optional[str] = None):
41          self.gallery_path = gallery_path or os.path.join(settings.features_dir, "gallery.npz")
42          if meta_path:
43              self.meta_path = meta_path                       # meta eksplisit (dipakai test)
44          elif gallery_path:
45              base, _ = os.path.splitext(gallery_path)
46              self.meta_path = f"{base}_meta.json"             # turunan: gallery.npz → gallery_meta.json
47          else:
48              self.meta_path = os.path.join(settings.features_dir, "gallery_meta.json")
51          self.features: np.ndarray = np.empty((0, 8100), dtype=np.float32)   # X kosong, 8100 kolom
53          self.labels: List[str] = []          # y: user_id per baris X
54          self.sample_ids: List[str] = []      # id sampel (untuk hapus per sampel)
55          self.load()                          # langsung baca dari disk
```
→ Path bisa di-override supaya unit test memakai folder sementara, bukan gallery produksi. Ini alasan konstruktor menerima argumen.

## L62-88 — `load()`
```
62      def load(self) -> bool:
69          if os.path.exists(self.gallery_path) and os.path.exists(self.meta_path):   # dua file harus ada
70              try:
71                  data = np.load(self.gallery_path)                # baca .npz terkompresi
72                  self.features = data["features"].astype(np.float32)   # matriks N×8100
75                  if len(self.features) > 0:
76                      norms = np.linalg.norm(self.features, axis=1, keepdims=True)  # panjang tiap baris
77                      norms[norms < 1e-7] = 1.0                    # hindari bagi nol
78                      self.features = self.features / norms        # normalisasi ulang saat load
80                  with open(self.meta_path, "r", encoding="utf-8") as f:
81                      meta = json.load(f)
82                      self.labels = meta.get("labels", [])
83                      self.sample_ids = meta.get("sample_ids", [])
84                  return True
85              except Exception as exc:
86                  print(f"Warning: Failed to load gallery: {exc}")  # rusak → peringatan, lanjut kosong
87                  return False
88          return False                                            # file belum ada (instalasi baru)
```
→ L75-78: normalisasi diulang saat load. Alasannya, file bisa berasal dari versi lama atau diedit manual; vektor non-unit akan merusak skala jarak.

## L94-119 — `save()`
```
94      def save(self) -> None:
99          os.makedirs(os.path.dirname(self.gallery_path), exist_ok=True)   # pastikan folder ada
101         if len(self.features) > 0:
102             norms = np.linalg.norm(self.features, axis=1, keepdims=True)
103             norms[norms < 1e-7] = 1.0
104             self.features = (self.features / norms).astype(np.float32)   # normalisasi sebelum tulis
107         np.savez_compressed(self.gallery_path, features=self.features)  # matriks N×8100 → gallery.npz
109         with open(self.meta_path, "w", encoding="utf-8") as f:
110             json.dump(
111                 {
112                     "labels": self.labels,
113                     "sample_ids": self.sample_ids,
114                     "count": len(self.labels),                       # jumlah sampel
115                     "feature_dim": int(self.features.shape[1]) if len(self.features) > 0 else 8100,
116                 },
117                 f, indent=2,
118             )
```
→ Dua file, dua peran: `.npz` untuk angka (kompak, cepat), `.json` untuk label (bisa dibaca manusia saat debugging).

## L125-152 — `add_features()`
```
125     def add_features(self, user_id: str, sample_id: str, feature_vector: np.ndarray) -> None:
136         feat = feature_vector.reshape(1, -1).astype(np.float32)   # 8100 → bentuk (1, 8100)
138         norm = float(np.linalg.norm(feat))
139         if norm > 1e-7:
140             feat = feat / norm                                    # jaga unit length
143         if len(self.features) == 0:
144             self.features = feat                                  # sampel pertama mengisi matriks kosong
145         else:
146             self.features = np.vstack([self.features, feat])      # tambah satu baris
149         self.labels.append(user_id)                               # label sejajar baris
150         self.sample_ids.append(sample_id)
152         self.save()                                               # langsung simpan → tahan crash
```
→ Ini inti "enrollment = append, bukan training ulang". Karena KNN tidak punya parameter yang dilatih, menambah baris = menambah pengetahuan model.

## L158-173 — `remove_user()`
```
158     def remove_user(self, user_id: str) -> None:
162         indices = [i for i, lbl in enumerate(self.labels) if lbl != user_id]   # pertahankan baris user lain
163         if len(indices) == len(self.labels):
164             return                                            # user tidak ada → tidak ada yang berubah
165         if len(indices) == 0:                                 # user terakhir dihapus
166             self.features = np.empty((0, 8100), dtype=np.float32)
167             self.labels = []
168             self.sample_ids = []
169         else:
170             self.features = self.features[indices]            # saring matriks
171             self.labels = [self.labels[i] for i in indices]
172             self.sample_ids = [self.sample_ids[i] for i in indices]
173         self.save()
```
→ Ini bukti "hak hapus data biometrik" (UU PDP) benar-benar ada di kode, bukan hanya di slide.

## L179-217 — Fungsi baca: `get_user_features`, `get_all`, `count`, `unique_users`
```
179     def get_user_features(self, user_id: str) -> np.ndarray:
183         indices = [i for i, lbl in enumerate(self.labels) if lbl == user_id]   # baris milik user ini
184         if not indices:
185             return np.empty((0, 8100), dtype=np.float32)      # kosong = belum enrollment
186         return self.features[indices]
192     def get_all(self) -> Tuple[np.ndarray, List[str]]:
201         return self.features, self.labels                     # (X, y) utuh untuk KNN & PSO
207     def count(self) -> int:
209         return len(self.labels)                               # jumlah SAMPEL, bukan jumlah orang
215     def unique_users(self) -> List[str]:
217         return list(set(self.labels))                         # jumlah ORANG unik
```
→ Bedakan `count()` vs `unique_users()` saat presentasi: 54 sampel ≠ 54 orang. Di data sekarang: 54 sampel, 5 orang.

## L224-243 — `class FaceKNNClassifier.__init__`
```
224 class FaceKNNClassifier:
234     def __init__(self, k: int = 3, metric: str = "euclidean", weights: str = "uniform"):
238         self.k = k                                  # jumlah tetangga (bisa diubah PSO)
239         self.metric = metric                        # jarak Euclidean
240         self.weights = weights                      # uniform = tiap tetangga bersuara sama
241         self.classifier: Optional[KNeighborsClassifier] = None   # kosong sampai fit()
242         self.fitted_features: Optional[np.ndarray] = None
243         self.fitted_labels: List[str] = []
```

## L249-276 — `fit()`
```
249     def fit(self, features: np.ndarray, labels: List[str]) -> None:
258         if len(labels) == 0:                       # gallery kosong
259             self.classifier = None                 # → is_fitted() jadi False
260             self.fitted_features = None
261             self.fitted_labels = []
262             return
264         self.fitted_features = np.asarray(features, dtype=np.float32)
265         self.fitted_labels = list(labels)
269         effective_k = max(1, min(self.k, len(self.fitted_labels)))   # k ≤ jumlah sampel
270         self.classifier = KNeighborsClassifier(
271             n_neighbors=effective_k,
272             metric=self.metric,
273             weights=self.weights,
274         )
276         self.classifier.fit(self.fitted_features, self.fitted_labels)  # "latih" = simpan X dan y
```
→ Kalimat untuk dosen: **KNN tidak belajar apa pun.** `fit()` hanya menyimpan seluruh gallery. Karena itu enrollment bisa instan dan hasilnya bisa dijelaskan.

## L282-284 — `is_fitted()`
```
282     def is_fitted(self) -> bool:
284         return self.classifier is not None and len(self.fitted_labels) > 0
```
→ Dipakai pipeline untuk mengembalikan `GALLERY_EMPTY` alih-alih menabrak index kosong.

## L292-346 — `predict_with_distances()`
```
292     def predict_with_distances(
294         feature_vector: np.ndarray,
295         k: Optional[int] = None,
296     ) -> Dict[str, Any]:
308         if not self.is_fitted():
309             return {"predicted_label": None, "min_distance": float("inf"),
312                     "neighbor_labels": [], "neighbor_distances": [],
314                     "confidence_score": 0.0}                 # tak ada gallery → tak ada jawaban
318         feat = feature_vector.reshape(1, -1).astype(np.float32)   # (1, 8100)
320         effective_k = max(1, min(k or self.k, len(self.fitted_labels)))
323         nn = NearestNeighbors(n_neighbors=effective_k, metric=self.metric)
325         nn.fit(self.fitted_features)                     # index dibangun dari gallery
327         distances, indices = nn.kneighbors(feat)         # jarak Euclidean ke k tetangga terdekat
329         dist_list = [float(d) for d in distances[0]]     # jarak → list float
330         neighbor_labels = [self.fitted_labels[idx] for idx in indices[0]]   # label tiap tetangga
334         predicted_label, _ = Counter(neighbor_labels).most_common(1)[0]     # voting mayoritas
336         min_distance = dist_list[0]                      # jarak tetangga terdekat
338         confidence = 1.0 / (1.0 + min_distance)          # jarak 0 → 1.0, makin jauh makin kecil
340         return {
341             "predicted_label": predicted_label,
342             "min_distance": min_distance,
343             "neighbor_labels": neighbor_labels,
344             "neighbor_distances": dist_list,
345             "confidence_score": float(confidence),
346         }
```
→ Catatan jujur: `confidence` hanya **heuristik monoton**, bukan probabilitas terkalibrasi. Jangan sebut "akurasi 95%" berdasarkan angka ini.

## L354-402 — `compute_distance_to_claimed_user()` (penentu lolos/tidak)
```
354     def compute_distance_to_claimed_user(
356         feature_vector: np.ndarray,
357         claimed_user_id: str,
358     ) -> Dict[str, Any]:
370         if not self.is_fitted():
371             return {"has_enrolled_samples": False,
373                     "min_distance": float("inf"), "mean_distance": float("inf")}
379         user_indices = [i for i, lbl in enumerate(self.fitted_labels) if lbl == claimed_user_id]
381         if not user_indices:                          # pemilik tiket tak punya sampel
382             return {"has_enrolled_samples": False,
384                     "min_distance": float("inf"), "mean_distance": float("inf")}
389         user_feats = self.fitted_features[user_indices]   # hanya baris milik pemilik tiket
391         feat = feature_vector.reshape(1, -1).astype(np.float32)
395         dists = np.sqrt(np.sum((user_feats - feat) ** 2, axis=1))   # Euclidean per sampel
397         return {
398             "has_enrolled_samples": True,
399             "min_distance": float(np.min(dists)),      # ← angka yang dibandingkan threshold
400             "mean_distance": float(np.mean(dists)),    # rata-rata, untuk analisis
401             "all_distances": [float(d) for d in dists],# semua jarak, untuk audit
402         }
```
→ Ini yang membuat sistem tahan tiket curian: walaupun KNN 1:N bilang "mirip orang lain", jarak ke gallery **pemilik tiket** tetap dihitung dan jadi penentu. Dua fungsi ini tidak boleh digabung — perannya beda.

## L406 — Singleton gallery
```
406 default_gallery = FeatureGallery()   # dipakai enrollment, check-in, PSO, CV Lab
```
→ Satu objek gallery untuk seluruh aplikasi; `save()` menulis file yang sama. Karena itu tidak ada dua sumber kebenaran.

---

# 6. `app/biometrics/s5_pso_calibration.py` — 462 baris

Peran: tiga kelas. `Particle` = satu tebakan. `ParticleSwarmOptimizer` = kawanan pencari (k, threshold). `ThresholdCalibrator` = hitung EER. `ModelArtifactManager` = simpan/baca setelan aktif.

## L28-63 — `class Particle`
```
28  class Particle:
38      def __init__(
40          bounds: List[Tuple[float, float]],     # [(1,9), (0.40,1.20)]
41          seed: Optional[int] = None,
42      ):
46          if seed is not None:
47              np.random.seed(seed)               # seed per partikel → hasil bisa diulang
49          self.bounds = bounds
50          self.dim = len(bounds)                 # 2 dimensi: k dan threshold
51          self.position = np.array(
52              [np.random.uniform(b[0], b[1]) for b in bounds], dtype=np.float32
53          )                                      # posisi awal acak di dalam rentang
54          self.velocity = np.array(
55              [
56                  np.random.uniform(-(b[1] - b[0]) * 0.1, (b[1] - b[0]) * 0.1)
57                  for b in bounds
58              ],
59              dtype=np.float32,
60          )                                      # kecepatan awal maks 10% rentang
61          self.pbest_position = np.copy(self.position)     # memori posisi terbaik sendiri
62          self.pbest_fitness = -float("inf")              # belum ada skor
63          self.current_fitness = -float("inf")
```
→ Satu partikel = satu pasangan calon `[k, threshold]`. Kawanan berisi 15 partikel = 15 calon diuji per iterasi.

## L70-105 — `class ParticleSwarmOptimizer.__init__`
```
70  class ParticleSwarmOptimizer:
80      def __init__(
82          num_particles: int = 15,        # jumlah partikel
83          max_iter: int = 20,             # jumlah iterasi
84          w: float = 0.7,                 # inertia: seberapa kuat mempertahankan arah lama
85          c1: float = 1.5,                # kognitif: tarikan ke memori sendiri
86          c2: float = 1.5,                # sosial: tarikan ke posisi terbaik kawanan
87          bounds: Optional[List[Tuple[float, float]]] = None,
88          random_state: int = 42,         # seed global → reproducible
89      ):
94          self.num_particles = num_particles
95          self.max_iter = max_iter
96          self.w = w
97          self.c1 = c1
98          self.c2 = c2
99          self.random_state = random_state
100         self.bounds = bounds or [(1.0, 9.0), (0.40, 1.20)]   # k ∈ [1,9], τ ∈ [0.40,1.20]
102         self.gbest_position = None          # posisi terbaik kawanan
103         self.gbest_fitness = -float("inf")
104         self.fitness_history: List[float] = []     # skor terbaik per iterasi (untuk grafik)
105         self.iteration_records: List[Dict[str, Any]] = []   # catatan rinci per iterasi
```
→ `w=0.7, c1=c2=1.5` adalah nilai literatur PSO klasik. Batas `k` 1–9 karena melebihi 9 tetangga tidak masuk akal untuk gallery kecil; batas `τ` 0,40–1,20 karena jarak vektor unit maksimum √2.

## L112-201 — `optimize()` bagian 1: persiapan + fungsi fitness
```
112     def optimize(
114         X_train: np.ndarray,     # vektor gallery untuk melatih KNN
115         y_train: List[str],
116         X_val: np.ndarray,       # vektor validasi (wajah asli)
117         y_val: List[str],
118         X_unknown: Optional[np.ndarray] = None,   # vektor orang asing (opsional)
119     ) -> Dict[str, Any]:
131         np.random.seed(self.random_state)         # kunci RNG numpy
132         random.seed(self.random_state)            # kunci RNG python
136         particles = [
137             Particle(self.bounds, seed=self.random_state + i)
138             for i in range(self.num_particles)
139         ]                                         # 15 partikel, seed berbeda per partikel
141         self.gbest_position = np.copy(particles[0].position)   # inisialisasi gbest
142         self.gbest_fitness = -float("inf")
143         self.fitness_history = []
144         self.iteration_records = []
153         def evaluate_fitness(k_val: int, thresh_val: float) -> Tuple[float, Dict[str, float]]:
156             k_val = max(1, min(int(round(k_val)), len(y_train)))   # k dibulatkan & dijepit
158             clf = KNeighborsClassifier(n_neighbors=k_val, metric="euclidean")
159             clf.fit(X_train, y_train)                             # latih KNN untuk calon ini
163             dists, _ = clf.kneighbors(X_val)                      # jarak ke k tetangga untuk data validasi
165             preds = clf.predict(X_val)                            # label prediksi
167             correct = 0
168             fr_count = 0                                          # jumlah genuine yang ditolak
170             for i in range(len(y_val)):
171                 min_d = dists[i][0]                               # jarak tetangga terdekat
172                 if min_d <= thresh_val and preds[i] == y_val[i]:
174                     correct += 1                                  # TP: benar label + di bawah ambang
176                 elif min_d > thresh_val:
177                     fr_count += 1                                 # FR: wajah asli ditolak
180             known_acc = correct / len(y_val) if len(y_val) > 0 else 0.0   # akurasi orang dikenal
183             unknown_rejected_rate = 1.0                           # default kalau tak ada data impostor
184             far = 0.0
186             if X_unknown is not None and len(X_unknown) > 0:
187                 unk_dists, _ = clf.kneighbors(X_unknown)          # jarak wajah asing ke gallery
189                 accepted_impostors = sum(1 for d in unk_dists if d[0] <= thresh_val)
190                 far = accepted_impostors / len(X_unknown)         # FAR = asing yang lolos
191                 unknown_rejected_rate = 1.0 - far                # TAR = asing yang ditolak
195             fitness = known_acc * 0.7 + unknown_rejected_rate * 0.3 - (1.5 * far)
196             return fitness, {
197                 "accuracy": known_acc,
198                 "unknown_rejection": unknown_rejected_rate,
199                 "far": far,
200                 "fr_count": fr_count,
201             }
```
→ Rumus fitness wajib bisa dijelaskan: `0,7·akurasi + 0,3·tolak-asing − 1,5·FAR`. Penalti FAR lebih besar dari total bobot positif, jadi solusi yang membiarkan orang asing masuk **selalu kalah skor**. Itu sebabnya hasil PSO cenderung ketat.

## L203-257 — `optimize()` bagian 2: loop iterasi
```
205         for it in range(self.max_iter):                       # 20 iterasi
207             for p in particles:                               # nilai tiap partikel
209                 fit, _ = evaluate_fitness(int(round(p.position[0])), float(p.position[1]))
210                 p.current_fitness = fit
213                 if fit > p.pbest_fitness:                     # rekor pribadi
214                     p.pbest_fitness = fit
215                     p.pbest_position = np.copy(p.position)
218                 if fit > self.gbest_fitness:                  # rekor kawanan
219                     self.gbest_fitness = fit
220                     self.gbest_position = np.copy(p.position)
222             self.fitness_history.append(float(self.gbest_fitness))   # simpan skor terbaik iterasi ini
225             for p in particles:                               # geser seluruh partikel
226                 r1 = np.random.uniform(0.0, 1.0, size=len(self.bounds))   # acak kognitif
227                 r2 = np.random.uniform(0.0, 1.0, size=len(self.bounds))   # acak sosial
229                 cognitive = self.c1 * r1 * (p.pbest_position - p.position)   # tarik ke memori sendiri
231                 social = self.c2 * r2 * (self.gbest_position - p.position)   # tarik ke terbaik kawanan
233                 p.velocity = (self.w * p.velocity) + cognitive + social      # persamaan kecepatan PSO
235                 p.position = p.position + p.velocity                         # posisi baru
238                 for dim_idx, (low, high) in enumerate(self.bounds):
240                     p.position[dim_idx] = np.clip(p.position[dim_idx], low, high)  # jaga di batas
242             self.iteration_records.append(
243                 {
244                     "iteration": it + 1,
245                     "best_fitness": float(self.gbest_fitness),
246                     "best_k": int(round(self.gbest_position[0])),
247                     "best_threshold": float(round(self.gbest_position[1], 4)),
248                 }
249             )
251         return {
252             "optimized_k": int(round(self.gbest_position[0])),        # k terbaik (integer)
253             "optimized_threshold": float(round(self.gbest_position[1], 4)),   # τ terbaik
254             "best_fitness": float(self.gbest_fitness),
255             "fitness_history": self.fitness_history,                  # untuk grafik konvergensi
256             "iterations": self.iteration_records,                     # untuk tabel lampiran
257         }
```
→ Tulis persamaan di slide: `v ← w·v + c1·r1·(pbest − x) + c2·r2·(gbest − x)`, lalu `x ← x + v`, lalu clip. `r1`,`r2` acak supaya kawanan tidak bergerak seragam.

## L264-286 — `class ThresholdCalibrator` + `evaluate_decision`
```
264 class ThresholdCalibrator:
274     def __init__(self, default_threshold: float = 0.65):
275         self.threshold = default_threshold          # ambang cadangan sebelum kalibrasi
281     def evaluate_decision(
282         self, min_distance: float, threshold: Optional[float] = None
283     ) -> bool:
285         thresh = threshold if threshold is not None else self.threshold
286         return min_distance <= thresh               # aturan tunggal: ≤ ambang = diterima
```
→ Satu aturan dipakai di semua tempat (PSO, test, scanner) supaya tidak ada dua definisi "cocok".

## L294-355 — `calibrate_from_distances()` (EER)
```
294     def calibrate_from_distances(
296         genuine_distances: List[float],      # jarak wajah asli ke gallery sendiri
297         impostor_distances: List[float],     # jarak wajah orang lain
298         target_metric: str = "equal_error_rate",
299     ) -> Dict[str, Any]:
307         if not genuine_distances or not impostor_distances:   # salah satu kosong
308             return {"optimal_threshold": self.threshold, "eer": None,
311                     "thresholds_evaluated": []}               # → pakai ambang cadangan
315         all_dists = sorted(list(genuine_distances) + list(impostor_distances))
316         candidate_thresholds = np.linspace(min(all_dists), max(all_dists), 100)   # 100 kandidat
318         best_thresh = self.threshold
319         min_diff = float("inf")
320         best_eer = 1.0
323         gen_arr = np.array(genuine_distances)
324         imp_arr = np.array(impostor_distances)
326         records = []
328         for t in candidate_thresholds:            # uji tiap kandidat
331             frr = float(np.mean(gen_arr > t))     # FRR: wajah asli yang jaraknya di atas t
333             far = float(np.mean(imp_arr <= t))    # FAR: wajah asing yang jaraknya ≤ t
334             records.append(
335                 {
336                     "threshold": float(t),
337                     "far": far,
338                     "frr": frr,
339                     "diff": abs(far - frr),
340                 }
341             )
345             if abs(far - frr) < min_diff:         # paling seimbang = titik EER
346                 min_diff = abs(far - frr)
347                 best_thresh = float(t)
348                 best_eer = float((far + frr) / 2.0)
350         self.threshold = best_thresh              # simpan ambang terpilih
351         return {"optimal_threshold": best_thresh, "eer": best_eer, "records": records}
```
→ Jelaskan trade-off: ambang naik → aman (FAR turun) tapi banyak ditolak (FRR naik). EER = titik keduanya bertemu, dipakai sebagai titik seimbang, bukan titik yang otomatis "terbaik" untuk acara.

## L362-457 — `class ModelArtifactManager`
```
362 class ModelArtifactManager:
372     def __init__(self, artifacts_dir: Optional[str] = None):
373         self.artifacts_dir = artifacts_dir or settings.model_artifacts_dir
374         self.active_config_path = os.path.join(self.artifacts_dir, "active_model.json")
375         self.evaluation_report_path = os.path.join(
376             self.artifacts_dir, "latest_evaluation.json"
377         )
383     def get_active_model_info(self) -> Dict[str, Any]:
389         if os.path.exists(self.active_config_path):
390             try:
391                 with open(self.active_config_path, "r", encoding="utf-8") as f:
392                     return json.load(f)               # setelan hasil PSO
393             except Exception:
394                 pass                                  # JSON rusak → jatuh ke default
397         return {
398             "version_id": "v1.0-pso-default",
399             "algorithm": "HOG-KNN-PSO",
400             "status": "ACTIVE",
401             "hog": {
402                 "orientations": settings.hog_orientations,
403                 "pixels_per_cell": [settings.hog_pixels_per_cell, settings.hog_pixels_per_cell],
404                 "cells_per_block": [settings.hog_cells_per_block, settings.hog_cells_per_block],
405                 "block_norm": settings.hog_block_norm,
406                 "feature_dimension": 8100,
407                 "target_face_size": [settings.target_face_size, settings.target_face_size],
408             },
409             "knn": {"k": settings.knn_default_k, "metric": "euclidean", "weights": "uniform"},
414             "pso": {
415                 "num_particles": settings.pso_num_particles,
416                 "max_iterations": settings.pso_max_iterations,
417                 "inertia_w": 0.7, "c1": 1.5, "c2": 1.5,
420             },
421             "threshold": settings.recognition_threshold,   # 0.68 default
422             "activated_at": datetime.utcnow().isoformat(),
423         }
429     def save_active_model_info(self, config: Dict[str, Any]) -> None:
431         os.makedirs(self.artifacts_dir, exist_ok=True)
432         with open(self.active_config_path, "w", encoding="utf-8") as f:
433             json.dump(config, f, indent=2)          # ← menulis = mengaktifkan
439     def save_evaluation_report(self, report: Dict[str, Any]) -> None:
441         os.makedirs(self.artifacts_dir, exist_ok=True)
442         with open(self.evaluation_report_path, "w", encoding="utf-8") as f:
443             json.dump(report, f, indent=2)
449     def get_latest_evaluation_report(self) -> Optional[Dict[str, Any]]:
451         if os.path.exists(self.evaluation_report_path):
452             try:
453                 with open(self.evaluation_report_path, "r", encoding="utf-8") as f:
454                     return json.load(f)
455             except Exception:
456                 pass
457         return None
```
→ L433 = mekanisme "promote": menulis `active_model.json` langsung mengubah perilaku gate, karena `pipeline.refresh_model()` membacanya di L57. Tidak perlu restart.

## L460-462 — Singleton
```
461 threshold_calibrator = ThresholdCalibrator(default_threshold=0.65)
462 model_manager = ModelArtifactManager()
```
→ Perhatikan bedanya: default kalibrator 0,65; default config 0,68. Yang dipakai gate adalah **config/active_model.json**, bukan objek kalibrator. Siap-siap ditanya soal ini.

---

# 7. Cheat sheet: dosen menunjuk baris → jawab apa

| Kalau ditanya | Buka | Inti jawaban |
|---|---|---|
| "Alurnya dari mana ke mana?" | `pipeline.py` L33-46, L146-268 | 5 tahap berurutan, satu jalur untuk enroll & verifikasi |
| "Kenapa 8100?" | `s3_hog_features.py` L53-59 | 15×15 blok × 4 cell × 9 arah |
| "Kenapa jarak Euclidean?" | `s4_knn_matching.py` L395 | vektor sudah unit length, jarak jadi ukuran kemiripan yang adil |
| "Threshold dari mana?" | `s5_pso_calibration.py` L195, L421; `pipeline.py` L59-61 | PSO memilih τ, disimpan di `active_model.json`, dibaca tiap verifikasi |
| "PSO mengoptimasi apa?" | `s5` L100, L209 | 2 dimensi: k dan threshold, 15 partikel × 20 iterasi |
| "Bagaimana orang asing ditolak?" | `s5` L186-191 | FAR diukur dari vektor impostor, dihukum 1,5× di fitness |
| "Tiket dipinjamkan orang lain?" | `pipeline.py` L198-231 | jarak dihitung hanya ke gallery pemilik tiket, plus wajib lolos voting KNN |
| "Kalau wajah blur / gelap?" | `s1_detection.py` L250-260, L267-278, L321-402 | gerbang kualitas menolak sebelum HOG, dengan pesan spesifik |
| "Datanya disimpan di mana?" | `s4_knn_matching.py` L107-119 | `gallery.npz` (X) + `gallery_meta.json` (y) |
| "Bisa hapus data biometrik?" | `s4_knn_matching.py` L158-173 | `remove_user()` menyaring baris lalu menyimpan ulang |
| "MediaPipe tidak terpasang?" | `s1_detection.py` L26-33, L204-212 | fallback Haar Cascade otomatis |

# 8. Batasan yang harus disebut lebih dulu (biar tidak ditembak)

1. `compute_gradients_manual()` tidak dipakai untuk fitur — hanya visualisasi.
2. `confidence = 1/(1+d)` adalah heuristik, bukan probabilitas terkalibrasi.
3. Belum ada anti-spoofing / liveness detection — foto orang lain masih bisa lolos.
4. Dataset uji nyata belum tersedia; angka evaluasi saat ini berasal dari vektor sintetis di `app/research/experiments/run_experiment.py`.
5. PSO dioptimasi dan dilaporkan pada set validasi yang sama — belum ada test split terpisah.
6. Gallery kecil (54 sampel / 5 orang) membuat jarak antar-identitas belum stabil; performa harus diukur ulang setelah data nyata bertambah.
