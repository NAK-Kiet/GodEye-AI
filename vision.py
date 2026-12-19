"""Drone-only YOLO inference, tracking, and the GODEYE AI camera HUD."""
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import math
import os
from pathlib import Path
import re

import cv2
import numpy as np

try:  # Optional: smooth FreeType text for the HUD. OpenCV remains the fallback.
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - exercised only on minimal installs
    Image = ImageDraw = ImageFont = None


MODEL_SIZE = 480


def model_input_size(model):
    match = re.search(r'(?:^|[-_])(\d{3})(?=[-_.]|$)', str(model))
    return int(match.group(1)) if match else MODEL_SIZE
CONFIDENCE_THRESHOLD = max(0.0, float(os.environ.get("SKYWATCH_DETECTION_THRESHOLD", "0.12")))
DETECTION_FLOOR = max(0.0, float(os.environ.get("SKYWATCH_DETECTION_FLOOR", "0.08")))
NMS_THRESHOLD = 0.50
FUSE_IOU = 0.25
MIN_BOX_PIXELS = 6
BOX_PADDING = 0.03
BOX_GROW = max(1.0, float(os.environ.get("SKYWATCH_BOX_GROW", "1.30")))
# Motion-gated zoom: when the motion detector reports a candidate, run the model again on a
# magnified crop around it. Distant drones gain pixels and become detectable, while the
# whole-frame pass keeps false positives low because crops only exist where something moved.
ROI_ZOOM = os.environ.get("SKYWATCH_ROI_ZOOM", "1") not in {"0", "false", "False", "no"}
ROI_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_ROI_CONFIDENCE", "0.25")))
ROI_MARGIN = max(0.0, float(os.environ.get("SKYWATCH_ROI_MARGIN", "0.90")))
ROI_MIN_PIXELS = max(32, int(os.environ.get("SKYWATCH_ROI_MIN_PIXELS", "48")))
# A drone seen through a zoom crop is small relative to the crop. If the model paints most of
# the crop it has latched onto a person, hand, or background object, which is exactly the
# false-positive mode zooming in creates, so such boxes are dropped.
ROI_MAX_AREA_FRAC = min(1.0, max(0.01, float(os.environ.get("SKYWATCH_ROI_MAX_AREA_FRAC", "0.20"))))
# A close-up drone legitimately fills much of the zoom crop. Allow that only when the model is
# confident and the box still leaves some crop context, so a frame-filling face or wall cannot
# slip through the normal area cap.
ROI_CLOSEUP_AREA_FRAC = min(1.0, max(ROI_MAX_AREA_FRAC,
                                        float(os.environ.get("SKYWATCH_ROI_CLOSEUP_AREA_FRAC",
                                                             "0.85"))))
ROI_CLOSEUP_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_ROI_CLOSEUP_CONFIDENCE",
                                                       "0.45")))
# Horizontal-flip test-time augmentation: run each inference twice and fuse the boxes.
TTA = os.environ.get("SKYWATCH_TTA", "0") not in {"0", "false", "False", "no"}
START_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_START_CONFIDENCE", "0.18")))
STATIC_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_STATIC_CONFIDENCE", "0.60")))
CONFIRM_HITS = max(1, int(os.environ.get("SKYWATCH_CONFIRM_HITS", "2")))
MOTION_DIFF = max(1, int(os.environ.get("SKYWATCH_MOTION_DIFF", "18")))
MOTION_MIN = max(0.0, float(os.environ.get("SKYWATCH_MOTION_MIN", "0.0015")))
CANDIDATE_MAX_AGE = max(.05, float(os.environ.get("SKYWATCH_CANDIDATE_MAX_AGE", "0.80")))
CANDIDATE_REACH = max(1.0, float(os.environ.get("SKYWATCH_CANDIDATE_REACH", "2.0")))
ASSOCIATION_REACH = max(1.0, float(os.environ.get("SKYWATCH_ASSOCIATION_REACH", "2.2")))
DETECTION_POSITION_GAIN = 0.45
DETECTION_SIZE_GAIN = 0.35
VELOCITY_GAIN = 0.18
TRACK_MAX_AGE = max(.20, float(os.environ.get("SKYWATCH_TRACK_MAX_AGE", "1.50")))
LOCK_MAX_AGE = max(TRACK_MAX_AGE, float(os.environ.get("SKYWATCH_LOCK_MAX_AGE", "30.0")))
LOCK_REACQUIRE_AFTER = max(0.0, float(os.environ.get("SKYWATCH_LOCK_REACQUIRE_AFTER", "0.75")))
LOCK_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_LOCK_CONFIDENCE", "0.20")))
LOCK_FLOW_MAX_AGE = max(0.0, float(os.environ.get("SKYWATCH_LOCK_FLOW_MAX_AGE", "2.5")))
LOCK_REACQUIRE_REACH = max(1.0, float(os.environ.get("SKYWATCH_LOCK_REACQUIRE_REACH", "3.0")))
LOCK_SIZE_RATIO = min(1.0, max(0.0, float(os.environ.get("SKYWATCH_LOCK_SIZE_RATIO", "0.30"))))
LOCK_SIZE_MAX_RATIO = max(1.0, float(os.environ.get("SKYWATCH_LOCK_SIZE_MAX_RATIO", "3.0")))
MIN_TRACK_PIXELS = max(MIN_BOX_PIXELS, int(os.environ.get("SKYWATCH_MIN_TRACK_PIXELS", "12")))
MOTION_CONFIRM_HITS = max(2, int(os.environ.get("SKYWATCH_MOTION_CONFIRM_HITS", "3")))
MOTION_ENABLED = os.environ.get("SKYWATCH_MOTION_DETECTOR", "1") not in {"0", "false", "False", "no"}
MOTION_WIDTH, MOTION_HEIGHT = 320, 180
MOTION_AREA_MIN = max(1, int(os.environ.get("SKYWATCH_MOTION_AREA_MIN", "70")))
MOTION_AREA_MAX = max(MOTION_AREA_MIN, int(os.environ.get("SKYWATCH_MOTION_AREA_MAX", "7000")))
MOTION_VAR = max(1, int(os.environ.get("SKYWATCH_MOTION_VAR", "24")))
MOTION_HISTORY = max(10, int(os.environ.get("SKYWATCH_MOTION_HISTORY", "120")))
MOTION_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_MOTION_CONFIDENCE", "0.34")))
MOTION_WARMUP = max(1, int(os.environ.get("SKYWATCH_MOTION_WARMUP", "8")))
MOTION_ASPECT_MIN = max(.05, float(os.environ.get("SKYWATCH_MOTION_ASPECT_MIN", ".20")))
MOTION_ASPECT_MAX = max(MOTION_ASPECT_MIN, float(os.environ.get("SKYWATCH_MOTION_ASPECT_MAX", "5.0")))

# Real-time lock-on / coasting (Kalman-predicted) tuning.
COAST_FRAMES = max(0, int(os.environ.get("SKYWATCH_COAST_FRAMES", "8")))
DETECT_STRIDE = max(1, int(os.environ.get("SKYWATCH_DETECT_STRIDE", "1")))
LOCK_STEAL_CONFIDENCE_MARGIN = max(0.0, float(os.environ.get("SKYWATCH_LOCK_STEAL_MARGIN", "0.12")))
LOCK_MAHALANOBIS = max(1.0, float(os.environ.get("SKYWATCH_LOCK_MAHALANOBIS", "9.0")))
LOCK_STICKINESS = max(0.0, float(os.environ.get("SKYWATCH_LOCK_STICKINESS", "0.85")))

