"""Drone-only YOLO inference, tracking, and the SkyWatch camera HUD."""
from dataclasses import dataclass, replace
from datetime import datetime, timezone

import cv2
import numpy as np


MODEL_SIZE = 480
CONFIDENCE_THRESHOLD = 0.35
NMS_THRESHOLD = 0.50
MIN_BOX_PIXELS = 6
BOX_PADDING = 0.03
TRACK_MAX_AGE = 0.80
TRACK_SMOOTHING = 0.68
HUD_HEIGHT = 64
GREEN = (70, 220, 90)
LABEL = "DRONE"


@dataclass(frozen=True)
class Detection:
    box: tuple[int, int, int, int]
    label: str
    confidence: float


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
    def __init__(self, model, size=MODEL_SIZE):
        self.net = cv2.dnn.readNetFromONNX(str(model))
        self.output_names = self.net.getUnconnectedOutLayersNames()
        self.size = size

    def detect(self, frame):
        height, width = frame.shape[:2]
        square, scale, left, top = letterbox(frame, self.size)
        self.net.setInput(cv2.dnn.blobFromImage(square, 1/255.0, (self.size, self.size),
                                                swapRB=True, crop=False))
        output = self.net.forward(self.output_names)[0]
        candidates = decode(output)
        boxes, scores = [], []
        for (x1, y1, x2, y2), score, _ in candidates:
            x1 = float(np.clip((x1-left)/scale, 0, width-1))
            y1 = float(np.clip((y1-top)/scale, 0, height-1))
            x2 = float(np.clip((x2-left)/scale, 0, width-1))
            y2 = float(np.clip((y2-top)/scale, 0, height-1))
            box_width, box_height = x2-x1, y2-y1
            if box_width < MIN_BOX_PIXELS or box_height < MIN_BOX_PIXELS:
                continue
            pad_x, pad_y = box_width*BOX_PADDING, box_height*BOX_PADDING
            box = [int(max(0, x1-pad_x)), int(max(0, y1-pad_y)),
                   int(min(width-1, x2+pad_x))-int(max(0, x1-pad_x)),
                   int(min(height-1, y2+pad_y))-int(max(0, y1-pad_y))]
            boxes.append(box)
            scores.append(score)
        if not boxes:
            return []
        indices = cv2.dnn.NMSBoxes(boxes, scores, CONFIDENCE_THRESHOLD, NMS_THRESHOLD)
        indices = np.asarray(indices).reshape(-1) if len(indices) else ()
        return sorted((Detection(tuple(boxes[index]), LABEL, float(scores[index]))
                       for index in indices), key=lambda item: item.confidence, reverse=True)[:20]


@dataclass
class Track:
    box: tuple[float, float, float, float]
    confidence: float
    detected_at: float
    seen_at: float


class DroneTracker:
    def __init__(self, max_age=TRACK_MAX_AGE):
        self.max_age = max_age
        self.track = None
        self.previous_gray = None
        self.points = None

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

    @staticmethod
    def _iou(first, second):
        ax1, ay1, aw, ah = first
        bx1, by1, bw, bh = second
        ax2, ay2, bx2, by2 = ax1+aw, ay1+ah, bx1+bw, by1+bh
        overlap = max(0.0, min(ax2, bx2)-max(ax1, bx1))*max(0.0, min(ay2, by2)-max(ay1, by1))
        union = aw*ah+bw*bh-overlap
        return overlap/union if union else 0.0

    def _flow(self, current):
        if (self.previous_gray is None or self.points is None or len(self.points) < 4
                or self.track is None):
            return None
        following, status, _ = cv2.calcOpticalFlowPyrLK(
            self.previous_gray, current, self.points, None,
            winSize=(21, 21), maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, .01))
        if following is None or status is None:
            return None
        good = status.reshape(-1).astype(bool)
        if good.sum() < 4 or good.sum() < len(self.points)*.4:
            return None
        old_points = self.points.reshape(-1, 2)[good]
        new_points = following.reshape(-1, 2)[good]
        delta = np.median(new_points-old_points, axis=0)
        x, y, width, height = self.track.box
        if abs(delta[0]) > max(24, width*.75) or abs(delta[1]) > max(24, height*.75):
            return None
        self.points = new_points.reshape(-1, 1, 2)
        return x+float(delta[0]), y+float(delta[1]), width, height

    def _visible(self, now):
        if self.track is None:
            return False
        if now-self.track.detected_at > self.max_age:
            self.track = None
            self.points = None
            return False
        return True

    def update(self, frame, detections, now):
        current = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        best = max(detections, key=lambda item: item.confidence, default=None)
        if best is not None:
            detected = tuple(float(value) for value in best.box)
            if self.track and self._iou(self.track.box, detected) >= .10:
                detected = tuple(old+(new-old)*TRACK_SMOOTHING
                                 for old, new in zip(self.track.box, detected))
            self.track = Track(detected, best.confidence, now, now)
            self.points = self._features(current, detected)
        elif self.track is not None:
            moved = self._flow(current)
            if moved is not None:
                self.track = replace(self.track, box=moved, seen_at=now)
            if self.points is None:
                self.points = self._features(current, self.track.box)
        self.previous_gray = current
        if not self._visible(now) or self.track is None:
            return []
        x, y, width, height = self.track.box
        if x+width <= 0 or y+height <= 0 or x >= frame.shape[1] or y >= frame.shape[0]:
            self.track = None
            self.points = None
            return []
        x, y = max(0, x), max(0, y)
        width = min(frame.shape[1]-x, width)
        height = min(frame.shape[0]-y, height)
        if width <= 0 or height <= 0:
            return []
        return [Detection((round(x), round(y), round(width), round(height)),
                          LABEL, self.track.confidence)]

    def state(self, now):
        if not self._visible(now) or self.track is None:
            return {"visible": False, "confidence": None, "tracking": False}
        return {"visible": True, "confidence": round(self.track.confidence, 4),
                "tracking": now-self.track.detected_at > .20}


def annotate(frame, detections, fps, stream="LOCAL", ai_ready=True):
    accent = GREEN
    font = cv2.FONT_HERSHEY_SIMPLEX
    for detection in detections:
        x, y, width, height = detection.box
        cv2.rectangle(frame, (x, y), (x+width, y+height), accent, 3)
        text = f"{detection.label}  {detection.confidence:.0%}"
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
