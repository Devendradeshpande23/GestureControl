# #!/usr/bin/env python3
# """
# MediGest - Gesture-Controlled Medical Imaging Viewer
# FIXED VERSION — Correct coordinate mapping, working gestures, Auto/Manual modes
# """
#
# import cv2
# import numpy as np
# import mediapipe as mp
#
# # ── Mediapipe compatibility: works on all versions ──
# try:
#     _mp_hands   = mp.solutions.hands
#     _mp_drawing = mp.solutions.drawing_utils
#     print(f"[INFO] mediapipe loaded via mp.solutions (version: {mp.__version__})")
# except AttributeError:
#     try:
#         from mediapipe.python.solutions import hands          as _mp_hands
#         from mediapipe.python.solutions import drawing_utils  as _mp_drawing
#         print("[INFO] mediapipe loaded via mediapipe.python.solutions")
#     except ImportError:
#         import importlib, sys
#         _mp_hands   = importlib.import_module("mediapipe.solutions.hands")
#         _mp_drawing = importlib.import_module("mediapipe.solutions.drawing_utils")
#         print("[INFO] mediapipe loaded via importlib fallback")
#
# import math
# import time
# import os
# import sys
# from collections import deque
# from dataclasses import dataclass, field
# from typing import Optional, List, Tuple
#
# # ─────────────────────────────────────────────
# #  CONFIGURATION
# # ─────────────────────────────────────────────
# WINDOW_W, WINDOW_H = 1400, 900
# PANEL_W   = 260
# TOPBAR_H  = 55
# BOTBAR_H  = 80
# THUMB_H   = 72
#
# # Viewport (where the image lives)
# VP_X = PANEL_W
# VP_Y = TOPBAR_H
# VP_W = WINDOW_W - PANEL_W
# VP_H = WINDOW_H - TOPBAR_H - BOTBAR_H
#
# SMOOTHING        = 0.35       # higher = faster pointer follow (was 0.18 – too slow)
# PINCH_DIST_OPEN  = 0.10      # pinch threshold (normalized 0-1)
# PINCH_DIST_CLOSE = 0.055
# SWIPE_VEL_THR    = 0.018     # normalized velocity for swipe
# GESTURE_COOLDOWN = 0.40      # seconds between discrete gesture triggers
# DRAW_COLOR_DEF   = (0, 255, 120)
#
# IMAGE_FOLDER = r"D:\Final_year_project\images"
# SUPPORTED_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".dcm"}
#
# # ─────────────────────────────────────────────
# #  IMAGE LOADING
# # ─────────────────────────────────────────────
# def load_images(folder: str) -> list:
#     """Returns list of (name, bgr_image)."""
#     imgs = []
#     if not os.path.isdir(folder):
#         print(f"[WARN] Folder not found: {folder}")
#         return [("[placeholder]", _placeholder(f"Folder not found:\n{folder}"))]
#     files = sorted(f for f in os.listdir(folder)
#                    if os.path.splitext(f)[1].lower() in SUPPORTED_EXT)
#     if not files:
#         return [("[no images]", _placeholder("No images found in folder.\nAdd .jpg/.png files."))]
#     print(f"[INFO] Loading {len(files)} images from {folder}")
#     for fname in files:
#         path = os.path.join(folder, fname)
#         ext  = os.path.splitext(fname)[1].lower()
#         name = os.path.splitext(fname)[0]
#         try:
#             img = _load_dicom(path) if ext == ".dcm" else cv2.imread(path, cv2.IMREAD_COLOR)
#             if img is None:
#                 continue
#             if len(img.shape) == 2:
#                 img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
#             elif img.shape[2] == 4:
#                 img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
#             imgs.append((name, img))
#             print(f"  [OK] {fname}")
#         except Exception as e:
#             print(f"  [ERR] {fname}: {e}")
#     return imgs or [("[load fail]", _placeholder("All images failed to load."))]
#
# def _load_dicom(path):
#     try:
#         import pydicom
#         ds  = pydicom.dcmread(path)
#         arr = ds.pixel_array.astype(np.float32)
#         arr = (arr - arr.min()) / (arr.max() - arr.min() + 1e-9) * 255
#         arr = arr.astype(np.uint8)
#         return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR) if arr.ndim == 2 else arr
#     except Exception as e:
#         print(f"  [DICOM ERR] {e}")
#         return None
#
# def _placeholder(msg):
#     img = np.full((512, 512, 3), (15, 22, 35), dtype=np.uint8)
#     y0  = 200
#     for line in msg.split("\n"):
#         cv2.putText(img, line.strip(), (60, y0),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 180, 140), 1, cv2.LINE_AA)
#         y0 += 30
#     return img
#
# # ─────────────────────────────────────────────
# #  GESTURE ENGINE  (fixed coordinate mapping)
# # ─────────────────────────────────────────────
# class GestureEngine:
#     """
#     All positions returned are in DISPLAY PIXEL SPACE (viewport-relative).
#     The camera is mirrored so left/right are natural.
#     """
#     PINCH_CLOSE = PINCH_DIST_CLOSE
#     PINCH_OPEN  = PINCH_DIST_OPEN
#
#     def __init__(self):
#         self.hands = _mp_hands.Hands(
#             static_image_mode=False,
#             max_num_hands=2,
#             min_detection_confidence=0.75,
#             min_tracking_confidence=0.70,
#         )
#         self.mp_draw  = _mp_drawing
#         self.mp_hands = _mp_hands
#
#     def process(self, frame_bgr):
#         """Returns MediaPipe results on a flipped (mirrored) frame."""
#         flipped = cv2.flip(frame_bgr, 1)
#         rgb     = cv2.cvtColor(flipped, cv2.COLOR_BGR2RGB)
#         return self.hands.process(rgb), flipped
#
#     @staticmethod
#     def lm_to_px(lm, frame_w, frame_h):
#         """Convert landmark list to pixel coords on the CAMERA frame."""
#         return [(lm[i].x * frame_w, lm[i].y * frame_h) for i in range(21)]
#
#     @staticmethod
#     def finger_up(lm):
#         """[thumb, index, middle, ring, pinky] — 1=up, 0=down."""
#         # thumb: compare tip x with ip x (already mirrored)
#         t  = 1 if lm[4].x < lm[3].x else 0
#         fi = [t]
#         for tip, pip in [(8,6),(12,10),(16,14),(20,18)]:
#             fi.append(1 if lm[tip].y < lm[pip].y else 0)
#         return fi
#
#     @staticmethod
#     def pinch_dist(lm):
#         """Normalized distance between thumb tip and index tip."""
#         return math.hypot(lm[4].x - lm[8].x, lm[4].y - lm[8].y)
#
#     @staticmethod
#     def hand_center_norm(lm):
#         """Normalized center of palm (wrist + middle MCP average)."""
#         return ((lm[0].x + lm[9].x) / 2, (lm[0].y + lm[9].y) / 2)
#
#     def classify(self, lm):
#         """
#         Returns (gesture_name, confidence).
#         Strict, non-overlapping rules ordered by specificity.
#         """
#         f   = self.finger_up(lm)
#         pd  = self.pinch_dist(lm)
#         tot = sum(f)
#
#         # --- Pinch (thumb+index close, regardless of other fingers) ---
#         if pd < self.PINCH_CLOSE:
#             return "pinch", 0.96
#
#         # --- All fingers up ---
#         if f == [1,1,1,1,1]:
#             return "open_hand", 0.94
#
#         # --- Fist (all down) ---
#         if f == [0,0,0,0,0]:
#             return "fist", 0.93
#
#         # --- Point (only index up) ---
#         if f == [0,1,0,0,0]:
#             return "point", 0.95
#
#         # --- V sign (index + middle up) ---
#         if f == [0,1,1,0,0]:
#             return "v_sign", 0.91
#
#         # --- Thumbs up ---
#         if f == [1,0,0,0,0]:
#             return "thumb_up", 0.90
#
#         # --- L shape (thumb + index) ---
#         if f == [1,1,0,0,0]:
#             return "l_shape", 0.87
#
#         # --- Four fingers (index-pinky, no thumb) ---
#         if f == [0,1,1,1,1]:
#             return "four_fingers", 0.88
#
#         # --- Rock (index + pinky) ---
#         if f == [0,1,0,0,1]:
#             return "rock", 0.85
#
#         return "unknown", 0.0
#
# # ─────────────────────────────────────────────
# #  APPLICATION STATE
# # ─────────────────────────────────────────────
# @dataclass
# class State:
#     # Mode system
#     control_mode: str = "manual"      # "manual" | "auto"
#     mode: str = "pointer"             # current tool mode
#
#     # Image
#     img_idx: int   = 0
#     zoom: float    = 1.0
#     pan_x: float   = 0.0
#     pan_y: float   = 0.0
#     brightness: float = 1.0
#     contrast: float   = 1.0
#
#     # Drawing
#     draw_color: Tuple[int,int,int] = (0, 255, 120)
#     draw_thick: int = 3
#     eraser_sz:  int = 35
#     is_drawing: bool = False
#
#     # Measure
#     measure_pts: list = field(default_factory=list)
#
#     # Pointer (display pixels)
#     smooth_px: float = 0.0
#     smooth_py: float = 0.0
#
#     # Gesture state
#     gesture: str    = ""
#     confidence: float = 0.0
#     pinch_ref_dist: Optional[float] = None
#     pinch_ref_zoom: float = 1.0
#     pan_ref: Optional[Tuple[float,float]] = None
#     swipe_ref_x: Optional[float] = None
#     prev_cx: float = 0.0    # for velocity-based swipe
#     last_trigger: float = 0.0  # cooldown timer
#
#     # UI
#     notification: str = ""
#     notif_expire: float = 0.0
#     fps: float = 0.0
#
# # ─────────────────────────────────────────────
# #  VIEWER
# # ─────────────────────────────────────────────
# class MediGest:
#     # ── Theme ─────────────────────────────────
#     BG       = (10, 14, 22)
#     PNL      = (14, 20, 32)
#     ACCENT   = (0, 220, 160)
#     BLUE     = (0, 160, 255)
#     TEXT     = (215, 230, 255)
#     MUTED    = (90, 115, 145)
#     BTN      = (22, 34, 52)
#     BTN_ON   = (0, 90, 72)
#     GRID     = (18, 26, 40)
#     WARN     = (0, 80, 220)
#
#     DRAW_COLORS = [
#         (0, 255, 120),   # teal
#         (0, 200, 255),   # cyan
#         (80,  80, 255),  # blue
#         (255, 80,  80),  # red
#         (255, 220,  0),  # yellow
#         (255, 255, 255), # white
#     ]
#
#     MODES = [
#         ("pointer",  "☝  POINTER"),
#         ("draw",     "✏  DRAW"),
#         ("erase",    "⌫  ERASE"),
#         ("pan",      "✋  PAN"),
#         ("zoom",     "🔍  ZOOM"),
#         ("measure",  "📏  MEASURE"),
#         ("window",   "☀  WINDOW"),
#     ]
#
#     # Gesture → mode mapping (for AUTO mode)
#     # Only gestures that are unambiguous and held
#     GESTURE_MODE_MAP = {
#         "point":       "draw",
#         "open_hand":   "pan",
#         "v_sign":      "pointer",
#         "fist":        "pointer",   # fist held = pointer (swipe handled separately)
#         "l_shape":     "zoom",
#         "four_fingers":"erase",
#         "thumb_up":    "window",
#     }
#
#     def __init__(self, images):
#         self.images = images
#         self.state  = State()
#         # Per-image annotation overlays
#         self.overlays = {
#             i: np.zeros((*img.shape[:2], 4), dtype=np.uint8)
#             for i, (_, img) in enumerate(images)
#         }
#         self.engine  = GestureEngine()
#         self.cap     = cv2.VideoCapture(0)
#         self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
#         self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
#         self._fps_buf  = deque(maxlen=30)
#         self._last_t   = time.time()
#         self._btn_rects = {}   # key → (x,y,w,h)
#         self._col_rects = []   # [(x,y,w,h), ...]
#
#         # Swipe velocity tracker
#         self._cx_history = deque(maxlen=8)
#
#     # ── Helpers ───────────────────────────────
#     def _img(self):
#         return self.images[self.state.img_idx][1].copy()
#
#     def _name(self):
#         return self.images[self.state.img_idx][0]
#
#     def notify(self, msg, dur=2.0):
#         self.state.notification = msg
#         self.state.notif_expire = time.time() + dur
#
#     def _cooldown_ok(self):
#         if time.time() - self.state.last_trigger > GESTURE_COOLDOWN:
#             self.state.last_trigger = time.time()
#             return True
#         return False
#
#     # ── Image view transform ──────────────────
#     def _view(self, img, w, h):
#         s  = self.state
#         nw = int(img.shape[1] * s.zoom)
#         nh = int(img.shape[0] * s.zoom)
#         zoomed = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
#         px = int(max(0, min(s.pan_x, max(0, nw - w))))
#         py = int(max(0, min(s.pan_y, max(0, nh - h))))
#         s.pan_x, s.pan_y = float(px), float(py)
#         crop = zoomed[py:py+h, px:px+w]
#         if crop.shape[0] < h or crop.shape[1] < w:
#             pad = np.zeros((h, w, 3), dtype=np.uint8)
#             pad[:crop.shape[0], :crop.shape[1]] = crop
#             return pad
#         return crop
#
#     # ── Pointer → image space ─────────────────
#     def _px_to_img(self, px, py):
#         """Convert display pixel (viewport-relative) to image pixel."""
#         s  = self.state
#         ix = int((px / VP_W) * VP_W / s.zoom + s.pan_x / s.zoom)
#         iy = int((py / VP_H) * VP_H / s.zoom + s.pan_y / s.zoom)
#         return ix, iy
#
#     # ─────────────────────────────────────────
#     #  GESTURE UPDATE  (the main fixed logic)
#     # ─────────────────────────────────────────
#     def update(self, results, cam_w, cam_h):
#         s = self.state
#
#         if not results or not results.multi_hand_landmarks:
#             # Reset transient state when hand leaves
#             s.gesture      = ""
#             s.is_drawing   = False
#             s.pinch_ref_dist = None
#             s.pan_ref      = None
#             s.swipe_ref_x  = None
#             self._cx_history.clear()
#             return
#
#         lm         = results.multi_hand_landmarks[0].landmark
#         gesture, conf = self.engine.classify(lm)
#         s.gesture  = gesture
#         s.confidence = conf
#
#         # ── Smooth pointer  ────────────────────
#         # Map landmark[8] (index tip) from normalized cam → display viewport
#         # Camera is already flipped, so x=0 is left of display
#         raw_px = lm[8].x * VP_W + VP_X
#         raw_py = lm[8].y * VP_H + VP_Y
#         s.smooth_px += (raw_px - s.smooth_px) * SMOOTHING
#         s.smooth_py += (raw_py - s.smooth_py) * SMOOTHING
#         px = int(s.smooth_px)
#         py = int(s.smooth_py)
#
#         # Viewport-relative pointer
#         vrel_x = px - VP_X
#         vrel_y = py - VP_Y
#         in_vp  = (0 <= vrel_x < VP_W and 0 <= vrel_y < VP_H)
#
#         # Palm center (normalized) for pan/swipe
#         cx_norm, cy_norm = self.engine.hand_center_norm(lm)
#         self._cx_history.append(cx_norm)
#
#         # ── AUTO mode: map gesture → tool mode ─
#         if s.control_mode == "auto":
#             mapped = self.GESTURE_MODE_MAP.get(gesture)
#             if mapped and mapped != s.mode:
#                 # Don't override pinch (used for zoom/click) or unknown
#                 if gesture not in ("pinch", "unknown"):
#                     s.mode = mapped
#
#         # ─────────────────────────────────────
#         #  TOOL BEHAVIOURS
#         # ─────────────────────────────────────
#
#         # ── 1. POINTER / button click via pinch ──
#         if gesture == "pinch" and s.mode == "pointer":
#             if in_vp or px < VP_X:   # also allow sidebar clicks
#                 hit = self._hit_btn(px, py)
#                 if hit and self._cooldown_ok():
#                     self._handle_btn(hit)
#             s.is_drawing = False
#             return
#
#         # ── 2. DRAW / ANNOTATE ───────────────
#         if s.mode in ("draw",):
#             if gesture in ("point", "pinch") and in_vp:
#                 ov  = self.overlays[s.img_idx]
#                 ix, iy = vrel_x, vrel_y
#                 if s.is_drawing and hasattr(self, "_last_draw"):
#                     cv2.line(ov[:,:,:3],
#                              self._last_draw, (ix, iy),
#                              s.draw_color, s.draw_thick)
#                     # Set alpha where we drew
#                     mask = np.any(ov[:,:,:3] > 0, axis=2)
#                     ov[:,:,3] = np.where(mask, 210, ov[:,:,3])
#                 s.is_drawing  = True
#                 self._last_draw = (ix, iy)
#             else:
#                 s.is_drawing  = False
#                 self._last_draw = None
#             return
#
#         # ── 3. ERASE ─────────────────────────
#         if s.mode == "erase":
#             if gesture in ("fist", "point", "four_fingers") and in_vp:
#                 ov = self.overlays[s.img_idx]
#                 ix, iy = vrel_x, vrel_y
#                 er = s.eraser_sz
#                 cv2.circle(ov[:,:,:3], (ix, iy), er, (0,0,0), -1)
#                 cv2.circle(ov[:,:,3],  (ix, iy), er, 0, -1)
#             return
#
#         # ── 4. PAN ────────────────────────────
#         if s.mode == "pan":
#             if gesture == "open_hand":
#                 if s.pan_ref is None:
#                     s.pan_ref = (cx_norm, cy_norm)
#                 else:
#                     dx = (cx_norm - s.pan_ref[0]) * VP_W * s.zoom
#                     dy = (cy_norm - s.pan_ref[1]) * VP_H * s.zoom
#                     s.pan_x -= dx
#                     s.pan_y -= dy
#                     s.pan_ref = (cx_norm, cy_norm)
#             else:
#                 s.pan_ref = None
#             return
#
#         # ── 5. ZOOM ───────────────────────────
#         if s.mode == "zoom":
#             pd = self.engine.pinch_dist(lm)
#             if gesture in ("pinch", "l_shape"):
#                 if s.pinch_ref_dist is None:
#                     s.pinch_ref_dist = pd
#                     s.pinch_ref_zoom = s.zoom
#                 else:
#                     # Use raw pinch distance delta
#                     delta = (pd - s.pinch_ref_dist) * 10.0
#                     s.zoom = max(0.3, min(10.0, s.pinch_ref_zoom + delta))
#             else:
#                 s.pinch_ref_dist = None
#             return
#
#         # ── 6. WINDOW (brightness via palm height) ──
#         if s.mode == "window":
#             # Palm y position controls brightness: top=bright, bottom=dim
#             s.brightness = max(0.3, min(2.5, 2.5 - cy_norm * 2.2))
#             return
#
#         # ── 7. MEASURE ───────────────────────
#         if s.mode == "measure":
#             if gesture == "pinch" and in_vp and self._cooldown_ok():
#                 s.measure_pts.append((vrel_x, vrel_y))
#                 if len(s.measure_pts) > 2:
#                     s.measure_pts = s.measure_pts[-2:]
#                 self.notify(f"Point {len(s.measure_pts)} set")
#             return
#
#         # ─────────────────────────────────────
#         #  GLOBAL: Image swipe (fist + horizontal sweep)
#         #  Works in ANY mode
#         # ─────────────────────────────────────
#         if gesture == "fist" and len(self._cx_history) >= 4:
#             vel = self._cx_history[-1] - self._cx_history[-4]
#             if abs(vel) > SWIPE_VEL_THR and self._cooldown_ok():
#                 if vel > 0:
#                     self.state.img_idx = (self.state.img_idx + 1) % len(self.images)
#                 else:
#                     self.state.img_idx = (self.state.img_idx - 1) % len(self.images)
#                 s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
#                 self.notify(f"Image: {self._name()}")
#
#         # ── Two-hand pinch zoom (global) ─────
#         if results.multi_hand_landmarks and len(results.multi_hand_landmarks) >= 2:
#             lm2  = results.multi_hand_landmarks[1].landmark
#             cx1  = (lm[4].x + lm[8].x) / 2
#             cy1  = (lm[4].y + lm[8].y) / 2
#             cx2  = (lm2[4].x + lm2[8].x) / 2
#             cy2  = (lm2[4].y + lm2[8].y) / 2
#             dist = math.hypot(cx1-cx2, cy1-cy2)
#             if s.pinch_ref_dist is None:
#                 s.pinch_ref_dist = dist
#                 s.pinch_ref_zoom = s.zoom
#             else:
#                 ratio  = dist / (s.pinch_ref_dist + 1e-6)
#                 s.zoom = max(0.3, min(10.0, s.pinch_ref_zoom * ratio))
#         else:
#             if s.mode != "zoom":    # don't reset zoom mode's ref
#                 s.pinch_ref_dist = None
#
#     # ── Button hit test ───────────────────────
#     def _hit_btn(self, px, py):
#         for key, (bx, by, bw, bh) in self._btn_rects.items():
#             if bx <= px <= bx+bw and by <= py <= by+bh:
#                 return key
#         for ci, (cx, cy, cw, ch) in enumerate(self._col_rects):
#             if cx <= px <= cx+cw and cy <= py <= cy+ch:
#                 return f"col_{ci}"
#         return None
#
#     def _handle_btn(self, key):
#         s = self.state
#         if key in [m[0] for m in self.MODES]:
#             s.mode = key
#             self.notify(f"Mode → {key.upper()}")
#         elif key == "manual":
#             s.control_mode = "manual"
#             self.notify("Control: MANUAL")
#         elif key == "auto":
#             s.control_mode = "auto"
#             self.notify("Control: AUTO (gesture-driven)")
#         elif key == "clr":
#             self.overlays[s.img_idx] = np.zeros_like(self.overlays[s.img_idx])
#             s.measure_pts = []
#             self.notify("Canvas cleared")
#         elif key == "undo":
#             self.notify("Undo (stroke tracking coming)")
#         elif key == "rst":
#             s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
#             s.brightness, s.contrast = 1.0, 1.0
#             self.notify("View reset")
#         elif key == "inv":
#             n, img = self.images[s.img_idx]
#             self.images[s.img_idx] = (n, cv2.bitwise_not(img))
#             self.notify("Inverted")
#         elif key == "rot":
#             n, img = self.images[s.img_idx]
#             rotated = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
#             self.images[s.img_idx] = (n, rotated)
#             self.overlays[s.img_idx] = np.zeros((*rotated.shape[:2], 4), dtype=np.uint8)
#             self.notify("Rotated 90°")
#         elif key == "flp":
#             n, img = self.images[s.img_idx]
#             self.images[s.img_idx] = (n, cv2.flip(img, 1))
#             self.notify("Flipped")
#         elif key.startswith("col_"):
#             ci = int(key.split("_")[1])
#             s.draw_color = self.DRAW_COLORS[ci]
#             self.notify("Color changed")
#
#     # ─────────────────────────────────────────
#     #  RENDERING
#     # ─────────────────────────────────────────
#     @staticmethod
#     def _rr(img, x, y, w, h, r, col, t=-1):
#         """Rounded rectangle."""
#         cv2.rectangle(img, (x+r, y), (x+w-r, y+h), col, t)
#         cv2.rectangle(img, (x, y+r), (x+w, y+h-r), col, t)
#         for cx, cy in [(x+r,y+r),(x+w-r,y+r),(x+r,y+h-r),(x+w-r,y+h-r)]:
#             cv2.circle(img, (cx, cy), r, col, t)
#
#     def _txt(self, img, s, x, y, sc=0.52, col=None, th=1):
#         cv2.putText(img, s, (x, y), cv2.FONT_HERSHEY_DUPLEX,
#                     sc, col or self.TEXT, th, cv2.LINE_AA)
#
#     # ── Sidebar ───────────────────────────────
#     def _sidebar(self, cv):
#         s = self.state
#         cv2.rectangle(cv, (0,0), (PANEL_W, WINDOW_H), self.PNL, -1)
#         cv2.line(cv, (PANEL_W,0), (PANEL_W,WINDOW_H), (28,42,65), 1)
#
#         # Logo
#         cv2.rectangle(cv, (0,0), (PANEL_W,58), (10,15,25), -1)
#         self._txt(cv, "MEDIGEST", 14, 30, 0.80, self.ACCENT, 2)
#         self._txt(cv, "Gesture Medical Viewer", 10, 48, 0.36, self.MUTED)
#         cv2.line(cv, (8,56), (PANEL_W-8,56), (28,42,65), 1)
#
#         y = 68
#         # ── Control mode toggle ───────────────
#         self._txt(cv, "CONTROL MODE", 12, y+12, 0.38, self.MUTED)
#         y += 20
#         for label, key in [("MANUAL","manual"),("AUTO","auto")]:
#             bx, by, bw, bh = 10, y, (PANEL_W-24)//2 - 2, 32
#             if key == "auto":
#                 bx = PANEL_W//2 + 2
#             active = (s.control_mode == key)
#             bg = self.BTN_ON if active else self.BTN
#             self._rr(cv, bx, by, bw, bh, 5, bg, -1)
#             col = self.ACCENT if active else self.TEXT
#             self._txt(cv, label, bx + bw//2 - len(label)*4, by+22, 0.48, col)
#             self._btn_rects[key] = (bx, by, bw, bh)
#         y += 40
#         cv2.line(cv, (8,y), (PANEL_W-8,y), (28,42,65), 1)
#         y += 8
#
#         # ── Mode buttons ─────────────────────
#         self._txt(cv, "TOOL MODE", 12, y+12, 0.38, self.MUTED)
#         y += 18
#         for mode_id, label in self.MODES:
#             bx, by, bw, bh = 8, y, PANEL_W-16, 34
#             active = (s.mode == mode_id)
#             bg = self.BTN_ON if active else self.BTN
#             self._rr(cv, bx, by, bw, bh, 5, bg, -1)
#             if active:
#                 cv2.rectangle(cv, (bx,by), (bx+3,by+bh), self.ACCENT, -1)
#             col = self.ACCENT if active else self.TEXT
#             self._txt(cv, label, bx+14, by+23, 0.48, col)
#             self._btn_rects[mode_id] = (bx, by, bw, bh)
#             y += 38
#
#         cv2.line(cv, (8,y), (PANEL_W-8,y), (28,42,65), 1)
#         y += 8
#
#         # ── Draw colors ───────────────────────
#         if s.mode in ("draw",):
#             self._txt(cv, "COLOR", 12, y+12, 0.38, self.MUTED)
#             y += 20
#             self._col_rects = []
#             for ci, col in enumerate(self.DRAW_COLORS):
#                 cx_ = 14 + ci*38
#                 cy_ = y
#                 cv2.circle(cv, (cx_+14, cy_+14), 13, col, -1)
#                 if s.draw_color == col:
#                     cv2.circle(cv, (cx_+14, cy_+14), 16, (255,255,255), 2)
#                 self._col_rects.append((cx_, cy_, 28, 28))
#             y += 36
#         else:
#             self._col_rects = []
#
#         # ── B/C sliders ───────────────────────
#         self._txt(cv, "BRIGHTNESS", 12, y+12, 0.38, self.MUTED)
#         y += 18
#         self._slider(cv, 12, y, PANEL_W-24, (s.brightness-0.3)/2.2, self.BLUE)
#         y += 20
#         self._txt(cv, "CONTRAST", 12, y+8, 0.38, self.MUTED)
#         y += 16
#         self._slider(cv, 12, y, PANEL_W-24, (s.contrast-0.3)/1.7, (190,110,255))
#         y += 24
#
#         cv2.line(cv, (8,y), (PANEL_W-8,y), (28,42,65), 1)
#         y += 8
#
#         # ── Image thumbnails ──────────────────
#         self._txt(cv, "IMAGES", 12, y+12, 0.38, self.MUTED)
#         y += 18
#         for ii, (name, img) in enumerate(self.images):
#             if y + THUMB_H > WINDOW_H - 10:
#                 break
#             active = (ii == s.img_idx)
#             bg = self.BTN_ON if active else self.BTN
#             self._rr(cv, 8, y, PANEL_W-16, THUMB_H, 4, bg, -1)
#             if active:
#                 cv2.rectangle(cv, (8,y), (11,y+THUMB_H), self.ACCENT, -1)
#             thumb = cv2.resize(img, (THUMB_H-4, THUMB_H-16))
#             try:
#                 cv[y+2:y+2+thumb.shape[0], 14:14+thumb.shape[1]] = thumb
#             except Exception:
#                 pass
#             self._txt(cv, name[:18], 14+THUMB_H-4+4, y+24, 0.38, self.ACCENT if active else self.TEXT)
#             y += THUMB_H + 4
#
#     def _slider(self, cv, x, y, w, val, col):
#         h = 10
#         cv2.rectangle(cv, (x, y+h//2-2), (x+w, y+h//2+2), (28,42,65), -1)
#         fw = int(w * max(0, min(1, val)))
#         cv2.rectangle(cv, (x, y+h//2-2), (x+fw, y+h//2+2), col, -1)
#         cv2.circle(cv, (x+fw, y+h//2), 6, col, -1)
#
#     # ── Top bar ───────────────────────────────
#     def _topbar(self, cv):
#         s = self.state
#         cv2.rectangle(cv, (PANEL_W,0), (WINDOW_W,TOPBAR_H), (10,15,25), -1)
#         cv2.line(cv, (PANEL_W,TOPBAR_H), (WINDOW_W,TOPBAR_H), (28,42,65), 1)
#         self._txt(cv, self._name().upper(), PANEL_W+18, 34, 0.70, self.TEXT, 1)
#
#         # Zoom
#         self._txt(cv, f"ZOOM {s.zoom:.1f}×", WINDOW_W-410, 34, 0.52, self.ACCENT)
#         # FPS
#         self._txt(cv, f"FPS {s.fps:.0f}", WINDOW_W-300, 34, 0.48, self.MUTED)
#         # Mode badge
#         self._rr(cv, WINDOW_W-220, 12, 100, 30, 4, self.BTN_ON, -1)
#         self._txt(cv, s.mode.upper(), WINDOW_W-210, 32, 0.50, self.ACCENT)
#         # Control mode badge
#         ctrl_col = (0,200,255) if s.control_mode == "auto" else self.MUTED
#         self._txt(cv, f"[{s.control_mode.upper()}]", WINDOW_W-108, 32, 0.46, ctrl_col)
#         # Gesture label
#         if s.gesture and s.gesture != "unknown":
#             g_col = (180,255,200) if s.confidence > 0.88 else (180,180,180)
#             self._txt(cv, f"✋ {s.gesture}  {int(s.confidence*100)}%",
#                       PANEL_W+350, 34, 0.48, g_col)
#
#     # ── Viewport ──────────────────────────────
#     def _viewport(self, cv):
#         s   = self.state
#         img = self._img()
#
#         # Brightness / contrast
#         img = cv2.convertScaleAbs(img, alpha=s.contrast, beta=(s.brightness-1.0)*100)
#
#         # Composite annotation
#         ov     = self.overlays[s.img_idx]
#         ov_bgr = ov[:,:,:3].astype(np.float32)
#         ov_a   = ov[:,:,3:4].astype(np.float32) / 255.0
#         img    = (img.astype(np.float32) * (1-ov_a) + ov_bgr * ov_a).astype(np.uint8)
#
#         view   = self._view(img, VP_W, VP_H)
#
#         # Subtle scanlines
#         scan = np.zeros_like(view)
#         scan[::5,:] = 6
#         view = cv2.add(view, scan)
#
#         cv2.rectangle(view, (0,0), (VP_W-1,VP_H-1), (25,55,45), 2)
#         cv[VP_Y:VP_Y+VP_H, VP_X:VP_X+VP_W] = view
#
#         # Measure line
#         if s.mode == "measure" and len(s.measure_pts) == 2:
#             p1 = (s.measure_pts[0][0]+VP_X, s.measure_pts[0][1]+VP_Y)
#             p2 = (s.measure_pts[1][0]+VP_X, s.measure_pts[1][1]+VP_Y)
#             cv2.line(cv, p1, p2, self.ACCENT, 2)
#             dist_px = math.hypot(p2[0]-p1[0], p2[1]-p1[1])
#             mid = ((p1[0]+p2[0])//2, (p1[1]+p2[1])//2)
#             self._txt(cv, f"{dist_px*0.26:.1f} mm", mid[0]+6, mid[1]-6, 0.55, (255,220,0))
#             cv2.circle(cv, p1, 5, self.ACCENT, -1)
#             cv2.circle(cv, p2, 5, self.ACCENT, -1)
#
#         # Draw/Erase cursor ring
#         px, py = int(s.smooth_px), int(s.smooth_py)
#         if s.mode == "draw" and 0 <= px < WINDOW_W and 0 <= py < WINDOW_H:
#             cv2.circle(cv, (px,py), s.draw_thick+3, s.draw_color, 2)
#         elif s.mode == "erase" and 0 <= px < WINDOW_W and 0 <= py < WINDOW_H:
#             cv2.circle(cv, (px,py), s.eraser_sz, (200,100,50), 2)
#             cv2.line(cv, (px-7,py),(px+7,py),(200,100,50),1)
#             cv2.line(cv, (px,py-7),(px,py+7),(200,100,50),1)
#
#     # ── Bottom bar ────────────────────────────
#     def _botbar(self, cv):
#         by = WINDOW_H - BOTBAR_H
#         cv2.rectangle(cv, (PANEL_W,by), (WINDOW_W,WINDOW_H), (10,15,25), -1)
#         cv2.line(cv, (PANEL_W,by), (WINDOW_W,by), (28,42,65), 1)
#
#         btns = [("CLEAR","clr",(0,55,90)),("UNDO","undo",(0,50,70)),
#                 ("RESET","rst",(70,28,0)),("INVERT","inv",(0,40,80)),
#                 ("ROTATE","rot",(38,18,75)),("FLIP","flp",(28,56,38))]
#         bx = PANEL_W + 18
#         for lbl, key, col in btns:
#             rx,ry,rw,rh = bx, by+14, 88, 50
#             self._rr(cv, rx,ry,rw,rh, 6, self.BTN, -1)
#             self._rr(cv, rx,ry,rw,rh, 6, col, 1)
#             self._txt(cv, lbl, rx+6, ry+32, 0.50, self.TEXT)
#             self._btn_rects[key] = (rx,ry,rw,rh)
#             bx += 100
#
#         # Notification
#         s = self.state
#         if s.notification and time.time() < s.notif_expire:
#             nw = len(s.notification)*10+24
#             self._rr(cv, PANEL_W+18, by+68, nw, 24, 4, self.BTN_ON, -1)
#             self._txt(cv, s.notification, PANEL_W+28, by+83, 0.48, self.ACCENT)
#
#         self._txt(cv, f"Pan({s.pan_x:.0f},{s.pan_y:.0f})  B:{s.brightness:.1f}  C:{s.contrast:.1f}",
#                   WINDOW_W-360, by+30, 0.40, self.MUTED)
#         self._txt(cv, "PT: DEMO-2024-001  |  MRI 1.5T  |  Routine",
#                   WINDOW_W-360, by+52, 0.38, self.MUTED)
#
#     # ── Camera feed ───────────────────────────
#     def _camera(self, cv, frame, results):
#         th, tw = 130, 175
#         tx, ty = WINDOW_W-tw-8, 62
#         if frame is None:
#             return
#         small = cv2.resize(frame, (tw, th))
#         if results and results.multi_hand_landmarks:
#             _mp_drawing.draw_landmarks(
#                 small,
#                 results.multi_hand_landmarks[0],
#                 _mp_hands.HAND_CONNECTIONS,
#                 _mp_drawing.DrawingSpec((0,220,160),1,2),
#                 _mp_drawing.DrawingSpec((0,140,255),1,1),
#             )
#         cv[ty:ty+th, tx:tx+tw] = small
#         cv2.rectangle(cv, (tx-2,ty-2),(tx+tw+2,ty+th+2), self.ACCENT, 1)
#         self._txt(cv, "CAMERA", tx+4, ty+th+14, 0.36, self.MUTED)
#
#     # ── Cursor ────────────────────────────────
#     def _cursor(self, cv):
#         s  = self.state
#         px = int(s.smooth_px)
#         py = int(s.smooth_py)
#         if px == 0 and py == 0:
#             return
#         col = {
#             "pointer": self.ACCENT, "draw": s.draw_color,
#             "erase":   (200,100,50), "zoom": self.BLUE,
#             "pan":     (220,180,80), "measure":(255,220,0),
#             "window":  (200,200,100),
#         }.get(s.mode, self.ACCENT)
#         # Glow
#         ov = cv.copy()
#         cv2.circle(ov, (px,py), 16, col, -1)
#         cv2.addWeighted(ov, 0.18, cv, 0.82, 0, cv)
#         cv2.circle(cv, (px,py), 8, col, -1)
#         cv2.circle(cv, (px,py), 3, (255,255,255), -1)
#
#     # ── Auto mode legend ──────────────────────
#     def _legend(self, cv):
#         if self.state.control_mode != "auto":
#             return
#         lx, ly = PANEL_W + 10, VP_Y + 10
#         items = [
#             ("☝ point",       "→ DRAW"),
#             ("✋ open_hand",   "→ PAN"),
#             ("✌ v_sign",      "→ POINTER"),
#             ("✊ fist+swipe",  "→ CHANGE IMG"),
#             ("👆👍 l_shape",  "→ ZOOM"),
#             ("4️⃣ four fingers","→ ERASE"),
#             ("👍 thumb_up",   "→ WINDOW"),
#         ]
#         bg_h = len(items)*20 + 14
#         self._rr(cv, lx, ly, 260, bg_h, 5, (10,15,25), -1)
#         cv2.rectangle(cv, (lx,ly),(lx+260,ly+bg_h),(28,42,65),1)
#         self._txt(cv, "AUTO GESTURE MAP", lx+8, ly+16, 0.40, self.ACCENT)
#         for i,(g,m) in enumerate(items):
#             self._txt(cv, f"{g:18s} {m}", lx+8, ly+30+i*20, 0.37, self.TEXT)
#
#     # ── Full render ───────────────────────────
#     def render(self, frame, results):
#         cv = np.full((WINDOW_H, WINDOW_W, 3), self.BG, dtype=np.uint8)
#         # Grid
#         for gx in range(VP_X, WINDOW_W, 40):
#             cv2.line(cv, (gx,VP_Y),(gx,VP_Y+VP_H), self.GRID, 1)
#         for gy in range(VP_Y, VP_Y+VP_H, 40):
#             cv2.line(cv, (VP_X,gy),(WINDOW_W,gy), self.GRID, 1)
#
#         self._btn_rects = {}
#         self._col_rects = []
#
#         self._sidebar(cv)
#         self._viewport(cv)
#         self._topbar(cv)
#         self._botbar(cv)
#         self._camera(cv, frame, results)
#         self._legend(cv)
#         self._cursor(cv)
#         return cv
#
#     # ─────────────────────────────────────────
#     #  MAIN LOOP
#     # ─────────────────────────────────────────
#     def run(self):
#         cv2.namedWindow("MediGest", cv2.WINDOW_NORMAL)
#         cv2.resizeWindow("MediGest", WINDOW_W, WINDOW_H)
#
#         print("\n" + "="*60)
#         print("  MediGest — FIXED VERSION")
#         print("="*60)
#         print(f"  Images : {len(self.images)}")
#         for i,(n,_) in enumerate(self.images):
#             print(f"    [{i+1}] {n}")
#         print()
#         print("  GESTURE → TOOL (AUTO MODE)")
#         print("  ☝  point       → DRAW (move finger to draw)")
#         print("  ✋  open hand   → PAN  (move palm to pan)")
#         print("  ✌  v-sign      → POINTER")
#         print("  ✊  fist+swipe → CHANGE IMAGE (left/right)")
#         print("  👆👍 L-shape   → ZOOM (pinch to adjust)")
#         print("  4-fingers      → ERASE")
#         print("  👍  thumb up   → WINDOW (height=brightness)")
#         print("  🤏  pinch       → CLICK buttons (pointer mode)")
#         print()
#         print("  KEYBOARD SHORTCUTS")
#         print("  Q/ESC  Quit     M  Cycle mode     A  Tab auto/manual")
#         print("  C  Clear        R  Reset view      A/D  Prev/Next image")
#         print("  +/-  Zoom       B  Toggle control mode")
#         print("="*60 + "\n")
#
#         while True:
#             t0 = time.time()
#             ret, frame = self.cap.read()
#             results, flipped = None, None
#             if ret and frame is not None:
#                 results, flipped = self.engine.process(frame)
#                 self.update(results, frame.shape[1], frame.shape[0])
#
#             dt = time.time() - self._last_t
#             self._last_t = time.time()
#             self._fps_buf.append(1.0 / (dt + 1e-9))
#             self.state.fps = sum(self._fps_buf) / len(self._fps_buf)
#
#             canvas = self.render(flipped, results)
#             cv2.imshow("MediGest", canvas)
#
#             key = cv2.waitKey(1) & 0xFF
#             s   = self.state
#             if key in (ord('q'), 27):
#                 break
#             elif key == ord('m'):
#                 modes = [m[0] for m in self.MODES]
#                 s.mode = modes[(modes.index(s.mode)+1) % len(modes)]
#                 self.notify(f"Mode → {s.mode.upper()}")
#             elif key == ord('b'):
#                 s.control_mode = "auto" if s.control_mode == "manual" else "manual"
#                 self.notify(f"Control: {s.control_mode.upper()}")
#             elif key == ord('c'):
#                 self._handle_btn("clr")
#             elif key == ord('r'):
#                 self._handle_btn("rst")
#             elif key in (81, ord('a')):   # left
#                 s.img_idx = (s.img_idx - 1) % len(self.images)
#                 s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
#                 self.notify(f"← {self._name()}")
#             elif key in (83, ord('d')):   # right
#                 s.img_idx = (s.img_idx + 1) % len(self.images)
#                 s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
#                 self.notify(f"→ {self._name()}")
#             elif key in (ord('+'), ord('=')):
#                 s.zoom = min(10.0, s.zoom + 0.2)
#             elif key == ord('-'):
#                 s.zoom = max(0.3, s.zoom - 0.2)
#
#         self.cap.release()
#         cv2.destroyAllWindows()
#
# # ─────────────────────────────────────────────
# #  ENTRY POINT
# # ─────────────────────────────────────────────
# def main():
#     print("="*60)
#     print("  MediGest — Gesture Medical Viewer (Fixed)")
#     print("="*60)
#     try:
#         import mediapipe
#     except ImportError:
#         print("ERROR: pip install mediapipe opencv-python numpy")
#         sys.exit(1)
#
#     images = load_images(IMAGE_FOLDER)
#     viewer = MediGest(images)
#     viewer.run()
#
# if __name__ == "__main__":
#     main()
#!/usr/bin/env python3
"""
MediGest - Gesture-Controlled Medical Imaging Viewer
FIXED VERSION — Correct coordinate mapping, working gestures, Auto/Manual modes
"""