HUD_HEIGHT = 74
GREEN = (70, 220, 90)
# GODEYE AI palette (BGR) shared by the camera HUD.
HUD_CYAN = (190, 214, 85)
HUD_SUCCESS = (94, 197, 34)
HUD_WARNING = (11, 158, 245)
HUD_ERROR = (68, 68, 239)
HUD_PANEL = (24, 16, 10)
HUD_RAISED = (33, 22, 13)
HUD_TEXT = (240, 232, 226)
HUD_MUTED = (184, 163, 148)
HUD_FONT = cv2.FONT_HERSHEY_DUPLEX
# The dashboard uses Inter/Segoe UI for headings and JetBrains Mono/Consolas for
# telemetry. The HUD mirrors that split with locally installed fonts when Pillow can
# load them, and falls back to the original OpenCV vector font otherwise.
HUD_FONT_NAMES = {
    ("sans", False): ("Inter-Regular.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"),
    ("sans", True): ("Inter-Bold.ttf", "seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"),
    ("mono", False): ("JetBrainsMono-Regular.ttf", "CascadiaMono.ttf", "consola.ttf", "DejaVuSansMono.ttf"),
    ("mono", True): ("JetBrainsMono-Bold.ttf", "CascadiaMono-Bold.ttf", "consolab.ttf", "DejaVuSansMono-Bold.ttf"),
}
LABEL = "DRONE"
MOTION_LABEL = "MOTION"
TRACK_WARMUP_FRAMES = max(0, int(os.environ.get("SKYWATCH_TRACK_WARMUP_FRAMES", "8")))
# Temporal verification: a candidate confirmed over several model ticks must also span at
# least this much wall-clock time, so one lucky pair of frames cannot lock a track.
VERIFY_SPAN = max(0.0, float(os.environ.get("SKYWATCH_VERIFY_SPAN", "0.05")))
# Whole-camera motion compensation. Background subtraction and the motion gate compare frames;
# when the camera pans, the whole scene moves and would otherwise look like a drone. Estimating
# and removing the global shift keeps only object motion.
CAMERA_MOTION = os.environ.get("SKYWATCH_CAMERA_MOTION", "1") not in {"0", "false", "False", "no"}
CAMERA_MOTION_MIN_INLIERS = max(4, int(os.environ.get("SKYWATCH_CAMERA_MOTION_MIN_INLIERS", "10")))
CAMERA_MOTION_CELLS = max(1, int(os.environ.get("SKYWATCH_CAMERA_MOTION_CELLS", "3")))
CAMERA_MOTION_MAX = max(0.02, float(os.environ.get("SKYWATCH_CAMERA_MOTION_MAX", "0.25")))
SWARM_HISTORY_BONUS = max(0.0, float(os.environ.get("SKYWATCH_SWARM_HISTORY_BONUS", "0.4")))
# Horizontal field of view used to report an approximate bearing. It is an estimate, not a
# calibrated measurement, so consumers should treat it as a relative direction.
HORIZONTAL_FOV = max(1.0, float(os.environ.get("SKYWATCH_HFOV_DEG", "70")))
# Monocular range is an estimate: it assumes the drone is a known width facing the camera.
# Treat the value as a hint for operators, not a rangefinder measurement.
DRONE_WIDTH_M = max(0.05, float(os.environ.get("SKYWATCH_DRONE_WIDTH_M", "0.35")))
# Defense/operator cue thresholds (heuristic only; tune from measured field runs).
THREAT_MEDIUM = max(0.0, float(os.environ.get("SKYWATCH_THREAT_MEDIUM", "2.2")))
THREAT_HIGH = max(THREAT_MEDIUM, float(os.environ.get("SKYWATCH_THREAT_HIGH", "3.8")))
THREAT_CRITICAL = max(THREAT_HIGH, float(os.environ.get("SKYWATCH_THREAT_CRITICAL", "5.5")))
ALERT_COOLDOWN = max(0.0, float(os.environ.get("SKYWATCH_ALERT_COOLDOWN", "2.0")))


@dataclass(frozen=True)
class Detection:
    box: tuple[int, int, int, int]
    label: str
    confidence: float
    source: str = "model"
    track: int = 0
    locked: bool = False


def _iou(first, second):
    ax1, ay1, aw, ah = first
    bx1, by1, bw, bh = second
    ax2, ay2, bx2, by2 = ax1+aw, ay1+ah, bx1+bw, by1+bh
    overlap = max(0.0, min(ax2, bx2)-max(ax1, bx1))*max(0.0, min(ay2, by2)-max(ay1, by1))
    union = aw*ah+bw*bh-overlap
    return overlap/union if union else 0.0


def _overlap_smaller(first, second):
    ax1, ay1, aw, ah = first
    bx1, by1, bw, bh = second
    overlap = (max(0.0, min(ax1+aw, bx1+bw)-max(ax1, bx1))
               * max(0.0, min(ay1+ah, by1+bh)-max(ay1, by1)))
    smaller = min(aw*ah, bw*bh)
    return overlap/smaller if smaller else 0.0


def _inside(inner, outer):
    center_x = inner[0]+inner[2]/2
    center_y = inner[1]+inner[3]/2
    return (outer[0] <= center_x <= outer[0]+outer[2]
            and outer[1] <= center_y <= outer[1]+outer[3])


def _union(first, second):
    left = min(first[0], second[0])
    top = min(first[1], second[1])
    right = max(first[0]+first[2], second[0]+second[2])
    bottom = max(first[1]+first[3], second[1]+second[3])
    return left, top, right-left, bottom-top


def fuse_boxes(candidates, iou_threshold=FUSE_IOU):
    """Merge overlapping or contained partial detections into one full box."""
    groups = []
    for box, score in sorted(candidates, key=lambda item: item[1], reverse=True):
        for group in groups:
            current = group["box"]
            if (_iou(box, current) >= iou_threshold or _overlap_smaller(box, current) >= .35
                    or _inside(box, current) or _inside(current, box)):
                group["box"] = _union(current, box)
                group["score"] = max(group["score"], score)
                break
        else:
            groups.append({"box": tuple(box), "score": score})
    return [(group["box"], group["score"]) for group in groups]


def grow_box(box, scale=BOX_GROW, width=None, height=None):
    x, y, box_width, box_height = box
    grown_width, grown_height = box_width*scale, box_height*scale
    left = x+box_width/2-grown_width/2
    top = y+box_height/2-grown_height/2
    if width is not None:
        left = max(0.0, min(float(width-1), left))
        grown_width = min(float(width)-left, grown_width)
    if height is not None:
        top = max(0.0, min(float(height-1), top))
        grown_height = min(float(height)-top, grown_height)
    return left, top, grown_width, grown_height


def estimate_camera_shift(previous, current, max_fraction=CAMERA_MOTION_MAX):
    """Estimate whole-camera translation between two grayscale frames.

    Returns ``(dx, dy)`` in current-frame pixels, or ``(0, 0)`` when the scene does not
    supply enough consistent, spread-out background features. Requiring inliers across
    several image regions prevents a single moving object from being mistaken for camera
    motion, which would hide a real drone.
    """
    if previous is None or current is None or previous.shape != current.shape:
        return 0.0, 0.0
    height, width = current.shape[:2]
    small_previous, small_current = previous, current
    if width > 320:
        scale = 320/width
        size = (320, max(32, round(height*scale)))
        small_previous = cv2.resize(previous, size, interpolation=cv2.INTER_AREA)
        small_current = cv2.resize(current, size, interpolation=cv2.INTER_AREA)
    points = cv2.goodFeaturesToTrack(small_previous, maxCorners=120, qualityLevel=.01,
                                     minDistance=8, blockSize=7)
    if points is None or len(points) < CAMERA_MOTION_MIN_INLIERS:
        return 0.0, 0.0
    following, status, _ = cv2.calcOpticalFlowPyrLK(
        small_previous, small_current, points, None, winSize=(21, 21), maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, .01))
    if following is None or status is None:
        return 0.0, 0.0
    good = status.reshape(-1).astype(bool)
    if good.sum() < CAMERA_MOTION_MIN_INLIERS:
        return 0.0, 0.0
    old = points.reshape(-1, 2)[good]
    delta = np.median(following.reshape(-1, 2)[good]-old, axis=0)
    small_height, small_width = small_current.shape[:2]
    if (abs(delta[0]) > small_width*max_fraction
            or abs(delta[1]) > small_height*max_fraction):
        return 0.0, 0.0
    error = np.linalg.norm((following.reshape(-1, 2)[good]-old)-delta, axis=1)
    inliers = error <= 2.0
    if inliers.sum() < CAMERA_MOTION_MIN_INLIERS:
        return 0.0, 0.0
    cells = {(int(np.clip(point[0]/(small_width/3), 0, 2)),
              int(np.clip(point[1]/(small_height/3), 0, 2)))
             for point in old[inliers]}
    if len(cells) < CAMERA_MOTION_CELLS:
        return 0.0, 0.0
    return (float(delta[0]*width/small_width), float(delta[1]*height/small_height))


def appearance_histogram(frame, box):
    """Compact HSV histogram used to keep a locked box on the same drone."""
    height, width = frame.shape[:2]
    x, y, box_width, box_height = (int(round(value)) for value in box)
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(width, x+box_width), min(height, y+box_height)
    if x1-x0 < 4 or y1-y0 < 4:
        return None
    hsv = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    histogram = cv2.calcHist([hsv], [0, 1], None, [12, 8], [0, 180, 0, 256])
    cv2.normalize(histogram, histogram, 0, 1, cv2.NORM_MINMAX)
    return histogram


def histogram_similarity(first, second):
    if first is None or second is None:
        return 0.0
    return max(0.0, float(cv2.compareHist(first, second, cv2.HISTCMP_CORREL)))


def bearing_degrees(box, width, fov=HORIZONTAL_FOV):
    center = box[0]+box[2]/2
    return round((center-width/2)/max(width/2, 1)*fov/2, 1)


def size_fraction(box, width, height):
    return round(box[2]*box[3]/max(width*height, 1), 5)


def estimated_range_m(box, width, drone_width_m=DRONE_WIDTH_M, fov=HORIZONTAL_FOV):
    """Rough distance from apparent width, assuming a known drone width and no lens distortion."""
    focal = width/max(2*math.tan(math.radians(fov)/2), 1e-6)
    return round(focal*drone_width_m/max(box[2], 1), 1)


def assess_threat(report):
    """Heuristic airspace threat cue for operator awareness (not a certified assessment)."""
    confidence = float(report.get("confidence") or 0.0)
    size_frac = float(report.get("size_frac") or 0.0)
    range_m = report.get("range_m")
    closing = float(report.get("closing_rate") or 0.0)
    locked = bool(report.get("locked"))
    score = 0.0
    score += min(1.0, confidence) * 2.0
    score += min(1.0, size_frac * 20.0) * 2.0
    if isinstance(range_m, (int, float)):
        score += max(0.0, min(1.0, (25.0 - float(range_m)) / 25.0)) * 2.5
    if closing > 0.002:
        score += min(1.0, closing / 0.02) * 1.5
    if locked:
        score += 0.75
    level = "LOW"
    if score >= THREAT_CRITICAL:
        level = "CRITICAL"
    elif score >= THREAT_HIGH:
        level = "HIGH"
    elif score >= THREAT_MEDIUM:
        level = "MEDIUM"
    return {"threat_score": round(score, 2), "threat_level": level,
            "approaching": closing > 0.002}


