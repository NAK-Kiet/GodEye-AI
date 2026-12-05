"""Drone-only YOLO inference, tracking, and the SkyWatch camera HUD."""
from dataclasses import dataclass
from datetime import datetime, timezone
import os
import re

import cv2
import numpy as np


MODEL_SIZE = 480


def model_input_size(model):
    match = re.search(r'(?:^|[-_])(\d{3})(?=[-_.]|$)', str(model))
    return int(match.group(1)) if match else MODEL_SIZE
CONFIDENCE_THRESHOLD = max(0.0, float(os.environ.get("SKYWATCH_DETECTION_THRESHOLD", "0.15")))
DETECTION_FLOOR = max(0.0, float(os.environ.get("SKYWATCH_DETECTION_FLOOR", "0.10")))
NMS_THRESHOLD = 0.50
FUSE_IOU = 0.25
MIN_BOX_PIXELS = 6
BOX_PADDING = 0.03
BOX_GROW = max(1.0, float(os.environ.get("SKYWATCH_BOX_GROW", "1.30")))
# Motion-gated zoom: when the motion detector reports a candidate, run the model again on a
# magnified crop around it. Distant drones gain pixels and become detectable, while the
# whole-frame pass keeps false positives low because crops only exist where something moved.
ROI_ZOOM = os.environ.get("SKYWATCH_ROI_ZOOM", "1") not in {"0", "false", "False", "no"}
ROI_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_ROI_CONFIDENCE", "0.40")))
ROI_MARGIN = max(0.0, float(os.environ.get("SKYWATCH_ROI_MARGIN", "0.75")))
ROI_MIN_PIXELS = max(32, int(os.environ.get("SKYWATCH_ROI_MIN_PIXELS", "48")))
# A drone seen through a zoom crop is small relative to the crop. If the model paints most of
# the crop it has latched onto a person, hand, or background object, which is exactly the
# false-positive mode zooming in creates, so such boxes are dropped.
ROI_MAX_AREA_FRAC = min(1.0, max(0.01, float(os.environ.get("SKYWATCH_ROI_MAX_AREA_FRAC", "0.20"))))
# Horizontal-flip test-time augmentation: run each inference twice and fuse the boxes.
TTA = os.environ.get("SKYWATCH_TTA", "0") not in {"0", "false", "False", "no"}
START_CONFIDENCE = max(0.0, float(os.environ.get("SKYWATCH_START_CONFIDENCE", "0.20")))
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
HUD_HEIGHT = 64
GREEN = (70, 220, 90)
LABEL = "DRONE"
MOTION_LABEL = "MOTION"
TRACK_WARMUP_FRAMES = max(0, int(os.environ.get("SKYWATCH_TRACK_WARMUP_FRAMES", "8")))


@dataclass(frozen=True)
class Detection:
    box: tuple[int, int, int, int]
    label: str
    confidence: float
    source: str = "model"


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