import cv2
import numpy as np
import mediapipe as mp

# ── Mediapipe compatibility: works on all versions ──
try:
    _mp_hands   = mp.solutions.hands
    _mp_drawing = mp.solutions.drawing_utils
    print(f"[INFO] mediapipe loaded via mp.solutions (version: {mp.__version__})")
except AttributeError:
    try:
        from mediapipe.python.solutions import hands          as _mp_hands
        from mediapipe.python.solutions import drawing_utils  as _mp_drawing
        print("[INFO] mediapipe loaded via mediapipe.python.solutions")
    except ImportError:
        import importlib, sys
        _mp_hands   = importlib.import_module("mediapipe.solutions.hands")
        _mp_drawing = importlib.import_module("mediapipe.solutions.drawing_utils")
        print("[INFO] mediapipe loaded via importlib fallback")

import math
import time
import os
import sys
from collections import deque
from dataclasses import dataclass, field
from typing import Optional, List, Tuple

# ─────────────────────────────────────────────
#  CONFIGURATION
# ─────────────────────────────────────────────
WINDOW_W, WINDOW_H = 1400, 900
PANEL_W   = 260
TOPBAR_H  = 55
BOTBAR_H  = 80
THUMB_H   = 72

# Viewport (where the image lives)
VP_X = PANEL_W
VP_Y = TOPBAR_H
VP_W = WINDOW_W - PANEL_W
VP_H = WINDOW_H - TOPBAR_H - BOTBAR_H