class MotionDetector:
    """Find moving blobs as fallback DRONE candidates when the model misses."""

    def __init__(self, width=MOTION_WIDTH, height=MOTION_HEIGHT):
        self.width, self.height = width, height
        self.background = cv2.createBackgroundSubtractorMOG2(
            history=MOTION_HISTORY, varThreshold=MOTION_VAR, detectShadows=False)
        self.frames = 0
        self.stable_previous = None
        self.camera_shift = (0.0, 0.0)

    def _reset_anchor(self, gray):
        self.background = cv2.createBackgroundSubtractorMOG2(
            history=MOTION_HISTORY, varThreshold=MOTION_VAR, detectShadows=False)
        self.stable_previous = gray
        self.camera_shift = (0.0, 0.0)

    def update(self, frame):
        if not MOTION_ENABLED:
            return []
        small = cv2.resize(frame, (self.width, self.height), interpolation=cv2.INTER_AREA)
        gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        shift = (estimate_camera_shift(self.stable_previous, gray)
                 if CAMERA_MOTION and self.stable_previous is not None else (0.0, 0.0))
        stable = gray
        if shift != (0.0, 0.0):
            if (abs(shift[0]) > self.width*CAMERA_MOTION_MAX
                    or abs(shift[1]) > self.height*CAMERA_MOTION_MAX):
                # The overlap with the anchored view is nearly gone; re-anchor instead of
                # accumulating border padding forever.
                self._reset_anchor(gray)
                shift = (0.0, 0.0)
            else:
                matrix = np.float32([[1, 0, -shift[0]], [0, 1, -shift[1]]])
                stable = cv2.warpAffine(gray, matrix, (self.width, self.height),
                                        flags=cv2.INTER_LINEAR,
                                        borderMode=cv2.BORDER_REPLICATE)
                self.camera_shift = shift
        if stable is not gray:
            self.stable_previous = stable
        else:
            self.stable_previous = gray
            self.camera_shift = (0.0, 0.0)
        mask = self.background.apply(stable)
        if shift != (0.0, 0.0):
            # Warping reveals padded or newly entered pixels at the borders. They are not
            # object motion, so blank a margin proportional to the camera shift.
            margin_x = int(abs(shift[0]))+4
            margin_y = int(abs(shift[1]))+4
            mask[:margin_y, :] = 0
            mask[-margin_y:, :] = 0
            mask[:, :margin_x] = 0
            mask[:, -margin_x:] = 0
        self.frames += 1
        if self.frames <= MOTION_WARMUP:
            return []
        mask = cv2.medianBlur(mask, 5)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        scale_x, scale_y = frame.shape[1]/self.width, frame.shape[0]/self.height
        detections = []
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:2]:
            area = cv2.contourArea(contour)
            if area < MOTION_AREA_MIN or area > MOTION_AREA_MAX:
                continue
            x, y, width, height = cv2.boundingRect(contour)
            aspect = width/max(height, 1)
            if aspect < MOTION_ASPECT_MIN or aspect > MOTION_ASPECT_MAX:
                continue
            # Boxes are found in stabilized coordinates; add the camera shift back so they
            # line up with the frame that is actually being published.
            box = grow_box(((x+shift[0])*scale_x, (y+shift[1])*scale_y,
                            width*scale_x, height*scale_y),
                           BOX_GROW, frame.shape[1], frame.shape[0])
            box = tuple(int(round(value)) for value in box)
            if box[2] < 12 or box[3] < 12:
                continue
            detections.append(Detection(box, MOTION_LABEL, MOTION_CONFIDENCE, "motion"))
        return detections



def letterbox(frame, size):
    height, width = frame.shape[:2]
    scale = min(size / width, size / height)
    resized = cv2.resize(frame, (round(width * scale), round(height * scale)))
    top = (size - resized.shape[0]) // 2
    left = (size - resized.shape[1]) // 2
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[top:top+resized.shape[0], left:left+resized.shape[1]] = resized
    return canvas, scale, left, top


def decode(output, threshold=CONFIDENCE_THRESHOLD):
    """Decode standard YOLOv8/v11 tensors and YOLO26 end-to-end NMS tensors."""
    rows = np.asarray(output)
    while rows.ndim > 2 and rows.shape[0] == 1:
        rows = rows[0]
    if rows.ndim != 2 or rows.shape[1] < 5:
        return []
    if not (rows.shape[1] == 6 and rows.shape[0] <= 300) and rows.shape[0] < rows.shape[1]:
        rows = rows.T
    if rows.shape[0] <= 300 and rows.shape[1] == 6:
        xyxy = True
        boxes, scores = rows[:, :4], rows[:, 4]
    else:
        xyxy = False
        boxes = rows[:, :4]
        scores = rows[:, 4:].max(axis=1)
    keep = scores >= threshold
    boxes, scores = boxes[keep], scores[keep]
    if not len(boxes):
        return []
    if not xyxy:
        centers, sizes = boxes[:, :2], boxes[:, 2:4]
        boxes = np.concatenate((centers-sizes/2, centers+sizes/2), axis=1)
    return [(box.astype(np.float32), float(score), (box[2]-box[0])*(box[3]-box[1]))
            for box, score in zip(boxes, scores)]


class DroneDetector:
    def __init__(self, model, size=None, tiles=None):
        self.net = cv2.dnn.readNetFromONNX(str(model))
        self.output_names = self.net.getUnconnectedOutLayersNames()
        self.size = int(size) if size else model_input_size(model)
        # Optional sliced inference: split the frame into an NxN grid with overlap and run
        # the model on each tile. Small distant drones get many more pixels per inference,
        # which raises recall at a proportional CPU/GPU cost.
        self.tiles = max(0, int(tiles)) if tiles is not None else max(
            0, int(os.environ.get("SKYWATCH_TILES", "0")))

    def _infer(self, frame):
        height, width = frame.shape[:2]
        square, scale, left, top = letterbox(frame, self.size)

        def forward(image):
            self.net.setInput(cv2.dnn.blobFromImage(image, 1/255.0, (self.size, self.size),
                                                    swapRB=True, crop=False))
            return decode(self.net.forward(self.output_names)[0], DETECTION_FLOOR)

        def map_candidates(candidates, mirror=False):
            mapped = []
            for (x1, y1, x2, y2), score, _ in candidates:
                if mirror:
                    x1, x2 = self.size-x2, self.size-x1
                x1 = float(np.clip((x1-left)/scale, 0, width-1))
                y1 = float(np.clip((y1-top)/scale, 0, height-1))
                x2 = float(np.clip((x2-left)/scale, 0, width-1))
                y2 = float(np.clip((y2-top)/scale, 0, height-1))
                box_width, box_height = x2-x1, y2-y1
                if box_width < MIN_BOX_PIXELS or box_height < MIN_BOX_PIXELS:
                    continue
                pad_x, pad_y = box_width*BOX_PADDING, box_height*BOX_PADDING
                mapped.append(([
                    int(max(0, x1-pad_x)), int(max(0, y1-pad_y)),
                    int(min(width-1, x2+pad_x))-int(max(0, x1-pad_x)),
                    int(min(height-1, y2+pad_y))-int(max(0, y1-pad_y)),
                ], score))
            return mapped

        mapped = map_candidates(forward(square))
        # Optional test-time augmentation: a second horizontally mirrored pass recovers
        # drones the model misses in one orientation. It doubles inference cost, so it is
        # opt-in and fused with the normal pass before NMS.
        if TTA:
            mapped += map_candidates(forward(cv2.flip(square, 1)), mirror=True)
        return mapped

    @staticmethod
    def _crops(frame, rois):
        """Expand motion/track candidates into overlapping zoom crops.

        Track ROIs are kept first so active lock-on targets get zoomed inference
        priority, which improves reacquire and box-tightening latency.
        """
        height, width = frame.shape[:2]
        crops = []
        ordered = sorted(list(rois), key=lambda roi: 0 if getattr(roi, "source", None) == "track" else 1)
        for roi in ordered:
            box = roi.box if hasattr(roi, "box") else roi
            source = getattr(roi, "source", None)
            x, y, box_width, box_height = box
            # Track ROIs use a slightly wider margin to cover prediction error.
            margin_scale = ROI_MARGIN * (1.15 if source == "track" else 1.0)
            margin_x, margin_y = box_width*margin_scale, box_height*margin_scale
            x0 = int(max(0, x-margin_x))
            y0 = int(max(0, y-margin_y))
            x1 = int(min(width, x+box_width+margin_x))
            y1 = int(min(height, y+box_height+margin_y))
            if x1-x0 < ROI_MIN_PIXELS or y1-y0 < ROI_MIN_PIXELS:
                continue
            crop = (x0, y0, x1, y1)
            if any(_iou((x0, y0, x1-x0, y1-y0), (c[0], c[1], c[2]-c[0], c[3]-c[1])) > .85
                   for c in crops):
                continue
            crops.append(crop)
        return crops[:4]

    def detect(self, frame, rois=()):
        height, width = frame.shape[:2]
        mapped = []
        if self.tiles >= 2:
            overlap = .15
            for row in range(self.tiles):
                for column in range(self.tiles):
                    x0 = max(0, int((column/self.tiles-overlap)*width))
                    x1 = min(width, int((column+1)/self.tiles*width+overlap*width))
                    y0 = max(0, int((row/self.tiles-overlap)*height))
                    y1 = min(height, int((row+1)/self.tiles*height+overlap*height))
                    if x1-x0 < 16 or y1-y0 < 16:
                        continue
                    for box, score in self._infer(frame[y0:y1, x0:x1]):
                        mapped.append(([box[0]+x0, box[1]+y0, box[2], box[3]], score))
        else:
            mapped = self._infer(frame)
        # Motion-gated zoom passes are only trusted above a higher threshold, so a busy
        # background cannot convert every moving blob into a drone box.
        if ROI_ZOOM and rois:
            for x0, y0, x1, y1 in self._crops(frame, rois):
                crop_area = max(1, (x1-x0)*(y1-y0))
                for box, score in self._infer(frame[y0:y1, x0:x1]):
                    if score < ROI_CONFIDENCE:
                        continue
                    area_ratio = box[2]*box[3]/crop_area
                    if area_ratio > ROI_MAX_AREA_FRAC and not (
                            score >= ROI_CLOSEUP_CONFIDENCE
                            and area_ratio <= ROI_CLOSEUP_AREA_FRAC):
                        continue
                    mapped.append(([box[0]+x0, box[1]+y0, box[2], box[3]], score))
        fused = [item for item in fuse_boxes(mapped) if item[1] >= CONFIDENCE_THRESHOLD]
        if not fused:
            return []
        indices = cv2.dnn.NMSBoxes([list(box) for box, _ in fused],
                                   [score for _, score in fused],
                                   CONFIDENCE_THRESHOLD, NMS_THRESHOLD)
        indices = np.asarray(indices).reshape(-1) if len(indices) else ()
        detections = []
        for index in indices:
            box, score = fused[index]
            grown = grow_box(box, BOX_GROW, width, height)
            detections.append(Detection(
                (round(grown[0]), round(grown[1]), round(grown[2]), round(grown[3])),
                LABEL, float(score)))
        return sorted(detections, key=lambda item: item.confidence, reverse=True)[:20]