class MotionDetector:
    """Find moving blobs as fallback DRONE candidates when the model misses."""

    def __init__(self, width=MOTION_WIDTH, height=MOTION_HEIGHT):
        self.width, self.height = width, height
        self.background = cv2.createBackgroundSubtractorMOG2(
            history=MOTION_HISTORY, varThreshold=MOTION_VAR, detectShadows=False)
        self.frames = 0

    def update(self, frame):
        if not MOTION_ENABLED:
            return []
        small = cv2.resize(frame, (self.width, self.height), interpolation=cv2.INTER_AREA)
        gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        mask = self.background.apply(gray)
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
            box = grow_box((x*scale_x, y*scale_y, width*scale_x, height*scale_y),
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
        """Expand motion candidates into overlapping zoom crops, biggest first."""
        height, width = frame.shape[:2]
        crops = []
        for roi in rois:
            box = roi.box if hasattr(roi, "box") else roi
            x, y, box_width, box_height = box
            margin_x, margin_y = box_width*ROI_MARGIN, box_height*ROI_MARGIN
            x0 = int(max(0, x-margin_x))
            y0 = int(max(0, y-margin_y))
            x1 = int(min(width, x+box_width+margin_x))
            y1 = int(min(height, y+box_height+margin_y))
            if x1-x0 < ROI_MIN_PIXELS or y1-y0 < ROI_MIN_PIXELS:
                continue
            if any(_iou((x0, y0, x1-x0, y1-y0), (crop[0], crop[1], crop[2]-crop[0], crop[3]-crop[1])) > .8
                   for crop in crops):
                continue
            crops.append((x0, y0, x1, y1))
        return crops[:2]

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
                    if box[2]*box[3] > ROI_MAX_AREA_FRAC*crop_area:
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


class DroneTracker:
    def __init__(self, max_age=TRACK_MAX_AGE, confirm_hits=CONFIRM_HITS,
                 start_confidence=START_CONFIDENCE, static_confidence=STATIC_CONFIDENCE,
                 motion_min=MOTION_MIN, motion_diff=MOTION_DIFF,
                 association_reach=ASSOCIATION_REACH, lock_max_age=LOCK_MAX_AGE,
                 lock_reacquire_after=LOCK_REACQUIRE_AFTER, lock_confidence=LOCK_CONFIDENCE,
                 lock_flow_max_age=LOCK_FLOW_MAX_AGE,
                 lock_reacquire_reach=LOCK_REACQUIRE_REACH, lock_size_ratio=LOCK_SIZE_RATIO,
                 lock_size_max_ratio=LOCK_SIZE_MAX_RATIO, min_track_pixels=MIN_TRACK_PIXELS,
                 motion_confirm_hits=MOTION_CONFIRM_HITS, warmup_frames=TRACK_WARMUP_FRAMES):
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
        self.frames_seen = 0
        self.start_confidence = start_confidence
        self.static_confidence = static_confidence
        self.motion_min = max(0.0, motion_min)
        self.motion_diff = max(1, motion_diff)
        self.association_reach = max(1.0, association_reach)
        self.locked = False
        self.track = None
        self.position = None
        self.confirmed_size = None
        self.velocity = np.zeros(4, dtype=np.float64)
        self.previous_gray = None
        self.points = None
        self.last_at = None
        self._clear_candidate()

    def _clear_candidate(self):
        self.candidate_box = None
        self.candidate_confidence = 0.0
        self.candidate_hits = 0
        self.candidate_motion = 0
        self.candidate_at = 0.0

    def _motion(self, current, box):
        if self.previous_gray is None or current.shape != self.previous_gray.shape:
            return 0.0
        x, y, width, height = box
        margin_x, margin_y = width*.4, height*.4
        x0 = int(max(0, x-margin_x))
        y0 = int(max(0, y-margin_y))
        x1 = int(min(current.shape[1], x+width+margin_x))
        y1 = int(min(current.shape[0], y+height+margin_y))
        if x1 <= x0 or y1 <= y0:
            return 0.0
        difference = cv2.absdiff(current[y0:y1, x0:x1], self.previous_gray[y0:y1, x0:x1])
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

    def _expired(self, now):
        if self.track is None:
            return True
        if self.locked:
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
        for detection in detections:
            overlap = _iou(predicted_box, detection.box)
            offset_x = (detection.box[0]+detection.box[2]/2-predicted[0])/max(predicted[2], 1.0)
            offset_y = (detection.box[1]+detection.box[3]/2-predicted[1])/max(predicted[3], 1.0)
            distance = float(np.hypot(offset_x, offset_y))
            if overlap < .03 and distance > self.association_reach:
                continue
            score = (overlap*2.0+(self.association_reach-min(distance, self.association_reach))
                     + detection.confidence*.5 + (.25 if detection.source != "motion" else 0.0))
            if score > best_score:
                best, best_score = detection, score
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
                warmed and self._motion(current, best.box) >= self.motion_min)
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
            self.candidate_box = best.box
            self.candidate_confidence = best.confidence
            self.candidate_at = now
            required_hits = (max(self.confirm_hits, self.motion_confirm_hits)
                             if best.source == "motion" else self.confirm_hits)
            motion_ok = (self.candidate_motion >= self.confirm_hits
                         or best.confidence >= self.static_confidence)
            if (self.candidate_hits < required_hits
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
            self.points = self._features(current, best.box)
            self.previous_gray, self.last_at = current, now
            return self._output(frame)
        predicted = self._clamp_size(self.position+self.velocity*dt)
        measurement, detected, size_gain = None, False, 0.0
        confidence = self.track.confidence
        match = self._associate(predicted, detections) if detections else None
        if match is not None:
            measurement = self._to_center(match.box)
            measurement[2:4] = np.maximum(measurement[2:4], MIN_BOX_PIXELS)
            detected = True
            size_gain = DETECTION_SIZE_GAIN if match.source != "motion" else 0.0
            confidence = .55*match.confidence+.45*self.track.confidence
            if match.source != "motion":
                self.track.source = "model"
                if not self.locked and match.confidence >= self.lock_confidence:
                    self.locked = True
                    self.confirmed_size = (float(match.box[2]), float(match.box[3]))
        else:
            reacquire = None
            if (self.locked and detections
                    and now-self.track.detected_at >= self.lock_reacquire_after):
                nearby = [item for item in detections
                          if self._center_distance(predicted, item.box)
                          <= self.lock_reacquire_reach]
                reacquire = max(nearby, key=lambda item: item.confidence, default=None)
            if reacquire is not None and reacquire.confidence >= self.start_confidence:
                measurement = self._to_center(reacquire.box)
                measurement[2:4] = np.maximum(measurement[2:4], MIN_BOX_PIXELS)
                detected = True
                size_gain = DETECTION_SIZE_GAIN if reacquire.source != "motion" else 0.0
                confidence = reacquire.confidence
                if reacquire.source != "motion":
                    self.track.source = "model"
                    if not self.locked and reacquire.confidence >= self.lock_confidence:
                        self.locked = True
                        self.confirmed_size = (float(reacquire.box[2]), float(reacquire.box[3]))
            else:
                delta = self._flow(current)
                if delta is not None:
                    measurement = predicted.copy()
                    measurement[0:2] = self.position[0:2]+delta
        if measurement is not None:
            residual = measurement-predicted
            position_gain = DETECTION_POSITION_GAIN if detected else 1.0
            self.position = predicted+np.array([
                residual[0]*position_gain, residual[1]*position_gain,
                residual[2]*size_gain, residual[3]*size_gain])
            if dt > 0:
                self.velocity += VELOCITY_GAIN*residual/dt
                self.velocity[0:2] = np.clip(self.velocity[0:2], -1800, 1800)
                self.velocity[2:4] = np.clip(self.velocity[2:4], -900, 900)
            if detected:
                self.track.detected_at = now
                self.track.confidence = confidence
                self.points = self._features(current, self._to_box(self.position))
            elif self.points is None or len(self.points) < 4:
                self.points = self._features(current, self._to_box(self.position))
            self.track.seen_at = now
        else:
            self.position = predicted
            self.velocity[0:2] *= .9
            self.velocity[2:4] *= .9
        self._clamp_size(self.position)
        self.track.box = tuple(self._to_box(self.position))
        self.last_at = now
        self.previous_gray = current
        if not detected and dt > 0:
            floor = self.lock_confidence if self.locked else 0.0
            decay = .05 if self.locked else .15
            self.track.confidence = max(floor, self.track.confidence-decay*dt)
        if self._expired(now):
            self._reset()
            return []
        return self._output(frame)

    def state(self, now):
        if self._expired(now):
            return {"visible": False, "confidence": None, "tracking": False, "locked": False,
                    "source": None}
        if self.track.source == "motion":
            return {"visible": False, "confidence": round(self.track.confidence, 4),
                    "tracking": False, "locked": False, "source": "motion",
                    "box": [round(value) for value in self.track.box]}
        return {"visible": True, "confidence": round(self.track.confidence, 4),
                "tracking": self.locked or now-self.track.detected_at > .20,
                "locked": self.locked, "source": self.track.source,
                "box": [round(value) for value in self.track.box]}


def annotate(frame, detections, fps, stream="LOCAL", ai_ready=True, locked=False):
    accent = GREEN
    font = cv2.FONT_HERSHEY_SIMPLEX
    for detection in detections:
        x, y, width, height = detection.box
        cv2.rectangle(frame, (x, y), (x+width, y+height), accent, 5 if locked else 3)
        marker = "  [+] LOCKED" if locked else "  [+]"
        text = f"{detection.label}{marker}  {detection.confidence:.0%}"
        text_width, _ = cv2.getTextSize(text, font, .72, 2)[0]
        label_x = max(0, min(x, frame.shape[1]-text_width-18))
        label_y = min(frame.shape[0]-31, max(HUD_HEIGHT+1, y-31))
        cv2.rectangle(frame, (label_x, label_y),
                      (label_x+text_width+18, label_y+31), (20, 29, 39), -1)
        cv2.putText(frame, text, (label_x+9, label_y+22),
                    font, .72, accent, 2, cv2.LINE_AA)
    utc = datetime.now(timezone.utc)
    width = frame.shape[1]
    cv2.rectangle(frame, (0, 0), (width, HUD_HEIGHT), (18, 28, 39), -1)
    cv2.line(frame, (0, HUD_HEIGHT), (width, HUD_HEIGHT), accent, 2)
    detection = "DRONE DETECTION" if ai_ready else "DRONE MODEL STARTING"
    primary = (240, 246, 250)
    secondary = (203, 220, 232)
    cv2.putText(frame, "LIVE WEBCAM", (18, 30), font, .95, accent, 2, cv2.LINE_AA)
    cv2.putText(frame, "SKYWATCH AI" if ai_ready is None else detection,
                (19, 53), font, .59, secondary, 2, cv2.LINE_AA)
    fps_text = f"{fps:.1f} FPS"
    fps_width = cv2.getTextSize(fps_text, font, .86, 2)[0][0]
    stream_text = f"RTSP {stream}"
    stream_width = cv2.getTextSize(stream_text, font, .62, 2)[0][0]
    cv2.putText(frame, fps_text, ((width-fps_width)//2, 29), font, .86, primary, 2, cv2.LINE_AA)
    cv2.putText(frame, stream_text, ((width-stream_width)//2, 53), font, .62, secondary, 2, cv2.LINE_AA)
    for timestamp, baseline, scale in ((utc.strftime("%H:%M:%S UTC"), 29, .76),
                                       (utc.strftime("%Y-%m-%d"), 51, .55)):
        time_width = cv2.getTextSize(timestamp, font, scale, 2)[0][0]
        cv2.putText(frame, timestamp, (width-time_width-17, baseline), font, scale, primary, 2, cv2.LINE_AA)
    return frame