SMOOTHING        = 0.35       # higher = faster pointer follow (was 0.18 – too slow)
PINCH_DIST_OPEN  = 0.10      # pinch threshold (normalized 0-1)
PINCH_DIST_CLOSE = 0.055
SWIPE_VEL_THR    = 0.018     # normalized velocity for swipe
GESTURE_COOLDOWN = 0.40      # seconds between discrete gesture triggers
DRAW_COLOR_DEF   = (0, 255, 120)

IMAGE_FOLDER = r"D:\Final_year_project\images"
SUPPORTED_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".dcm"}

# ─────────────────────────────────────────────
#  IMAGE LOADING
# ─────────────────────────────────────────────
def load_images(folder: str) -> list:
    """Returns list of (name, bgr_image)."""
    imgs = []
    if not os.path.isdir(folder):
        print(f"[WARN] Folder not found: {folder}")
        return [("[placeholder]", _placeholder(f"Folder not found:\n{folder}"))]
    files = sorted(f for f in os.listdir(folder)
                   if os.path.splitext(f)[1].lower() in SUPPORTED_EXT)
    if not files:
        return [("[no images]", _placeholder("No images found in folder.\nAdd .jpg/.png files."))]
    print(f"[INFO] Loading {len(files)} images from {folder}")
    for fname in files:
        path = os.path.join(folder, fname)
        ext  = os.path.splitext(fname)[1].lower()
        name = os.path.splitext(fname)[0]
        try:
            img = _load_dicom(path) if ext == ".dcm" else cv2.imread(path, cv2.IMREAD_COLOR)
            if img is None:
                continue
            if len(img.shape) == 2:
                img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            elif img.shape[2] == 4:
                img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
            imgs.append((name, img))
            print(f"  [OK] {fname}")
        except Exception as e:
            print(f"  [ERR] {fname}: {e}")
    return imgs or [("[load fail]", _placeholder("All images failed to load."))]