@dataclass
class Track:
    box: tuple[float, float, float, float]
    confidence: float
    detected_at: float
    seen_at: float
    source: str = "model"


class BBoxKalmanFilter:
    """Constant-velocity Kalman filter for [cx, cy, w, h, vx, vy, vw, vh]."""

    def __init__(self):
        self.kf = cv2.KalmanFilter(8, 4)
        self.kf.transitionMatrix = np.eye(8, dtype=np.float32)
        for i in range(4):
            self.kf.transitionMatrix[i, i + 4] = 1.0
        self.kf.measurementMatrix = np.zeros((4, 8), dtype=np.float32)
        for i in range(4):
            self.kf.measurementMatrix[i, i] = 1.0
        self.kf.processNoiseCov = np.eye(8, dtype=np.float32) * 1e-2
        self.kf.processNoiseCov[4:, 4:] *= 5.0
        self.kf.measurementNoiseCov = np.eye(4, dtype=np.float32) * 5e-2
        self.kf.errorCovPost = np.eye(8, dtype=np.float32)
        self.initialized = False
        self.last_at = None

    def init(self, box, now):
        cx, cy, w, h = box[0] + box[2] / 2.0, box[1] + box[3] / 2.0, float(box[2]), float(box[3])
        self.kf.statePost = np.array([[cx], [cy], [w], [h], [0.0], [0.0], [0.0], [0.0]], dtype=np.float32)
        self.kf.errorCovPost = np.eye(8, dtype=np.float32)
        self.initialized = True
        self.last_at = now

    def _set_dt(self, dt):
        dt = float(max(0.0, min(dt, 0.5)))
        for i in range(4):
            self.kf.transitionMatrix[i, i + 4] = dt

    def predict(self, now):
        if not self.initialized:
            return None
        dt = 0.033 if self.last_at is None else max(1e-3, min(now - self.last_at, 0.5))
        self._set_dt(dt)
        pred = self.kf.predict()
        self.last_at = now
        return pred.reshape(-1).astype(np.float64)

    def correct(self, box, now, predicted_already=True):
        if not self.initialized:
            self.init(box, now)
            return self.state()
        if not predicted_already:
            dt = 0.033 if self.last_at is None else max(1e-3, min(now - self.last_at, 0.5))
            self._set_dt(dt)
            self.kf.predict()
            self.last_at = now
        cx, cy, w, h = box[0] + box[2] / 2.0, box[1] + box[3] / 2.0, float(box[2]), float(box[3])
        meas = np.array([[cx], [cy], [w], [h]], dtype=np.float32)
        if not np.isfinite(meas).all():
            return self.state()
        est = self.kf.correct(meas)
        return est.reshape(-1).astype(np.float64)

    def state(self):
        if not self.initialized:
            return None
        return self.kf.statePost.reshape(-1).astype(np.float64)

    def covariance(self):
        if not self.initialized:
            return None
        return self.kf.errorCovPost.astype(np.float64)

    def box(self):
        st = self.state()
        if st is None:
            return None
        cx, cy, w, h = st[:4]
        w = max(1.0, float(w))
        h = max(1.0, float(h))
        return (float(cx - w / 2.0), float(cy - h / 2.0), w, h)

    def velocity(self):
        st = self.state()
        if st is None:
            return np.zeros(4, dtype=np.float64)
        return st[4:8].copy()

    def mahalanobis_distance(self, box):
        if not self.initialized:
            return float("inf")
        cx, cy, w, h = box[0] + box[2] / 2.0, box[1] + box[3] / 2.0, float(box[2]), float(box[3])
        z = np.array([cx, cy, w, h], dtype=np.float64)
        st = self.state()
        cov = self.covariance()
        if st is None or cov is None:
            return float("inf")
        h_mat = np.zeros((4, 8), dtype=np.float64)
        for i in range(4):
            h_mat[i, i] = 1.0
        innov = z - h_mat.dot(st)
        s = h_mat.dot(cov).dot(h_mat.T) + np.eye(4, dtype=np.float64) * 4.0
        try:
            s_inv = np.linalg.inv(s)
        except np.linalg.LinAlgError:
            return float("inf")
        d2 = float(innov.T.dot(s_inv).dot(innov))
        return math.sqrt(max(0.0, d2))


