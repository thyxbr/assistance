"""Webcam photos for the terminal client."""

from __future__ import annotations

import sys

MAX_SIDE = 1568
JPEG_QUALITY = 90
WARMUP_FRAMES = 5  # let auto exposure settle


def capture_jpeg(index: int = 0) -> bytes:
    """One photo from the webcam, as JPEG with its longer side at most 1568 px."""
    import cv2

    backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
    camera = cv2.VideoCapture(index, backend)
    try:
        if not camera.isOpened():
            raise RuntimeError(f"Could not open webcam {index}")
        frame = None
        for _ in range(WARMUP_FRAMES):
            ok, frame = camera.read()
        if frame is None or not ok:
            raise RuntimeError("Webcam returned no image")
    finally:
        camera.release()

    height, width = frame.shape[:2]
    scale = MAX_SIDE / max(height, width)
    if scale < 1:
        frame = cv2.resize(frame, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise RuntimeError("Could not encode the photo")
    return encoded.tobytes()