def _load_dicom(path):
    try:
        import pydicom
        ds  = pydicom.dcmread(path)
        arr = ds.pixel_array.astype(np.float32)
        arr = (arr - arr.min()) / (arr.max() - arr.min() + 1e-9) * 255
        arr = arr.astype(np.uint8)
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR) if arr.ndim == 2 else arr
    except Exception as e:
        print(f"  [DICOM ERR] {e}")
        return None

def _placeholder(msg):
    img = np.full((512, 512, 3), (15, 22, 35), dtype=np.uint8)
    y0  = 200
    for line in msg.split("\n"):
        cv2.putText(img, line.strip(), (60, y0),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 180, 140), 1, cv2.LINE_AA)
        y0 += 30
    return img

# ─────────────────────────────────────────────
#  GESTURE ENGINE  (fixed coordinate mapping)
# ─────────────────────────────────────────────
class GestureEngine:
    """
    All positions returned are in DISPLAY PIXEL SPACE (viewport-relative).
    The camera is mirrored so left/right are natural.
    """
    PINCH_CLOSE = PINCH_DIST_CLOSE
    PINCH_OPEN  = PINCH_DIST_OPEN

    def __init__(self):
        self.hands = _mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=2,
            min_detection_confidence=0.75,
            min_tracking_confidence=0.70,
        )
        self.mp_draw  = _mp_drawing
        self.mp_hands = _mp_hands

    def process(self, frame_bgr):
        """Returns MediaPipe results on a flipped (mirrored) frame."""
        flipped = cv2.flip(frame_bgr, 1)
        rgb     = cv2.cvtColor(flipped, cv2.COLOR_BGR2RGB)
        return self.hands.process(rgb), flipped

    @staticmethod
    def lm_to_px(lm, frame_w, frame_h):
        """Convert landmark list to pixel coords on the CAMERA frame."""
        return [(lm[i].x * frame_w, lm[i].y * frame_h) for i in range(21)]

    @staticmethod
    def finger_up(lm):
        """[thumb, index, middle, ring, pinky] — 1=up, 0=down."""
        # thumb: compare tip x with ip x (already mirrored)
        t  = 1 if lm[4].x < lm[3].x else 0
        fi = [t]
        for tip, pip in [(8,6),(12,10),(16,14),(20,18)]:
            fi.append(1 if lm[tip].y < lm[pip].y else 0)
        return fi

    @staticmethod
    def pinch_dist(lm):
        """Normalized distance between thumb tip and index tip."""
        return math.hypot(lm[4].x - lm[8].x, lm[4].y - lm[8].y)

    @staticmethod
    def hand_center_norm(lm):
        """Normalized center of palm (wrist + middle MCP average)."""
        return ((lm[0].x + lm[9].x) / 2, (lm[0].y + lm[9].y) / 2)

    def classify(self, lm):
        """
        Returns (gesture_name, confidence).
        Strict, non-overlapping rules ordered by specificity.
        """
        f   = self.finger_up(lm)
        pd  = self.pinch_dist(lm)
        tot = sum(f)

        # --- Pinch (thumb+index close, regardless of other fingers) ---
        if pd < self.PINCH_CLOSE:
            return "pinch", 0.96

        # --- All fingers up ---
        if f == [1,1,1,1,1]:
            return "open_hand", 0.94

        # --- Fist (all down) ---
        if f == [0,0,0,0,0]:
            return "fist", 0.93

        # --- Point (only index up) ---
        if f == [0,1,0,0,0]:
            return "point", 0.95

        # --- V sign (index + middle up) ---
        if f == [0,1,1,0,0]:
            return "v_sign", 0.91

        # --- Thumbs up ---
        if f == [1,0,0,0,0]:
            return "thumb_up", 0.90

        # --- L shape (thumb + index) ---
        if f == [1,1,0,0,0]:
            return "l_shape", 0.87

        # --- Four fingers (index-pinky, no thumb) ---
        if f == [0,1,1,1,1]:
            return "four_fingers", 0.88

        # --- Rock (index + pinky) ---
        if f == [0,1,0,0,1]:
            return "rock", 0.85

        return "unknown", 0.0