class DroneTracker:
    def __init__(self, max_age=TRACK_MAX_AGE, confirm_hits=CONFIRM_HITS,
                 start_confidence=START_CONFIDENCE, static_confidence=STATIC_CONFIDENCE,
                 motion_min=MOTION_MIN, motion_diff=MOTION_DIFF,
                 association_reach=ASSOCIATION_REACH, lock_max_age=LOCK_MAX_AGE,
                 lock_reacquire_after=LOCK_REACQUIRE_AFTER, lock_confidence=LOCK_CONFIDENCE,
                 lock_flow_max_age=LOCK_FLOW_MAX_AGE,
                 lock_reacquire_reach=LOCK_REACQUIRE_REACH, lock_size_ratio=LOCK_SIZE_RATIO,
                 lock_size_max_ratio=LOCK_SIZE_MAX_RATIO, min_track_pixels=MIN_TRACK_PIXELS,
                 motion_confirm_hits=MOTION_CONFIRM_HITS, warmup_frames=TRACK_WARMUP_FRAMES,
                 coast_frames=COAST_FRAMES):
        self.max_age = max_age
        self.lock_max_age = max(max_age, lock_max_age)
        self.lock_reacquire_after = max(0.0, lock_reacquire_after)
        self.lock_confidence = max(0.0, lock_confidence)
        self.lock_flow_max_age = max(self.lock_reacquire_after, lock_flow_max_age)
        self.lock_reacquire_reach = max(1.0, lock_reacquire_reach)
        self.lock_size_ratio = min(1.0, max(0.0, lock_size_ratio))
        self.lock_size_max_ratio = max(1.0, lock_size_max_ratio)
        self.min_track_pixels = max(MIN_BOX_PIXELS, min_track_pixels)
        self.motion_confirm_hits = max(2, motion_confirm_hits)
        self.confirm_hits = max(1, confirm_hits)
        self.warmup_frames = max(0, warmup_frames)
        self.coast_frames = max(0, int(coast_frames))
        self.frames_seen = 0
        self.start_confidence = start_confidence
        self.static_confidence = static_confidence
        self.motion_min = max(0.0, motion_min)
        self.motion_diff = max(1, motion_diff)
        self.association_reach = max(1.0, association_reach)
        self.locked = False
        self.coasting = False
        self.coast_remaining = 0
        self.track = None
        self.position = None
        self.confirmed_size = None
        self.velocity = np.zeros(4, dtype=np.float64)
        self.previous_gray = None
        self.points = None
        self.last_at = None
        self.candidate_first_at = 0.0
        self.camera_previous = None
        self.camera_shift = (0.0, 0.0)
        self._motion_previous = None
        self._motion_current = None
        self._motion_scale = (1.0, 1.0)
        self.kalman = BBoxKalmanFilter()
        self.last_detection_at = 0.0
        self._clear_candidate()

    def _clear_candidate(self):
        self.candidate_box = None
        self.candidate_confidence = 0.0
        self.candidate_hits = 0
        self.candidate_motion = 0
        self.candidate_at = 0.0
        self.candidate_first_at = 0.0

    def _motion(self, box):
        previous, current = self._motion_previous, self._motion_current
        if previous is None or current is None:
            return 0.0
        scale_x, scale_y = self._motion_scale
        shift_x, shift_y = self.camera_shift
        x, y, width, height = box
        x, y = (x-shift_x)*scale_x, (y-shift_y)*scale_y
        width, height = width*scale_x, height*scale_y
        margin_x, margin_y = width*.4, height*.4
        x0 = int(max(0, x-margin_x))
        y0 = int(max(0, y-margin_y))
        x1 = int(min(current.shape[1], x+width+margin_x))
        y1 = int(min(current.shape[0], y+height+margin_y))
        if x1 <= x0 or y1 <= y0:
            return 0.0
        difference = cv2.absdiff(current[y0:y1, x0:x1], previous[y0:y1, x0:x1])
        return float(np.count_nonzero(difference > self.motion_diff))/difference.size

    @staticmethod
    def _near(first, second):
        if _iou(first, second) >= .10:
            return True
        first_x, first_y = first[0]+first[2]/2, first[1]+first[3]/2
        second_x, second_y = second[0]+second[2]/2, second[1]+second[3]/2
        reach = CANDIDATE_REACH*max(first[2], first[3], second[2], second[3])
        return (first_x-second_x)**2+(first_y-second_y)**2 <= reach*reach

    @staticmethod
    def _to_center(box):
        x, y, width, height = box
        return np.array([x+width/2, y+height/2, width, height], dtype=np.float64)

    @staticmethod
    def _to_box(state):
        center_x, center_y, width, height = state
        return center_x-width/2, center_y-height/2, width, height

    def _center_distance(self, predicted, box):
        offset_x = (box[0]+box[2]/2-predicted[0])/max(predicted[2], 1.0)
        offset_y = (box[1]+box[3]/2-predicted[1])/max(predicted[3], 1.0)
        return float(np.hypot(offset_x, offset_y))

    def _size_bounds(self):
        if self.locked and self.confirmed_size is not None:
            floor = (max(self.min_track_pixels, self.confirmed_size[0]*self.lock_size_ratio),
                     max(self.min_track_pixels, self.confirmed_size[1]*self.lock_size_ratio))
            ceiling = (max(floor[0], self.confirmed_size[0]*self.lock_size_max_ratio),
                       max(floor[1], self.confirmed_size[1]*self.lock_size_max_ratio))
            return floor, ceiling
        return ((self.min_track_pixels, self.min_track_pixels),
                (float("inf"), float("inf")))

    def _clamp_size(self, state):
        floor, ceiling = self._size_bounds()
        state[2] = min(max(state[2], floor[0]), ceiling[0])
        state[3] = min(max(state[3], floor[1]), ceiling[1])
        return state

    def predicted_box(self, now):
        if self.position is None:
            return None
        if self.kalman.initialized and self.last_at is not None:
            dt = float(np.clip(now - self.last_at, 0.0, 1.0))
            st = self.kalman.state()
            if st is not None:
                pred = st.copy()
                pred[:4] = pred[:4] + pred[4:8] * dt
                pred[2] = max(1.0, pred[2])
                pred[3] = max(1.0, pred[3])
                box = (pred[0] - pred[2] / 2.0, pred[1] - pred[3] / 2.0, pred[2], pred[3])
                return self._clamp_box(box)
        if self.last_at is None:
            return self._to_box(self.position)
        dt = float(np.clip(now-self.last_at, 0.0, .5))
        return self._clamp_box(self._to_box(self._clamp_size((self.position + self.velocity*dt).copy())))

    def _clamp_box(self, box):
        x, y, w, h = box
        w = max(float(self.min_track_pixels), float(w))
        h = max(float(self.min_track_pixels), float(h))
        # clamp position to reasonable bounds (frame may be larger; keep non-negative origin)
        if not math.isfinite(x) or not math.isfinite(y) or not math.isfinite(w) or not math.isfinite(h):
            return self._to_box(self.position) if self.position is not None else (0.0, 0.0, float(self.min_track_pixels), float(self.min_track_pixels))
        state = self._clamp_size(np.array([x + w / 2.0, y + h / 2.0, w, h], dtype=np.float64))
        return self._to_box(state)

    def _expired(self, now):
        if self.track is None:
            return True
        if self.locked or self.coasting:
            # Coasting is bounded by remaining coast frames and lock_flow_max_age.
            if self.coasting and self.coast_remaining < 0:
                return True
            return (now-self.track.seen_at > self.lock_max_age
                    or now-self.track.detected_at > self.lock_flow_max_age)
        return now-self.track.detected_at > self.max_age

    @staticmethod
    def _features(gray, box):
        x, y, width, height = box
        margin_x, margin_y = width*.15, height*.15
        x0 = int(max(0, x-margin_x))
        y0 = int(max(0, y-margin_y))
        x1 = int(min(gray.shape[1], x+width+margin_x))
        y1 = int(min(gray.shape[0], y+height+margin_y))
        region = gray[y0:y1, x0:x1]
        if region.size == 0:
            return None
        points = cv2.goodFeaturesToTrack(region, maxCorners=30, qualityLevel=.01,
                                         minDistance=3, blockSize=3)
        if points is None:
            return None
        points[:, 0, 0] += x0
        points[:, 0, 1] += y0
        return points

    def _flow(self, current):
        if (self.previous_gray is None or self.points is None or len(self.points) < 4):
            return None
        following, status, _ = cv2.calcOpticalFlowPyrLK(
            self.previous_gray, current, self.points, None,
            winSize=(21, 21), maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, .01))
        if following is None or status is None:
            return None
        good = status.reshape(-1).astype(bool)
        # Forward-backward validation drops flow points that drifted onto a different
        # object, which keeps the locked box on the drone instead of jumping to background.
        backward, backward_status, _ = cv2.calcOpticalFlowPyrLK(
            current, self.previous_gray, following, None,
            winSize=(21, 21), maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, .01))
        if backward is not None and backward_status is not None:
            error = np.linalg.norm(backward.reshape(-1, 2)-self.points.reshape(-1, 2), axis=1)
            good &= backward_status.reshape(-1).astype(bool) & (error < 1.5)
        if good.sum() < 4 or good.sum() < len(self.points)*.4:
            return None
        old_points = self.points.reshape(-1, 2)[good]
        new_points = following.reshape(-1, 2)[good]
        delta = np.median(new_points-old_points, axis=0)
        width, height = self.position[2], self.position[3]
        if abs(delta[0]) > max(24, width*.75) or abs(delta[1]) > max(24, height*.75):
            return None
        self.points = new_points.reshape(-1, 1, 2)
        return delta

    def _associate(self, predicted, detections):
        predicted_box = self._to_box(predicted)
        best, best_score = None, float("-inf")
        primary_score = None
        for detection in detections:
            overlap = _iou(predicted_box, detection.box)
            offset_x = (detection.box[0]+detection.box[2]/2-predicted[0])/max(predicted[2], 1.0)
            offset_y = (detection.box[1]+detection.box[3]/2-predicted[1])/max(predicted[3], 1.0)
            distance = float(np.hypot(offset_x, offset_y))
            maha = self.kalman.mahalanobis_distance(detection.box) if self.kalman.initialized else 0.0
            gate = self.association_reach
            maha_gate = LOCK_MAHALANOBIS if (self.locked or self.coasting) else LOCK_MAHALANOBIS * 1.5
            if overlap < .03 and distance > gate and (not self.kalman.initialized or maha > maha_gate):
                continue
            score = (overlap*2.2
                     + (self.association_reach-min(distance, self.association_reach))
                     + detection.confidence*.6
                     + (.3 if detection.source != "motion" else 0.0)
                     - 0.05*min(maha, 20.0))
            if overlap >= .02 or distance <= gate * 0.75 or (self.kalman.initialized and maha <= maha_gate * 0.75):
                if primary_score is None or score > primary_score:
                    primary_score = score
            if score > best_score:
                best, best_score = detection, score
        # Lock stickiness: when locked/coasting, require a meaningful margin for a
        # competing detection that is not well-aligned with the predicted box.
        if (self.locked or self.coasting) and best is not None:
            best_overlap = _iou(predicted_box, best.box)
            best_distance = self._center_distance(predicted, best.box)
            near_primary = best_overlap >= .05 or best_distance <= gate * 0.8
            if not near_primary:
                conf_margin = max((self.track.confidence if self.track else 0.0) + LOCK_STEAL_CONFIDENCE_MARGIN, self.lock_confidence)
                if best.confidence < conf_margin:
                    near = [d for d in detections if _iou(predicted_box, d.box) >= .02 or self._center_distance(predicted, d.box) <= gate]
                    if near:
                        best = max(near, key=lambda d: (_iou(predicted_box, d.box), -self._center_distance(predicted, d.box), d.confidence))
                    else:
                        return None
        return best

    def _reset(self):
        self.locked = False
        self.track = None
        self.position = None
        self.confirmed_size = None
        self.velocity[:] = 0.0
        self.previous_gray = None
        self.points = None
        self._clear_candidate()

    def _output(self, frame):
        if self.track is None or self.position is None:
            return []
        # Motion-only tracks are an internal aid for continuity; they are never drawn or
        # published. A box appears only once the model confirms a drone.
        if self.track.source == "motion":
            return []
        x, y, width, height = self._to_box(self.position)
        if x+width <= 0 or y+height <= 0 or x >= frame.shape[1] or y >= frame.shape[0]:
            self._reset()
            return []
        x, y = max(0.0, x), max(0.0, y)
        width = min(frame.shape[1]-x, width)
        height = min(frame.shape[0]-y, height)
        if width < MIN_BOX_PIXELS or height < MIN_BOX_PIXELS:
            self._reset()
            return []
        self.track.box = (x, y, width, height)
        label = LABEL if self.track.source != "motion" else MOTION_LABEL
        return [Detection((round(x), round(y), round(width), round(height)),
                          label, self.track.confidence)]

    def update(self, frame, detections, now):
        current = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(current, (MOTION_WIDTH, MOTION_HEIGHT), interpolation=cv2.INTER_AREA)
        shift = (estimate_camera_shift(self.camera_previous, small)
                 if CAMERA_MOTION and self.camera_previous is not None else (0.0, 0.0))
        stable = small
        if shift != (0.0, 0.0):
            if (abs(shift[0]) > MOTION_WIDTH*CAMERA_MOTION_MAX
                    or abs(shift[1]) > MOTION_HEIGHT*CAMERA_MOTION_MAX):
                stable, shift = small, (0.0, 0.0)
            else:
                matrix = np.float32([[1, 0, -shift[0]], [0, 1, -shift[1]]])
                stable = cv2.warpAffine(small, matrix, (MOTION_WIDTH, MOTION_HEIGHT),
                                        flags=cv2.INTER_LINEAR,
                                        borderMode=cv2.BORDER_REPLICATE)
        self.camera_previous = stable
        self.camera_shift = shift
        self._motion_previous = self._motion_current
        self._motion_current = stable
        self._motion_scale = (frame.shape[1]/MOTION_WIDTH, frame.shape[0]/MOTION_HEIGHT)
        dt = 0.0 if self.last_at is None else float(np.clip(now-self.last_at, 0.0, .5))
        self.frames_seen += 1
        if self.position is None:
            best = max(detections, key=lambda item: (item.source != "motion", item.confidence),
                       default=None)
            if best is None:
                self.previous_gray, self.last_at = current, now
                return []
            warmed = self.frames_seen > self.warmup_frames
            moving = best.source == "motion" or (
                warmed and self._motion(best.box) >= self.motion_min)
            required = self.start_confidence if moving else self.static_confidence
            if best.confidence < required:
                self.previous_gray, self.last_at = current, now
                return []
            if (self.candidate_box is not None and now-self.candidate_at <= CANDIDATE_MAX_AGE
                    and self._near(self.candidate_box, best.box)):
                self.candidate_hits += 1
                self.candidate_motion += 1 if moving else -1
                self.candidate_motion = max(0, self.candidate_motion)
            else:
                self.candidate_hits = 1
                self.candidate_motion = 1 if moving else 0
                self.candidate_first_at = now
            self.candidate_box = best.box
            self.candidate_confidence = best.confidence
            self.candidate_at = now
            required_hits = (max(self.confirm_hits, self.motion_confirm_hits)
                             if best.source == "motion" else self.confirm_hits)
            motion_ok = (self.candidate_motion >= self.confirm_hits
                         or best.confidence >= self.static_confidence)
            span_ok = (self.confirm_hits <= 1
                       or now-self.candidate_first_at >= VERIFY_SPAN)
            if (self.candidate_hits < required_hits or not span_ok
                    or (self.confirm_hits > 1 and not motion_ok)):
                self.previous_gray, self.last_at = current, now
                return []
            self._clear_candidate()
            self.position = self._to_center(best.box)
            self.confirmed_size = (float(best.box[2]), float(best.box[3]))
            self.velocity[:] = 0.0
            self.track = Track(tuple(float(value) for value in best.box),
                               best.confidence, now, now, best.source)
            self.locked = best.source != "motion"
            self.coasting = False
            self.coast_remaining = 0
            self.kalman = BBoxKalmanFilter()
            self.kalman.init(best.box, now)
            self.last_detection_at = now if best.source != "motion" else 0.0
            self.points = self._features(current, best.box)
            self.previous_gray, self.last_at = current, now
            return self._output(frame)

        # Kalman predict every frame (constant-velocity [cx,cy,w,h,vx,vy,vw,vh]).
        if not self.kalman.initialized:
            self.kalman.init(self._to_box(self.position), self.last_at or now)
        predicted_state = self.kalman.predict(now)
        if predicted_state is None:
            predicted_state = np.array([self.position[0], self.position[1], self.position[2], self.position[3], 0, 0, 0, 0], dtype=np.float64)
        predicted = self._clamp_size(predicted_state[:4].copy())

        measurement = None
        detected = False
        confidence = self.track.confidence
        match = self._associate(predicted, detections) if detections else None

        # When locked/coasting, a model hit below lock confidence is treated as a miss
        # (transition to coasting) instead of letting confusers steal/drop the lock.
        weak_lock_hit = False
        if match is not None and (self.locked or self.coasting) and match.source != "motion":
            if match.confidence < self.lock_confidence:
                weak_lock_hit = True
                match = None

        if match is not None:
            measurement = self._to_center(match.box)
            measurement[2:4] = np.maximum(measurement[2:4], MIN_BOX_PIXELS)
            detected = True
            confidence = .55*match.confidence + .45*self.track.confidence
            if match.source != "motion":
                self.track.source = "model"
                was_locked = self.locked
                self.locked = True
                self.coasting = False
                self.coast_remaining = 0
                self.last_detection_at = now
                # Only set confirmed_size on initial lock acquisition / reacquire.
                # Do not let a single noisy/tiny detection collapse the size floor.
                if not was_locked or self.confirmed_size is None:
                    self.confirmed_size = (float(match.box[2]), float(match.box[3]))
                else:
                    # Gently adapt confirmed size within bounds to follow real zoom/approach.
                    cw, ch = self.confirmed_size
                    nw, nh = float(match.box[2]), float(match.box[3])
                    floor_w, floor_h = cw * self.lock_size_ratio, ch * self.lock_size_ratio
                    ceil_w, ceil_h = cw * self.lock_size_max_ratio, ch * self.lock_size_max_ratio
                    if floor_w <= nw <= ceil_w and floor_h <= nh <= ceil_h:
                        self.confirmed_size = (0.9 * cw + 0.1 * nw, 0.9 * ch + 0.1 * nh)
        else:
            reacquire = None
            if (self.locked or self.coasting) and detections and now-self.track.detected_at >= self.lock_reacquire_after:
                nearby = [item for item in detections
                          if self._center_distance(predicted, item.box) <= self.lock_reacquire_reach]
                reacquire = max(nearby, key=lambda item: item.confidence, default=None)
            if reacquire is not None and reacquire.confidence >= max(self.start_confidence, self.lock_confidence):
                measurement = self._to_center(reacquire.box)
                measurement[2:4] = np.maximum(measurement[2:4], MIN_BOX_PIXELS)
                detected = True
                confidence = reacquire.confidence
                if reacquire.source != "motion":
                    self.track.source = "model"
                    was_locked = self.locked
                    self.locked = True
                    self.coasting = False
                    self.coast_remaining = 0
                    self.last_detection_at = now
                    if not was_locked or self.confirmed_size is None:
                        self.confirmed_size = (float(reacquire.box[2]), float(reacquire.box[3]))
            else:
                delta = self._flow(current)
                if delta is not None:
                    measurement = predicted.copy()
                    measurement[0:2] = self.position[0:2] + delta
                    measurement[2:4] = predicted[2:4]

        if measurement is not None:
            box = self._to_box(measurement)
            if detected:
                # Model-confirmed measurement: use Kalman correction.
                est = self.kalman.correct(box, now, predicted_already=True)
                if est is not None:
                    self.position = self._clamp_size(est[:4].copy())
                    self.velocity = est[4:8].copy()
                else:
                    self.position = self._clamp_size(measurement)
                self.track.detected_at = now
                self.track.confidence = confidence
                self.points = self._features(current, self._to_box(self.position))
                self.coasting = False
                self.coast_remaining = 0
            else:
                # Optical-flow correction: keep legacy responsive behavior (do not let
                # Kalman size/position lag collapse the box) while still updating velocity.
                residual = measurement - predicted
                self.position = predicted + np.array([residual[0], residual[1], residual[2]*0.25, residual[3]*0.25])
                self.position = self._clamp_size(self.position)
                if dt > 0:
                    self.velocity[0:2] = 0.7 * self.velocity[0:2] + 0.3 * (residual[0:2] / dt)
                    self.velocity[2:4] = 0.8 * self.velocity[2:4]
                # Keep Kalman state aligned with the flow-corrected position.
                st = self.kalman.state()
                if st is not None:
                    st = st.copy()
                    st[:4] = self.position
                    st[4:8] = self.velocity
                    self.kalman.kf.statePost = st.reshape(-1, 1).astype(np.float32)
                if self.points is None or len(self.points) < 4:
                    self.points = self._features(current, self._to_box(self.position))
            self.track.seen_at = now
        else:
            # No model match and no usable flow.
            if (self.locked or self.coasting) and self.coast_frames > 0:
                if not self.coasting:
                    self.coasting = True
                    self.coast_remaining = self.coast_frames
                self.coast_remaining -= 1
                self.position = predicted
                self.velocity = predicted_state[4:8].copy() if predicted_state is not None else self.velocity * 0.9
                # Do not refresh seen_at/detected_at here; prediction-only coast is bounded.
                if self.coast_remaining < 0:
                    self._reset()
                    self.previous_gray, self.last_at = current, now
                    return []
            else:
                self.position = predicted
                self.velocity[0:2] *= .9
                self.velocity[2:4] *= .9

        if self.track is not None:
            self._clamp_size(self.position)
            self.track.box = tuple(self._to_box(self.position))
            self.last_at = now
            self.previous_gray = current
            if not detected and dt > 0:
                floor = self.lock_confidence if (self.locked or self.coasting) else 0.0
                decay = .03 if (self.locked or self.coasting) else .15
                self.track.confidence = max(floor, self.track.confidence-decay*dt)
            # Weak lock hit (below lock confidence) enters coasting state.
            if weak_lock_hit and self.locked and not self.coasting:
                if self.coast_frames > 0:
                    self.coasting = True
                    self.coast_remaining = self.coast_frames
                # coast_frames==0: do not enter coasting; flow/age rules apply.
            if self.coasting and self.coast_remaining < 0:
                self._reset()
                return []
            if self._expired(now):
                self._reset()
                return []
            return self._output(frame)
        self.previous_gray, self.last_at = current, now
        return []

    def state(self, now):
        if self._expired(now):
            return {"visible": False, "confidence": None, "tracking": False, "locked": False,
                    "coasting": False, "source": None}
        if self.track.source == "motion":
            return {"visible": False, "confidence": round(self.track.confidence, 4),
                    "tracking": False, "locked": False, "coasting": False, "source": "motion",
                    "box": [round(value) for value in self.track.box]}
        age = max(0.0, now-self.track.detected_at)
        closing = 0.0
        if self.position is not None:
            # Positive means apparent size growing (potentially approaching).
            closing = float((self.velocity[2]+self.velocity[3]) / max(self.position[2]+self.position[3], 1.0))
        predicted = self.predicted_box(now)
        box = [round(value) for value in self.track.box]
        cx = box[0] + box[2] / 2
        cy = box[1] + box[3] / 2
        vx = float(self.velocity[0]) if self.velocity is not None else 0.0
        vy = float(self.velocity[1]) if self.velocity is not None else 0.0
        return {"visible": True, "confidence": round(self.track.confidence, 4),
                "tracking": self.locked or self.coasting or age > .20,
                "locked": self.locked, "coasting": self.coasting, "source": self.track.source,
                "box": box,
                "predicted_box": [round(value) for value in predicted] if predicted else None,
                "last_seen_age_s": round(age, 2),
                "closing_rate": round(closing, 4),
                "center_px": [round(cx, 2), round(cy, 2)],
                "velocity_px_s": [round(vx * 30.0, 2), round(vy * 30.0, 2)]}


@dataclass
class _SwarmCandidate:
    box: tuple
    confidence: float
    source: str
    hits: int
    first_at: float
    last_at: float
    start_box: tuple


@dataclass
class _SwarmTrack:
    identifier: int
    tracker: DroneTracker
    histogram: object = None


class DroneSwarmTracker:
    """Track several drones at once, each with its own lock, flow, and appearance memory."""

    def __init__(self, **kwargs):
        self.config = dict(kwargs)
        self.confirm_hits = max(1, int(kwargs.get("confirm_hits", CONFIRM_HITS)))
        self.motion_confirm_hits = max(2, int(kwargs.get("motion_confirm_hits",
                                                           MOTION_CONFIRM_HITS)))
        self.static_confidence = kwargs.get("static_confidence", STATIC_CONFIDENCE)
        self.association_reach = max(1.0, kwargs.get("association_reach", ASSOCIATION_REACH))
        self.tracks: list[_SwarmTrack] = []
        self.candidates: list[_SwarmCandidate] = []
        self.next_identifier = 1
        self.frame_size = (1280, 720)

    def _box(self, slot):
        tracker = slot.tracker
        if tracker.position is not None:
            return tracker._to_box(tracker.position)
        if tracker.track is not None:
            return tracker.track.box
        return None

    def _update_candidates(self, detections, now):
        self.candidates = [item for item in self.candidates
                           if now-item.last_at <= CANDIDATE_MAX_AGE]
        for detection in detections:
            matched = next((item for item in self.candidates
                            if DroneTracker._near(item.box, detection.box)), None)
            if matched is None:
                self.candidates.append(_SwarmCandidate(
                    detection.box, detection.confidence, detection.source,
                    1, now, now, detection.box))
            else:
                matched.hits += 1
                matched.box = detection.box
                matched.confidence = max(matched.confidence, detection.confidence)
                matched.last_at = now
                if detection.source != "motion":
                    matched.source = "model"

    def _seed(self, frame, candidate, now):
        config = dict(self.config)
        config["confirm_hits"] = 1
        config["motion_confirm_hits"] = 1
        tracker = DroneTracker(**config)
        box = tuple(float(value) for value in candidate.box)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        stable = cv2.resize(gray, (MOTION_WIDTH, MOTION_HEIGHT), interpolation=cv2.INTER_AREA)
        tracker.position = tracker._to_center(box)
        tracker.confirmed_size = (box[2], box[3])
        tracker.velocity[:] = 0.0
        tracker.track = Track(box, candidate.confidence, now, now,
                              "model" if candidate.source != "motion" else "motion")
        tracker.locked = candidate.source != "motion"
        tracker.points = tracker._features(gray, box)
        tracker.previous_gray = gray
        tracker.last_at = now
        tracker.frames_seen = 1
        tracker.camera_previous = stable
        tracker._motion_previous = stable
        tracker._motion_current = stable
        tracker._motion_scale = (frame.shape[1]/MOTION_WIDTH, frame.shape[0]/MOTION_HEIGHT)
        identifier = self.next_identifier
        self.next_identifier += 1
        return _SwarmTrack(identifier, tracker, appearance_histogram(frame, box))

    def _promote(self, frame, now, outputs):
        ready = []
        for candidate in self.candidates:
            moving = candidate.source == "motion"
            if not moving:
                dx = candidate.box[0]-candidate.start_box[0]
                dy = candidate.box[1]-candidate.start_box[1]
                reach = max(3.0, .25*min(candidate.box[2], candidate.box[3]))
                moving = dx*dx+dy*dy > reach*reach
            required = (max(self.confirm_hits, self.motion_confirm_hits)
                        if candidate.source == "motion" else self.confirm_hits)
            span_ok = (self.confirm_hits <= 1
                       or now-candidate.first_at >= VERIFY_SPAN)
            if candidate.hits < required or not span_ok:
                continue
            if not moving and candidate.confidence < self.static_confidence:
                continue
            # Avoid spawning a duplicate track for a target already being tracked.
            if any(_iou(candidate.box, box) > .20 or _overlap_smaller(candidate.box, box) > .35
                   for box in (self._box(slot) for slot in self.tracks) if box is not None):
                continue
            ready.append(candidate)
        for candidate in ready:
            self.candidates.remove(candidate)
            slot = self._seed(frame, candidate, now)
            self.tracks.append(slot)
            state = slot.tracker.state(now)
            if state["visible"]:
                outputs.append(Detection(tuple(state["box"]), LABEL, state["confidence"],
                                         "model", slot.identifier, bool(state["locked"])))

    def update(self, frame, detections, now):
        self.frame_size = (frame.shape[1], frame.shape[0])
        detections = list(detections)
        histograms = [appearance_histogram(frame, item.box) for item in detections]
        pairs = []
        for track_index, slot in enumerate(self.tracks):
            track_box = self._box(slot)
            if track_box is None:
                continue
            for detection_index, detection in enumerate(detections):
                overlap = _iou(track_box, detection.box)
                offset_x = ((detection.box[0]+detection.box[2]/2)
                            -(track_box[0]+track_box[2]/2))/max(track_box[2], 1.0)
                offset_y = ((detection.box[1]+detection.box[3]/2)
                            -(track_box[1]+track_box[3]/2))/max(track_box[3], 1.0)
                distance = float(np.hypot(offset_x, offset_y))
                if overlap < .03 and distance > self.association_reach:
                    continue
                score = (overlap*2.0
                         + (self.association_reach-min(distance, self.association_reach))
                         + detection.confidence*.5
                         + (.25 if detection.source != "motion" else 0.0)
                         + SWARM_HISTORY_BONUS*histogram_similarity(
                             slot.histogram, histograms[detection_index]))
                pairs.append((score, track_index, detection_index))
        pairs.sort(reverse=True)
        assignment, used = {}, set()
        for _, track_index, detection_index in pairs:
            if track_index in assignment or detection_index in used:
                continue
            assignment[track_index] = detection_index
            used.add(detection_index)
        outputs, survivors = [], []
        for track_index, slot in enumerate(self.tracks):
            detection_index = assignment.get(track_index)
            assigned = [detections[detection_index]] if detection_index is not None else []
            slot.tracker.update(frame, assigned, now)
            if slot.tracker.track is None:
                continue
            if detection_index is not None and histograms[detection_index] is not None:
                slot.histogram = histograms[detection_index]
            survivors.append(slot)
            state = slot.tracker.state(now)
            if state["visible"]:
                outputs.append(Detection(tuple(state["box"]), LABEL, state["confidence"],
                                         "model", slot.identifier, bool(state["locked"])))
        self.tracks = survivors
        unassigned = [detection for index, detection in enumerate(detections)
                      if index not in used]
        model_boxes = [item for item in unassigned if item.source != "motion"]
        unassigned = [item for item in unassigned
                      if item.source != "motion"
                      or not any(_overlap_smaller(item.box, other.box) > .4
                                 for other in model_boxes)]
        self._update_candidates(unassigned, now)
        self._promote(frame, now, outputs)
        return outputs

    def state(self, now):
        width, height = self.frame_size
        reports = []
        for slot in self.tracks:
            state = slot.tracker.state(now)
            if not state["visible"]:
                continue
            box = state.get("box", [0, 0, 0, 0])
            report = {**state, "id": slot.identifier,
                      "bearing_deg": bearing_degrees(box, width),
                      "size_frac": size_fraction(box, width, height),
                      "range_m": estimated_range_m(box, width)}
            report.update(assess_threat(report))
            reports.append(report)
        reports.sort(key=lambda item: (item.get("threat_score", 0.0),
                                       bool(item.get("locked")),
                                       item.get("confidence") or 0.0), reverse=True)
        if reports:
            primary = dict(reports[0])
            primary["visible"] = True
            primary["drones"] = reports
            primary["threat_level"] = primary.get("threat_level")
            primary["threat_score"] = primary.get("threat_score")
            return primary
        return {"visible": False, "confidence": None, "tracking": False, "locked": False,
                "source": None, "drones": [], "threat_level": None, "threat_score": None}