# ─────────────────────────────────────────────
#  APPLICATION STATE
# ─────────────────────────────────────────────
@dataclass
class State:
    # Mode system
    control_mode: str = "manual"      # "manual" | "auto"
    mode: str = "pointer"             # current tool mode

    # Image
    img_idx: int   = 0
    zoom: float    = 1.0
    pan_x: float   = 0.0
    pan_y: float   = 0.0
    brightness: float = 1.0
    contrast: float   = 1.0

    # Drawing
    draw_color: Tuple[int,int,int] = (0, 255, 120)
    draw_thick: int = 3
    eraser_sz:  int = 35
    is_drawing: bool = False

    # Measure
    measure_pts: list = field(default_factory=list)

    # Pointer (display pixels)
    smooth_px: float = 0.0
    smooth_py: float = 0.0

    # Gesture state
    gesture: str    = ""
    confidence: float = 0.0
    pinch_ref_dist: Optional[float] = None
    pinch_ref_zoom: float = 1.0
    pan_ref: Optional[Tuple[float,float]] = None
    swipe_ref_x: Optional[float] = None
    prev_cx: float = 0.0    # for velocity-based swipe
    last_trigger: float = 0.0  # cooldown timer

    # UI
    notification: str = ""
    notif_expire: float = 0.0
    fps: float = 0.0