def _hud_font_directories():
    windows = os.environ.get("WINDIR")
    local = os.environ.get("LOCALAPPDATA")
    return [
        *( [Path(windows) / "Fonts"] if windows else [] ),
        *( [Path(local) / "Microsoft" / "Windows" / "Fonts"] if local else [] ),
        Path.home() / ".local" / "share" / "fonts",
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts"),
    ]


@lru_cache(maxsize=16)
def _hud_font_path(family, bold):
    for directory in _hud_font_directories():
        for name in HUD_FONT_NAMES.get((family, bold), ()):
            path = directory / name
            if path.is_file():
                return str(path)
    return None


@lru_cache(maxsize=64)
def _hud_font(size, family, bold):
    if ImageFont is None:
        return None
    path = _hud_font_path(family, bold)
    if not path:
        return None
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return None


def _hud_font_size(scale):
    return max(9, int(round(scale * 32)))


def hud_font_description():
    """Return the loaded HUD typeface family for validation reports."""
    path = _hud_font_path("mono", False)
    return Path(path).stem if path else "FONT_HERSHEY_DUPLEX"


def _hud_text_metrics(text, scale, thickness=1, family="mono", bold=False):
    """Return (width, ascent, descent) for the same font used by _hud_text."""
    size = _hud_font_size(scale)
    font = _hud_font(size, family, bold)
    if font is not None:
        bbox = font.getbbox(text, anchor="ls")
        return (max(1, math.ceil(bbox[2]-bbox[0])),
                max(1, math.ceil(-bbox[1])),
                max(1, math.ceil(bbox[3])))
    (text_width, text_height), baseline = cv2.getTextSize(
        text, HUD_FONT, scale, thickness)
    return text_width, text_height, max(1, baseline)