# ─────────────────────────────────────────────
#  VIEWER
# ─────────────────────────────────────────────
class MediGest:
    # ── Theme ─────────────────────────────────
    BG       = (10, 14, 22)
    PNL      = (14, 20, 32)
    ACCENT   = (0, 220, 160)
    BLUE     = (0, 160, 255)
    TEXT     = (215, 230, 255)
    MUTED    = (90, 115, 145)
    BTN      = (22, 34, 52)
    BTN_ON   = (0, 90, 72)
    GRID     = (18, 26, 40)
    WARN     = (0, 80, 220)

    DRAW_COLORS = [
        (0, 255, 120),   # teal
        (0, 200, 255),   # cyan
        (80,  80, 255),  # blue
        (255, 80,  80),  # red
        (255, 220,  0),  # yellow
        (255, 255, 255), # white
    ]

    MODES = [
        ("pointer",  "☝  POINTER"),
        ("draw",     "✏  DRAW"),
        ("erase",    "⌫  ERASE"),
        ("pan",      "✋  PAN"),
        ("zoom",     "🔍  ZOOM"),
        ("measure",  "📏  MEASURE"),
        ("window",   "☀  WINDOW"),
    ]

    # Gesture → mode mapping (for AUTO mode)
    # Only gestures that are unambiguous and held
    GESTURE_MODE_MAP = {
        "point":       "draw",
        "open_hand":   "pan",
        "v_sign":      "pointer",
        "fist":        "pointer",   # fist held = pointer (swipe handled separately)
        "l_shape":     "zoom",
        "four_fingers":"erase",
        "thumb_up":    "window",
    }

    def __init__(self, images):
        self.images = images
        self.state  = State()
        # Per-image annotation overlays
        self.overlays = {
            i: np.zeros((*img.shape[:2], 4), dtype=np.uint8)
            for i, (_, img) in enumerate(images)
        }
        self.engine  = GestureEngine()
        self.cap     = cv2.VideoCapture(0)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self._fps_buf  = deque(maxlen=30)
        self._last_t   = time.time()
        self._btn_rects = {}   # key → (x,y,w,h)
        self._col_rects = []   # [(x,y,w,h), ...]

        # Swipe velocity tracker
        self._cx_history = deque(maxlen=8)

    # ── Helpers ───────────────────────────────
    def _img(self):
        return self.images[self.state.img_idx][1].copy()

    def _name(self):
        return self.images[self.state.img_idx][0]

    def notify(self, msg, dur=2.0):
        self.state.notification = msg
        self.state.notif_expire = time.time() + dur

    def _cooldown_ok(self):
        if time.time() - self.state.last_trigger > GESTURE_COOLDOWN:
            self.state.last_trigger = time.time()
            return True
        return False

    # ── Image view transform ──────────────────
    def _view(self, img, w, h):
        s  = self.state
        nw = int(img.shape[1] * s.zoom)
        nh = int(img.shape[0] * s.zoom)
        zoomed = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        px = int(max(0, min(s.pan_x, max(0, nw - w))))
        py = int(max(0, min(s.pan_y, max(0, nh - h))))
        s.pan_x, s.pan_y = float(px), float(py)
        crop = zoomed[py:py+h, px:px+w]
        if crop.shape[0] < h or crop.shape[1] < w:
            pad = np.zeros((h, w, 3), dtype=np.uint8)
            pad[:crop.shape[0], :crop.shape[1]] = crop
            return pad
        return crop

    # ── Pointer → image space ─────────────────
    def _px_to_img(self, px, py):
        """Convert display pixel (viewport-relative) to image pixel."""
        s  = self.state
        ix = int((px / VP_W) * VP_W / s.zoom + s.pan_x / s.zoom)
        iy = int((py / VP_H) * VP_H / s.zoom + s.pan_y / s.zoom)
        return ix, iy

    # ─────────────────────────────────────────
    #  GESTURE UPDATE  (the main fixed logic)
    # ─────────────────────────────────────────
    def update(self, results, cam_w, cam_h):
        s = self.state

        if not results or not results.multi_hand_landmarks:
            # Reset transient state when hand leaves
            s.gesture      = ""
            s.is_drawing   = False
            s.pinch_ref_dist = None
            s.pan_ref      = None
            s.swipe_ref_x  = None
            self._cx_history.clear()
            return

        lm         = results.multi_hand_landmarks[0].landmark
        gesture, conf = self.engine.classify(lm)
        s.gesture  = gesture
        s.confidence = conf

        # ── Smooth pointer  ────────────────────
        # Map landmark[8] (index tip) from normalized cam → display viewport
        # Camera is already flipped, so x=0 is left of display
        raw_px = lm[8].x * VP_W + VP_X
        raw_py = lm[8].y * VP_H + VP_Y
        s.smooth_px += (raw_px - s.smooth_px) * SMOOTHING
        s.smooth_py += (raw_py - s.smooth_py) * SMOOTHING
        px = int(s.smooth_px)
        py = int(s.smooth_py)

        # Viewport-relative pointer
        vrel_x = px - VP_X
        vrel_y = py - VP_Y
        in_vp  = (0 <= vrel_x < VP_W and 0 <= vrel_y < VP_H)

        # Palm center (normalized) for pan/swipe
        cx_norm, cy_norm = self.engine.hand_center_norm(lm)
        self._cx_history.append(cx_norm)

        # ── AUTO mode: map gesture → tool mode ─
        if s.control_mode == "auto":
            mapped = self.GESTURE_MODE_MAP.get(gesture)
            if mapped and mapped != s.mode:
                # Don't override pinch (used for zoom/click) or unknown
                if gesture not in ("pinch", "unknown"):
                    s.mode = mapped

        # ─────────────────────────────────────
        #  TOOL BEHAVIOURS
        # ─────────────────────────────────────

        # ── 1. POINTER / button click via pinch ──
        if gesture == "pinch" and s.mode == "pointer":
            if in_vp or px < VP_X:   # also allow sidebar clicks
                hit = self._hit_btn(px, py)
                if hit and self._cooldown_ok():
                    self._handle_btn(hit)
            s.is_drawing = False
            return

        # ── 2. DRAW / ANNOTATE ───────────────
        if s.mode in ("draw",):
            if gesture in ("point", "pinch") and in_vp:
                ov  = self.overlays[s.img_idx]
                ix, iy = vrel_x, vrel_y
                if s.is_drawing and hasattr(self, "_last_draw") and self._last_draw is not None:
                    bgr = np.ascontiguousarray(ov[:, :, :3])
                    cv2.line(bgr, self._last_draw, (ix, iy), s.draw_color, s.draw_thick)
                    ov[:, :, :3] = bgr
                    ov[:, :,  3] = np.where(np.any(ov[:, :, :3] > 0, axis=2), 210, ov[:, :, 3])
                s.is_drawing    = True
                self._last_draw = (ix, iy)
            else:
                s.is_drawing    = False
                self._last_draw = None
            return

        # ── 3. ERASE ─────────────────────────
        if s.mode == "erase":
            if gesture in ("fist", "point", "four_fingers") and in_vp:
                ov  = self.overlays[s.img_idx]
                ix, iy = vrel_x, vrel_y
                er  = s.eraser_sz
                bgr = np.ascontiguousarray(ov[:, :, :3])
                alp = np.ascontiguousarray(ov[:, :,  3])
                cv2.circle(bgr, (ix, iy), er, (0, 0, 0), -1)
                cv2.circle(alp, (ix, iy), er, 0, -1)
                ov[:, :, :3] = bgr
                ov[:, :,  3] = alp
            return

        # ── 4. PAN ────────────────────────────
        if s.mode == "pan":
            if gesture == "open_hand":
                if s.pan_ref is None:
                    s.pan_ref = (cx_norm, cy_norm)
                else:
                    dx = (cx_norm - s.pan_ref[0]) * VP_W * s.zoom
                    dy = (cy_norm - s.pan_ref[1]) * VP_H * s.zoom
                    s.pan_x -= dx
                    s.pan_y -= dy
                    s.pan_ref = (cx_norm, cy_norm)
            else:
                s.pan_ref = None
            return

        # ── 5. ZOOM ───────────────────────────
        if s.mode == "zoom":
            pd = self.engine.pinch_dist(lm)
            if gesture in ("pinch", "l_shape"):
                if s.pinch_ref_dist is None:
                    s.pinch_ref_dist = pd
                    s.pinch_ref_zoom = s.zoom
                else:
                    # Use raw pinch distance delta
                    delta = (pd - s.pinch_ref_dist) * 10.0
                    s.zoom = max(0.3, min(10.0, s.pinch_ref_zoom + delta))
            else:
                s.pinch_ref_dist = None
            return

        # ── 6. WINDOW (brightness via palm height) ──
        if s.mode == "window":
            # Palm y position controls brightness: top=bright, bottom=dim
            s.brightness = max(0.3, min(2.5, 2.5 - cy_norm * 2.2))
            return

        # ── 7. MEASURE ───────────────────────
        if s.mode == "measure":
            if gesture == "pinch" and in_vp and self._cooldown_ok():
                s.measure_pts.append((vrel_x, vrel_y))
                if len(s.measure_pts) > 2:
                    s.measure_pts = s.measure_pts[-2:]
                self.notify(f"Point {len(s.measure_pts)} set")
            return

        # ─────────────────────────────────────
        #  GLOBAL: Image swipe (fist + horizontal sweep)
        #  Works in ANY mode
        # ─────────────────────────────────────
        if gesture == "fist" and len(self._cx_history) >= 4:
            vel = self._cx_history[-1] - self._cx_history[-4]
            if abs(vel) > SWIPE_VEL_THR and self._cooldown_ok():
                if vel > 0:
                    self.state.img_idx = (self.state.img_idx + 1) % len(self.images)
                else:
                    self.state.img_idx = (self.state.img_idx - 1) % len(self.images)
                s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
                self.notify(f"Image: {self._name()}")

        # ── Two-hand pinch zoom (global) ─────
        if results.multi_hand_landmarks and len(results.multi_hand_landmarks) >= 2:
            lm2  = results.multi_hand_landmarks[1].landmark
            cx1  = (lm[4].x + lm[8].x) / 2
            cy1  = (lm[4].y + lm[8].y) / 2
            cx2  = (lm2[4].x + lm2[8].x) / 2
            cy2  = (lm2[4].y + lm2[8].y) / 2
            dist = math.hypot(cx1-cx2, cy1-cy2)
            if s.pinch_ref_dist is None:
                s.pinch_ref_dist = dist
                s.pinch_ref_zoom = s.zoom
            else:
                ratio  = dist / (s.pinch_ref_dist + 1e-6)
                s.zoom = max(0.3, min(10.0, s.pinch_ref_zoom * ratio))
        else:
            if s.mode != "zoom":    # don't reset zoom mode's ref
                s.pinch_ref_dist = None

    # ── Button hit test ───────────────────────
    def _hit_btn(self, px, py):
        for key, (bx, by, bw, bh) in self._btn_rects.items():
            if bx <= px <= bx+bw and by <= py <= by+bh:
                return key
        for ci, (cx, cy, cw, ch) in enumerate(self._col_rects):
            if cx <= px <= cx+cw and cy <= py <= cy+ch:
                return f"col_{ci}"
        return None

    def _handle_btn(self, key):
        s = self.state
        if key in [m[0] for m in self.MODES]:
            s.mode = key
            self.notify(f"Mode → {key.upper()}")
        elif key == "manual":
            s.control_mode = "manual"
            self.notify("Control: MANUAL")
        elif key == "auto":
            s.control_mode = "auto"
            self.notify("Control: AUTO (gesture-driven)")
        elif key == "clr":
            self.overlays[s.img_idx] = np.zeros_like(self.overlays[s.img_idx])
            s.measure_pts = []
            self.notify("Canvas cleared")
        elif key == "undo":
            self.notify("Undo (stroke tracking coming)")
        elif key == "rst":
            s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
            s.brightness, s.contrast = 1.0, 1.0
            self.notify("View reset")
        elif key == "inv":
            n, img = self.images[s.img_idx]
            self.images[s.img_idx] = (n, cv2.bitwise_not(img))
            self.notify("Inverted")
        elif key == "rot":
            n, img = self.images[s.img_idx]
            rotated = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
            self.images[s.img_idx] = (n, rotated)
            self.overlays[s.img_idx] = np.zeros((*rotated.shape[:2], 4), dtype=np.uint8)
            self.notify("Rotated 90°")
        elif key == "flp":
            n, img = self.images[s.img_idx]
            self.images[s.img_idx] = (n, cv2.flip(img, 1))
            self.notify("Flipped")
        elif key.startswith("col_"):
            ci = int(key.split("_")[1])
            s.draw_color = self.DRAW_COLORS[ci]
            self.notify("Color changed")

    # ─────────────────────────────────────────
    #  RENDERING
    # ─────────────────────────────────────────
    @staticmethod
    def _rr(img, x, y, w, h, r, col, t=-1):
        """Rounded rectangle."""
        cv2.rectangle(img, (x+r, y), (x+w-r, y+h), col, t)
        cv2.rectangle(img, (x, y+r), (x+w, y+h-r), col, t)
        for cx, cy in [(x+r,y+r),(x+w-r,y+r),(x+r,y+h-r),(x+w-r,y+h-r)]:
            cv2.circle(img, (cx, cy), r, col, t)

    def _txt(self, img, s, x, y, sc=0.52, col=None, th=1):
        cv2.putText(img, s, (x, y), cv2.FONT_HERSHEY_DUPLEX,
                    sc, col or self.TEXT, th, cv2.LINE_AA)

    # ── Sidebar ───────────────────────────────
    def _sidebar(self, cv):
        s = self.state
        cv2.rectangle(cv, (0,0), (PANEL_W, WINDOW_H), self.PNL, -1)
        cv2.line(cv, (PANEL_W,0), (PANEL_W,WINDOW_H), (28,42,65), 1)

        # Logo
        cv2.rectangle(cv, (0,0), (PANEL_W,58), (10,15,25), -1)
        self._txt(cv, "MEDIGEST", 14, 30, 0.80, self.ACCENT, 2)
        self._txt(cv, "Gesture Medical Viewer", 10, 48, 0.36, self.MUTED)
        cv2.line(cv, (8,56), (PANEL_W-8,56), (28,42,65), 1)

        y = 68
        # ── Control mode toggle ───────────────
        self._txt(cv, "CONTROL MODE", 12, y+12, 0.38, self.MUTED)
        y += 20
        for label, key in [("MANUAL","manual"),("AUTO","auto")]:
            bx, by, bw, bh = 10, y, (PANEL_W-24)//2 - 2, 32
            if key == "auto":
                bx = PANEL_W//2 + 2
            active = (s.control_mode == key)
            bg = self.BTN_ON if active else self.BTN
            self._rr(cv, bx, by, bw, bh, 5, bg, -1)
            col = self.ACCENT if active else self.TEXT
            self._txt(cv, label, bx + bw//2 - len(label)*4, by+22, 0.48, col)
            self._btn_rects[key] = (bx, by, bw, bh)
        y += 40
        cv2.line(cv, (8,y), (PANEL_W-8,y), (28,42,65), 1)
        y += 8

        # ── Mode buttons ─────────────────────
        self._txt(cv, "TOOL MODE", 12, y+12, 0.38, self.MUTED)
        y += 18
        for mode_id, label in self.MODES:
            bx, by, bw, bh = 8, y, PANEL_W-16, 34
            active = (s.mode == mode_id)
            bg = self.BTN_ON if active else self.BTN
            self._rr(cv, bx, by, bw, bh, 5, bg, -1)
            if active:
                cv2.rectangle(cv, (bx,by), (bx+3,by+bh), self.ACCENT, -1)
            col = self.ACCENT if active else self.TEXT
            self._txt(cv, label, bx+14, by+23, 0.48, col)
            self._btn_rects[mode_id] = (bx, by, bw, bh)
            y += 38

        cv2.line(cv, (8,y), (PANEL_W-8,y), (28,42,65), 1)
        y += 8

        # ── Draw colors ───────────────────────
        if s.mode in ("draw",):
            self._txt(cv, "COLOR", 12, y+12, 0.38, self.MUTED)
            y += 20
            self._col_rects = []
            for ci, col in enumerate(self.DRAW_COLORS):
                cx_ = 14 + ci*38
                cy_ = y
                cv2.circle(cv, (cx_+14, cy_+14), 13, col, -1)
                if s.draw_color == col:
                    cv2.circle(cv, (cx_+14, cy_+14), 16, (255,255,255), 2)
                self._col_rects.append((cx_, cy_, 28, 28))
            y += 36
        else:
            self._col_rects = []

        # ── B/C sliders ───────────────────────
        self._txt(cv, "BRIGHTNESS", 12, y+12, 0.38, self.MUTED)
        y += 18
        self._slider(cv, 12, y, PANEL_W-24, (s.brightness-0.3)/2.2, self.BLUE)
        y += 20
        self._txt(cv, "CONTRAST", 12, y+8, 0.38, self.MUTED)
        y += 16
        self._slider(cv, 12, y, PANEL_W-24, (s.contrast-0.3)/1.7, (190,110,255))
        y += 24

        cv2.line(cv, (8,y), (PANEL_W-8,y), (28,42,65), 1)
        y += 8

        # ── Image thumbnails ──────────────────
        self._txt(cv, "IMAGES", 12, y+12, 0.38, self.MUTED)
        y += 18
        for ii, (name, img) in enumerate(self.images):
            if y + THUMB_H > WINDOW_H - 10:
                break
            active = (ii == s.img_idx)
            bg = self.BTN_ON if active else self.BTN
            self._rr(cv, 8, y, PANEL_W-16, THUMB_H, 4, bg, -1)
            if active:
                cv2.rectangle(cv, (8,y), (11,y+THUMB_H), self.ACCENT, -1)
            thumb = cv2.resize(img, (THUMB_H-4, THUMB_H-16))
            try:
                cv[y+2:y+2+thumb.shape[0], 14:14+thumb.shape[1]] = thumb
            except Exception:
                pass
            self._txt(cv, name[:18], 14+THUMB_H-4+4, y+24, 0.38, self.ACCENT if active else self.TEXT)
            y += THUMB_H + 4

    def _slider(self, cv, x, y, w, val, col):
        h = 10
        cv2.rectangle(cv, (x, y+h//2-2), (x+w, y+h//2+2), (28,42,65), -1)
        fw = int(w * max(0, min(1, val)))
        cv2.rectangle(cv, (x, y+h//2-2), (x+fw, y+h//2+2), col, -1)
        cv2.circle(cv, (x+fw, y+h//2), 6, col, -1)

    # ── Top bar ───────────────────────────────
    def _topbar(self, cv):
        s = self.state
        cv2.rectangle(cv, (PANEL_W,0), (WINDOW_W,TOPBAR_H), (10,15,25), -1)
        cv2.line(cv, (PANEL_W,TOPBAR_H), (WINDOW_W,TOPBAR_H), (28,42,65), 1)
        self._txt(cv, self._name().upper(), PANEL_W+18, 34, 0.70, self.TEXT, 1)

        # Zoom
        self._txt(cv, f"ZOOM {s.zoom:.1f}×", WINDOW_W-410, 34, 0.52, self.ACCENT)
        # FPS
        self._txt(cv, f"FPS {s.fps:.0f}", WINDOW_W-300, 34, 0.48, self.MUTED)
        # Mode badge
        self._rr(cv, WINDOW_W-220, 12, 100, 30, 4, self.BTN_ON, -1)
        self._txt(cv, s.mode.upper(), WINDOW_W-210, 32, 0.50, self.ACCENT)
        # Control mode badge
        ctrl_col = (0,200,255) if s.control_mode == "auto" else self.MUTED
        self._txt(cv, f"[{s.control_mode.upper()}]", WINDOW_W-108, 32, 0.46, ctrl_col)
        # Gesture label
        if s.gesture and s.gesture != "unknown":
            g_col = (180,255,200) if s.confidence > 0.88 else (180,180,180)
            self._txt(cv, f"✋ {s.gesture}  {int(s.confidence*100)}%",
                      PANEL_W+350, 34, 0.48, g_col)

    # ── Viewport ──────────────────────────────
    def _viewport(self, cv):
        s   = self.state
        img = self._img()

        # Brightness / contrast
        img = cv2.convertScaleAbs(img, alpha=s.contrast, beta=(s.brightness-1.0)*100)

        # Composite annotation
        ov     = self.overlays[s.img_idx]
        ov_bgr = np.ascontiguousarray(ov[:, :, :3]).astype(np.float32)
        ov_a   = np.ascontiguousarray(ov[:, :, 3:4]).astype(np.float32) / 255.0
        img    = (img.astype(np.float32) * (1 - ov_a) + ov_bgr * ov_a).astype(np.uint8)

        view   = self._view(img, VP_W, VP_H)

        # Subtle scanlines
        scan = np.zeros_like(view)
        scan[::5,:] = 6
        view = cv2.add(view, scan)

        cv2.rectangle(view, (0,0), (VP_W-1,VP_H-1), (25,55,45), 2)
        cv[VP_Y:VP_Y+VP_H, VP_X:VP_X+VP_W] = view

        # Measure line
        if s.mode == "measure" and len(s.measure_pts) == 2:
            p1 = (s.measure_pts[0][0]+VP_X, s.measure_pts[0][1]+VP_Y)
            p2 = (s.measure_pts[1][0]+VP_X, s.measure_pts[1][1]+VP_Y)
            cv2.line(cv, p1, p2, self.ACCENT, 2)
            dist_px = math.hypot(p2[0]-p1[0], p2[1]-p1[1])
            mid = ((p1[0]+p2[0])//2, (p1[1]+p2[1])//2)
            self._txt(cv, f"{dist_px*0.26:.1f} mm", mid[0]+6, mid[1]-6, 0.55, (255,220,0))
            cv2.circle(cv, p1, 5, self.ACCENT, -1)
            cv2.circle(cv, p2, 5, self.ACCENT, -1)

        # Draw/Erase cursor ring
        px, py = int(s.smooth_px), int(s.smooth_py)
        if s.mode == "draw" and 0 <= px < WINDOW_W and 0 <= py < WINDOW_H:
            cv2.circle(cv, (px,py), s.draw_thick+3, s.draw_color, 2)
        elif s.mode == "erase" and 0 <= px < WINDOW_W and 0 <= py < WINDOW_H:
            cv2.circle(cv, (px,py), s.eraser_sz, (200,100,50), 2)
            cv2.line(cv, (px-7,py),(px+7,py),(200,100,50),1)
            cv2.line(cv, (px,py-7),(px,py+7),(200,100,50),1)

    # ── Bottom bar ────────────────────────────
    def _botbar(self, cv):
        by = WINDOW_H - BOTBAR_H
        cv2.rectangle(cv, (PANEL_W,by), (WINDOW_W,WINDOW_H), (10,15,25), -1)
        cv2.line(cv, (PANEL_W,by), (WINDOW_W,by), (28,42,65), 1)

        btns = [("CLEAR","clr",(0,55,90)),("UNDO","undo",(0,50,70)),
                ("RESET","rst",(70,28,0)),("INVERT","inv",(0,40,80)),
                ("ROTATE","rot",(38,18,75)),("FLIP","flp",(28,56,38))]
        bx = PANEL_W + 18
        for lbl, key, col in btns:
            rx,ry,rw,rh = bx, by+14, 88, 50
            self._rr(cv, rx,ry,rw,rh, 6, self.BTN, -1)
            self._rr(cv, rx,ry,rw,rh, 6, col, 1)
            self._txt(cv, lbl, rx+6, ry+32, 0.50, self.TEXT)
            self._btn_rects[key] = (rx,ry,rw,rh)
            bx += 100

        # Notification
        s = self.state
        if s.notification and time.time() < s.notif_expire:
            nw = len(s.notification)*10+24
            self._rr(cv, PANEL_W+18, by+68, nw, 24, 4, self.BTN_ON, -1)
            self._txt(cv, s.notification, PANEL_W+28, by+83, 0.48, self.ACCENT)

        self._txt(cv, f"Pan({s.pan_x:.0f},{s.pan_y:.0f})  B:{s.brightness:.1f}  C:{s.contrast:.1f}",
                  WINDOW_W-360, by+30, 0.40, self.MUTED)
        self._txt(cv, "PT: DEMO-2024-001  |  MRI 1.5T  |  Routine",
                  WINDOW_W-360, by+52, 0.38, self.MUTED)

    # ── Camera feed ───────────────────────────
    def _camera(self, cv, frame, results):
        th, tw = 130, 175
        tx, ty = WINDOW_W-tw-8, 62
        if frame is None:
            return
        small = cv2.resize(frame, (tw, th))
        if results and results.multi_hand_landmarks:
            _mp_drawing.draw_landmarks(
                small,
                results.multi_hand_landmarks[0],
                _mp_hands.HAND_CONNECTIONS,
                _mp_drawing.DrawingSpec((0,220,160),1,2),
                _mp_drawing.DrawingSpec((0,140,255),1,1),
            )
        cv[ty:ty+th, tx:tx+tw] = small
        cv2.rectangle(cv, (tx-2,ty-2),(tx+tw+2,ty+th+2), self.ACCENT, 1)
        self._txt(cv, "CAMERA", tx+4, ty+th+14, 0.36, self.MUTED)

    # ── Cursor ────────────────────────────────
    def _cursor(self, cv):
        s  = self.state
        px = int(s.smooth_px)
        py = int(s.smooth_py)
        if px == 0 and py == 0:
            return
        col = {
            "pointer": self.ACCENT, "draw": s.draw_color,
            "erase":   (200,100,50), "zoom": self.BLUE,
            "pan":     (220,180,80), "measure":(255,220,0),
            "window":  (200,200,100),
        }.get(s.mode, self.ACCENT)
        # Glow
        ov = cv.copy()
        cv2.circle(ov, (px,py), 16, col, -1)
        cv2.addWeighted(ov, 0.18, cv, 0.82, 0, cv)
        cv2.circle(cv, (px,py), 8, col, -1)
        cv2.circle(cv, (px,py), 3, (255,255,255), -1)

    # ── Auto mode legend ──────────────────────
    def _legend(self, cv):
        if self.state.control_mode != "auto":
            return
        lx, ly = PANEL_W + 10, VP_Y + 10
        items = [
            ("☝ point",       "→ DRAW"),
            ("✋ open_hand",   "→ PAN"),
            ("✌ v_sign",      "→ POINTER"),
            ("✊ fist+swipe",  "→ CHANGE IMG"),
            ("👆👍 l_shape",  "→ ZOOM"),
            ("4️⃣ four fingers","→ ERASE"),
            ("👍 thumb_up",   "→ WINDOW"),
        ]
        bg_h = len(items)*20 + 14
        self._rr(cv, lx, ly, 260, bg_h, 5, (10,15,25), -1)
        cv2.rectangle(cv, (lx,ly),(lx+260,ly+bg_h),(28,42,65),1)
        self._txt(cv, "AUTO GESTURE MAP", lx+8, ly+16, 0.40, self.ACCENT)
        for i,(g,m) in enumerate(items):
            self._txt(cv, f"{g:18s} {m}", lx+8, ly+30+i*20, 0.37, self.TEXT)

    # ── Full render ───────────────────────────
    def render(self, frame, results):
        cv = np.full((WINDOW_H, WINDOW_W, 3), self.BG, dtype=np.uint8)
        # Grid
        for gx in range(VP_X, WINDOW_W, 40):
            cv2.line(cv, (gx,VP_Y),(gx,VP_Y+VP_H), self.GRID, 1)
        for gy in range(VP_Y, VP_Y+VP_H, 40):
            cv2.line(cv, (VP_X,gy),(WINDOW_W,gy), self.GRID, 1)

        self._btn_rects = {}
        self._col_rects = []

        self._sidebar(cv)
        self._viewport(cv)
        self._topbar(cv)
        self._botbar(cv)
        self._camera(cv, frame, results)
        self._legend(cv)
        self._cursor(cv)
        return cv

    # ─────────────────────────────────────────
    #  MAIN LOOP
    # ─────────────────────────────────────────
    def run(self):
        cv2.namedWindow("MediGest", cv2.WINDOW_NORMAL)
        cv2.resizeWindow("MediGest", WINDOW_W, WINDOW_H)

        print("\n" + "="*60)
        print("  MediGest — FIXED VERSION")
        print("="*60)
        print(f"  Images : {len(self.images)}")
        for i,(n,_) in enumerate(self.images):
            print(f"    [{i+1}] {n}")
        print()
        print("  GESTURE → TOOL (AUTO MODE)")
        print("  ☝  point       → DRAW (move finger to draw)")
        print("  ✋  open hand   → PAN  (move palm to pan)")
        print("  ✌  v-sign      → POINTER")
        print("  ✊  fist+swipe → CHANGE IMAGE (left/right)")
        print("  👆👍 L-shape   → ZOOM (pinch to adjust)")
        print("  4-fingers      → ERASE")
        print("  👍  thumb up   → WINDOW (height=brightness)")
        print("  🤏  pinch       → CLICK buttons (pointer mode)")
        print()
        print("  KEYBOARD SHORTCUTS")
        print("  Q/ESC  Quit     M  Cycle mode     A  Tab auto/manual")
        print("  C  Clear        R  Reset view      A/D  Prev/Next image")
        print("  +/-  Zoom       B  Toggle control mode")
        print("="*60 + "\n")

        while True:
            t0 = time.time()
            ret, frame = self.cap.read()
            results, flipped = None, None
            if ret and frame is not None:
                results, flipped = self.engine.process(frame)
                self.update(results, frame.shape[1], frame.shape[0])

            dt = time.time() - self._last_t
            self._last_t = time.time()
            self._fps_buf.append(1.0 / (dt + 1e-9))
            self.state.fps = sum(self._fps_buf) / len(self._fps_buf)

            canvas = self.render(flipped, results)
            cv2.imshow("MediGest", canvas)

            key = cv2.waitKey(1) & 0xFF
            s   = self.state
            if key in (ord('q'), 27):
                break
            elif key == ord('m'):
                modes = [m[0] for m in self.MODES]
                s.mode = modes[(modes.index(s.mode)+1) % len(modes)]
                self.notify(f"Mode → {s.mode.upper()}")
            elif key == ord('b'):
                s.control_mode = "auto" if s.control_mode == "manual" else "manual"
                self.notify(f"Control: {s.control_mode.upper()}")
            elif key == ord('c'):
                self._handle_btn("clr")
            elif key == ord('r'):
                self._handle_btn("rst")
            elif key in (81, ord('a')):   # left
                s.img_idx = (s.img_idx - 1) % len(self.images)
                s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
                self.notify(f"← {self._name()}")
            elif key in (83, ord('d')):   # right
                s.img_idx = (s.img_idx + 1) % len(self.images)
                s.zoom, s.pan_x, s.pan_y = 1.0, 0.0, 0.0
                self.notify(f"→ {self._name()}")
            elif key in (ord('+'), ord('=')):
                s.zoom = min(10.0, s.zoom + 0.2)
            elif key == ord('-'):
                s.zoom = max(0.3, s.zoom - 0.2)

        self.cap.release()
        cv2.destroyAllWindows()

# ─────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────
def main():
    print("="*60)
    print("  MediGest — Gesture Medical Viewer (Fixed)")
    print("="*60)
    try:
        import mediapipe
    except ImportError:
        print("ERROR: pip install mediapipe opencv-python numpy")
        sys.exit(1)

    images = load_images(IMAGE_FOLDER)
    viewer = MediGest(images)
    viewer.run()

if __name__ == "__main__":
    main()