@lru_cache(maxsize=512)
def _hud_text_image(text, size, family, bold, color):
    font = _hud_font(size, family, bold)
    if font is None:
        return None
    bbox = font.getbbox(text, anchor="ls")
    x0, y0, x1, y1 = bbox
    width = max(1, math.ceil(x1-x0))
    height = max(1, math.ceil(y1-y0))
    pad = 2
    image = Image.new("RGBA", (width + pad*2, height + pad*2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.text((pad-x0, pad-y0), text, font=font,
              fill=(color[2], color[1], color[0], 255), anchor="ls")
    return np.asarray(image), x0, y0, pad


def _hud_text(frame, text, x, baseline, scale, color, thickness=1,
              family="mono", bold=False):
    rendered = _hud_text_image(text, _hud_font_size(scale), family, bold,
                               tuple(color))
    if rendered is None:
        cv2.putText(frame, text, (int(x), int(baseline)), HUD_FONT, scale, color,
                    thickness, cv2.LINE_AA)
        return
    image, x0, y0, pad = rendered
    left = int(round(x)) + x0 - pad
    top = int(round(baseline)) + y0 - pad
    height, width = image.shape[:2]
    first_x, first_y = max(0, left), max(0, top)
    last_x = min(frame.shape[1], left + width)
    last_y = min(frame.shape[0], top + height)
    if last_x <= first_x or last_y <= first_y:
        return
    source = image[first_y-top:last_y-top, first_x-left:last_x-left]
    alpha = source[:, :, 3:4].astype(np.float32) / 255.0
    bgr = source[:, :, 2::-1].astype(np.float32)
    region = frame[first_y:last_y, first_x:last_x].astype(np.float32)
    frame[first_y:last_y, first_x:last_x] = (
        region * (1.0 - alpha) + bgr * alpha).astype(np.uint8)


def _hud_width(text, scale, thickness=1, family="mono", bold=False):
    return _hud_text_metrics(text, scale, thickness, family, bold)[0]


def _stream_status(stream):
    mode = str(stream or "LOCAL").upper()
    if mode in {"SENDING", "ONLINE", "STREAM ONLINE"}:
        return "STREAM ONLINE", HUD_SUCCESS
    if mode in {"CONNECTING", "RECONNECTING"}:
        return "CONNECTING", HUD_WARNING
    if mode == "LOCAL":
        return "LOCAL MODE", HUD_CYAN
    if "FAIL" in mode or "ERROR" in mode:
        return "STREAM ERROR", HUD_ERROR
    return mode, HUD_MUTED


def annotate(frame, detections, fps, stream="LOCAL", ai_ready=True, locked=False):
    """Draw compact GODEYE AI recognition labels and the camera status strip."""
    for detection in detections:
        x, y, box_width, box_height = detection.box
        detection_locked = detection.locked if detection.track else locked
        accent = HUD_SUCCESS if detection_locked else HUD_WARNING
        cv2.rectangle(frame, (x, y), (x+box_width, y+box_height), accent,
                      3 if detection_locked else 2)
        status = "LOCKED" if detection_locked else "VERIFYING"
        identifier = f" #{int(detection.track):02d}" if detection.track else ""
        text = f"{detection.label.upper()}{identifier}  {status}  {detection.confidence:.0%}"
        scale, thickness, padding = .46, 1, 7
        text_width, ascent, descent = _hud_text_metrics(
            text, scale, thickness, "mono", True)
        text_height = ascent + descent
        label_width = text_width + padding*2
        label_height = text_height + padding*2
        label_x = max(0, min(int(x), frame.shape[1]-label_width))
        label_y = int(y)-label_height-3
        if label_y < HUD_HEIGHT+3:
            label_y = min(frame.shape[0]-label_height, int(y)+3)
        cv2.rectangle(frame, (label_x, label_y),
                      (label_x+label_width, label_y+label_height), HUD_PANEL, -1)
        cv2.rectangle(frame, (label_x, label_y),
                      (label_x+label_width, label_y+label_height), accent, 1)
        _hud_text(frame, text, label_x+padding, label_y+padding+ascent,
                  scale, accent, thickness, family="mono", bold=True)
    utc = datetime.now(timezone.utc)
    width = frame.shape[1]
    cv2.rectangle(frame, (0, 0), (width, HUD_HEIGHT), HUD_PANEL, -1)
    cv2.line(frame, (0, HUD_HEIGHT-2), (width, HUD_HEIGHT-2), HUD_CYAN, 1)
    cv2.line(frame, (0, HUD_HEIGHT-1), (width, HUD_HEIGHT-1), HUD_RAISED, 1)

    compact = width < 800
    brand_scale = .78 if width >= 320 else .58
    _hud_text(frame, "GODEYE AI", 16, 31, brand_scale, HUD_CYAN, 2,
              family="sans", bold=True)
    _hud_text(frame, "AI VISION RESEARCH", 17, 55, .41, HUD_MUTED, 1,
              family="mono")

    camera_x = 236 if not compact else 188
    if width >= 520:
        _hud_text(frame, "CAM-01", camera_x, 29, .56, HUD_TEXT, 1,
                  family="mono", bold=True)
        _hud_text(frame, "ONLINE",
                  camera_x+_hud_width("CAM-01", .56, family="mono", bold=True)+12,
                  29, .43, HUD_MUTED, 1, family="mono")
        resolution = f"{width} x {frame.shape[0]}"
        _hud_text(frame, resolution, camera_x, 55, .46, HUD_TEXT, 1,
                  family="mono", bold=True)
        _hud_text(frame, f"{fps:.1f} FPS",
                  camera_x+_hud_width(resolution, .46, family="mono", bold=True)+14,
                  55, .46, HUD_MUTED, 1, family="mono")

    if not compact:
        stream_text, stream_color = _stream_status(stream)
        stream_x = max(width-550, camera_x+230)
        label_scale = .42
        value_x = stream_x + _hud_width("AI VISION", label_scale, family="mono") + 12
        _hud_text(frame, "STREAM", stream_x, 29, label_scale, HUD_MUTED, 1,
                  family="mono")
        _hud_text(frame, stream_text, value_x, 29, .50, stream_color, 1,
                  family="mono", bold=True)
        recognition, recognition_color = (
            ("STANDBY", HUD_MUTED) if ai_ready is None else
            ("ACTIVE", HUD_SUCCESS) if ai_ready else ("STARTING", HUD_WARNING))
        _hud_text(frame, "AI VISION", stream_x, 55, label_scale, HUD_MUTED, 1,
                  family="mono")
        _hud_text(frame, recognition, value_x, 55, .50, recognition_color, 1,
                  family="mono", bold=True)

    if width >= 320:
        time_text = utc.strftime("%H:%M:%S UTC")
        time_x = width-_hud_width(time_text, .58, family="mono", bold=True)-16
        _hud_text(frame, time_text, time_x, 29, .58, HUD_TEXT, 1,
                  family="mono", bold=True)
        date_text = utc.strftime("%Y-%m-%d")
        date_x = width-_hud_width(date_text, .46, family="mono")-16
        _hud_text(frame, date_text, date_x, 55, .46, HUD_MUTED, 1,
                  family="mono")
    return frame
