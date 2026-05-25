"""EyeTrax Web Server - Flask + SocketIO"""

import os
import sys
import argparse
import cv2
import numpy as np
import threading
import time
from pathlib import Path
from io import BytesIO
import base64
from datetime import datetime

from flask import Flask, render_template, jsonify, Response, request
from flask_socketio import SocketIO, emit, join_room, leave_room
from PIL import Image

# Add parent directory to path to import eyetrax
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from eyetrax import GazeEstimator
from eyetrax.calibration import (
    run_9_point_calibration,
    run_5_point_calibration,
    run_dense_grid_calibration,
    run_lissajous_calibration,
)
from eyetrax.filters import (
    KalmanSmoother,
    KalmanEMASmoother,
    KDESmoother,
    NoSmoother,
)
from eyetrax.utils.video import open_camera
from config import get_config

# Initialize Flask app
config = get_config(os.getenv("FLASK_ENV", "development"))
app = Flask(__name__, template_folder="templates", static_folder="static")
app.config.from_object(config)
socketio = SocketIO(app, cors_allowed_origins="*", ping_timeout=60, ping_interval=25)


# Global state
class GazeServer:
    def __init__(self):
        self.is_running = False
        self.is_calibrating = False
        self.gaze_estimator = None
        self.camera = None
        self.thread = None

        self.latest_gaze = {"x": 0, "y": 0, "confidence": 0, "blink": False}
        self.latest_frame = None
        self.frame_count = 0
        self.fps = 0
        self.last_fps_time = time.time()

        # Settings
        self.camera_index = config.CAMERA_INDEX
        self.calibration_method = config.CALIBRATION_METHOD
        self.gaze_filter = config.GAZE_FILTER
        self.ema_alpha = config.EMA_ALPHA
        self.min_confidence = config.MIN_CONFIDENCE

    def init_gaze_estimator(self):
        """Initialize GazeEstimator"""
        try:
            self.gaze_estimator = GazeEstimator()
            print("[Server] GazeEstimator initialized successfully")
            return True
        except Exception as e:
            print(f"[Server] Error initializing GazeEstimator: {e}")
            return False

    def setup_filter(self):
        """Setup gaze smoothing filter"""
        if self.gaze_filter == "kalman":
            from eyetrax.filters import make_kalman

            self.gaze_estimator.filter = KalmanSmoother(make_kalman())
        elif self.gaze_filter == "kalman_ema":
            from eyetrax.filters import make_kalman

            self.gaze_estimator.filter = KalmanEMASmoother(
                make_kalman(), self.ema_alpha
            )
        elif self.gaze_filter == "kde":
            self.gaze_estimator.filter = KDESmoother(confidence=self.min_confidence)
        else:
            self.gaze_estimator.filter = NoSmoother()
        print(f"[Server] Filter set to: {self.gaze_filter}")

    def calibrate(self):
        """Run calibration"""
        try:
            self.is_calibrating = True
            socketio.emit(
                "calibration_started",
                {"method": self.calibration_method, "camera_index": self.camera_index},
            )

            print(
                f"[Server] Starting calibration: {self.calibration_method} (camera_index={self.camera_index})"
            )

            if self.calibration_method == "9p":
                run_9_point_calibration(
                    self.gaze_estimator, camera_index=self.camera_index
                )
            elif self.calibration_method == "5p":
                run_5_point_calibration(
                    self.gaze_estimator, camera_index=self.camera_index
                )
            elif self.calibration_method == "dense":
                run_dense_grid_calibration(
                    self.gaze_estimator, camera_index=self.camera_index, rows=5, cols=5
                )
            elif self.calibration_method == "lissajous":
                run_lissajous_calibration(
                    self.gaze_estimator, camera_index=self.camera_index
                )

            self.is_calibrating = False
            socketio.emit("calibration_completed")
            print("[Server] Calibration completed")
            return True

        except Exception as e:
            print(f"[Server] Calibration error: {e}")
            self.is_calibrating = False
            socketio.emit(
                "calibration_error",
                {
                    "error": str(e),
                    "camera_index": self.camera_index,
                    "method": self.calibration_method,
                },
            )
            return False

    def start(self):
        """Start gaze tracking"""
        if self.is_running:
            return

        print("[Server] Starting gaze tracking...")

        # Initialize estimator
        if not self.init_gaze_estimator():
            socketio.emit("error", {"message": "Failed to initialize GazeEstimator"})
            return

        # Setup filter
        self.setup_filter()

        # Calibrate
        if not self.calibrate():
            self.is_running = False
            return

        # Start tracking thread
        self.is_running = True
        self.thread = threading.Thread(target=self._tracking_loop, daemon=True)
        self.thread.start()

        socketio.emit("tracking_started")
        print("[Server] Tracking started")

    def stop(self):
        """Stop gaze tracking"""
        self.is_running = False
        if self.camera:
            self.camera.release()
            self.camera = None
        print("[Server] Tracking stopped")
        socketio.emit("tracking_stopped")

    def _tracking_loop(self):
        """Main tracking loop"""
        print(f"[Server] Opening camera index {self.camera_index}...")
        try:
            self.camera = open_camera(self.camera_index)
        except Exception as e:
            msg = f"Cannot open camera index {self.camera_index}: {e}"
            print(f"[Server] Error: {msg}")
            socketio.emit("error", {"message": msg, "camera_index": self.camera_index})
            socketio.emit("tracking_stopped")
            self.is_running = False
            return

        print(f"[Server] Camera opened (index: {self.camera_index})")

        # Get screen size
        from eyetrax.utils.screen import get_screen_size

        screen_width, screen_height = get_screen_size()

        try:
            while self.is_running:
                ret, frame = self.camera.read()
                if not ret:
                    msg = f"Camera read failed at index {self.camera_index}"
                    print(f"[Server] {msg}")
                    socketio.emit(
                        "error", {"message": msg, "camera_index": self.camera_index}
                    )
                    break

                # Extract features
                features, blink = self.gaze_estimator.extract_features(frame)

                if features is not None and not blink:
                    # Predict gaze
                    gaze_x, gaze_y = self.gaze_estimator.predict([features])[0]

                    # Clamp to screen bounds
                    gaze_x = max(0, min(screen_width, gaze_x))
                    gaze_y = max(0, min(screen_height, gaze_y))

                    # Use detector-derived confidence instead of a hard-coded value.
                    confidence = float(getattr(self.gaze_estimator, "last_confidence", 1.0))

                    self.latest_gaze = {
                        "x": float(gaze_x),
                        "y": float(gaze_y),
                        "confidence": float(confidence),
                        "blink": False,
                    }
                else:
                    self.latest_gaze["confidence"] = 0.0
                    self.latest_gaze["blink"] = True

                # Draw gaze point on frame for display
                if features is not None:
                    # Normalize gaze to frame coordinates for visualization
                    h, w = frame.shape[:2]
                    frame_gaze_x = int((self.latest_gaze["x"] / screen_width) * w)
                    frame_gaze_y = int((self.latest_gaze["y"] / screen_height) * h)

                    # Draw circle at gaze point
                    cv2.circle(frame, (frame_gaze_x, frame_gaze_y), 30, (0, 255, 0), 2)
                    cv2.circle(frame, (frame_gaze_x, frame_gaze_y), 5, (0, 255, 0), -1)

                # Store frame for MJPEG streaming
                self.latest_frame = frame

                # Update FPS
                self.frame_count += 1
                current_time = time.time()
                if current_time - self.last_fps_time >= 1.0:
                    self.fps = self.frame_count
                    self.frame_count = 0
                    self.last_fps_time = current_time

                # Emit gaze data to all connected clients
                socketio.emit("gaze_update", self.latest_gaze)

                # Small delay to prevent maxing out CPU
                time.sleep(1 / config.FRAME_RATE)

        except Exception as e:
            print(f"[Server] Tracking loop error: {e}")
        finally:
            if self.camera:
                self.camera.release()
                self.camera = None
            self.is_running = False

    def get_frame_jpg(self):
        """Get current frame as JPEG bytes"""
        if self.latest_frame is None:
            # Return blank frame if not tracking
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
        else:
            frame = self.latest_frame

        # Resize if needed
        frame = cv2.resize(frame, (config.VIDEO_WIDTH, config.VIDEO_HEIGHT))

        # Add FPS text
        cv2.putText(
            frame,
            f"FPS: {self.fps}",
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 0),
            2,
        )

        # Add status
        status = "TRACKING" if self.is_running else "STOPPED"
        status_color = (0, 255, 0) if self.is_running else (0, 0, 255)
        cv2.putText(
            frame, status, (10, 470), cv2.FONT_HERSHEY_SIMPLEX, 0.7, status_color, 2
        )

        # Encode to JPEG
        _, jpg = cv2.imencode(".jpg", frame)
        return jpg.tobytes()


# Initialize global gaze server
gaze_server = GazeServer()


# ======================
# Flask Routes
# ======================


@app.route("/")
def index():
    """Serve main page"""
    return render_template("index.html")


@app.route("/video_feed")
def video_feed():
    """MJPEG video stream"""

    def generate():
        while True:
            frame_jpg = gaze_server.get_frame_jpg()
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: "
                + str(len(frame_jpg)).encode()
                + b"\r\n\r\n"
                + frame_jpg
                + b"\r\n"
            )
            time.sleep(1 / config.FRAME_RATE)

    return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/api/status")
def api_status():
    """Get server status"""
    return jsonify(
        {
            "is_running": gaze_server.is_running,
            "is_calibrating": gaze_server.is_calibrating,
            "fps": gaze_server.fps,
            "latest_gaze": gaze_server.latest_gaze,
            "settings": {
                "camera_index": gaze_server.camera_index,
                "calibration_method": gaze_server.calibration_method,
                "gaze_filter": gaze_server.gaze_filter,
                "ema_alpha": gaze_server.ema_alpha,
            },
        }
    )


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    """Get/Set server settings"""
    if request.method == "POST":
        data = request.get_json()

        if "gaze_filter" in data:
            gaze_server.gaze_filter = data["gaze_filter"]
        if "ema_alpha" in data:
            gaze_server.ema_alpha = data["ema_alpha"]
        if "min_confidence" in data:
            gaze_server.min_confidence = data["min_confidence"]
        if "camera_index" in data:
            gaze_server.camera_index = int(data["camera_index"])
        if "calibration_method" in data:
            gaze_server.calibration_method = data["calibration_method"]

        return jsonify({"success": True})
    else:
        return jsonify(
            {
                "camera_index": gaze_server.camera_index,
                "calibration_method": gaze_server.calibration_method,
                "gaze_filter": gaze_server.gaze_filter,
                "ema_alpha": gaze_server.ema_alpha,
                "min_confidence": gaze_server.min_confidence,
            }
        )


# ======================
# SocketIO Events
# ======================


@socketio.on("connect")
def handle_connect():
    """Handle client connection"""
    print(f"[SocketIO] Client connected")
    emit("connected", {"data": "Connected to EyeTrax server"})


@socketio.on("disconnect")
def handle_disconnect():
    """Handle client disconnection"""
    print(f"[SocketIO] Client disconnected")


@socketio.on("start_tracking")
def handle_start_tracking(data=None):
    """Start eye tracking"""
    print(f"[SocketIO] start_tracking received with data: {data}")
    if isinstance(data, dict):
        if "camera_index" in data:
            gaze_server.camera_index = int(data["camera_index"])
        if "gaze_filter" in data:
            gaze_server.gaze_filter = data["gaze_filter"]
        if "ema_alpha" in data:
            gaze_server.ema_alpha = float(data["ema_alpha"])
        if "calibration_method" in data:
            gaze_server.calibration_method = data["calibration_method"]

        print(
            f"[SocketIO] start_tracking config: camera={gaze_server.camera_index}, "
            f"filter={gaze_server.gaze_filter}, ema_alpha={gaze_server.ema_alpha}, "
            f"calibration={gaze_server.calibration_method}"
        )

    gaze_server.start()


@socketio.on("stop_tracking")
def handle_stop_tracking():
    """Stop eye tracking"""
    gaze_server.stop()


@socketio.on("calibrate")
def handle_calibrate(data):
    """Run calibration"""
    method = data.get("method", "9p")
    gaze_server.calibration_method = method
    gaze_server.calibrate()


@socketio.on("set_filter")
def handle_set_filter(data):
    """Set gaze filter"""
    filter_name = data.get("filter", "none")
    gaze_server.gaze_filter = filter_name

    if gaze_server.gaze_estimator:
        gaze_server.setup_filter()

    socketio.emit("filter_changed", {"filter": filter_name})


@socketio.on("set_ema_alpha")
def handle_set_ema_alpha(data):
    """Set EMA alpha"""
    alpha = data.get("alpha", 0.5)
    gaze_server.ema_alpha = alpha

    if gaze_server.gaze_estimator and gaze_server.gaze_filter == "kalman_ema":
        gaze_server.setup_filter()

    socketio.emit("ema_alpha_changed", {"alpha": alpha})


# ======================
# Error Handlers
# ======================


@app.errorhandler(404)
def not_found(error):
    return jsonify({"error": "Not found"}), 404


@app.errorhandler(500)
def internal_error(error):
    return jsonify({"error": "Internal server error"}), 500


# ======================
# Main
# ======================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EyeTrax Web Server")
    parser.add_argument(
        "--camera",
        type=int,
        default=None,
        help="Camera index to use (e.g. 0 for default, 1 for external webcam)",
    )
    args = parser.parse_args()

    if args.camera is not None:
        gaze_server.camera_index = args.camera

    print("=" * 50)
    print("EyeTrax Web Server")
    print("=" * 50)
    print(f"Host: {config.HOST}")
    print(f"Port: {config.PORT}")
    print(f"Camera: {gaze_server.camera_index}")
    print(f"Calibration: {config.CALIBRATION_METHOD}")
    print(f"Filter: {config.GAZE_FILTER}")
    print("=" * 50)

    socketio.run(
        app,
        host=config.HOST,
        port=config.PORT,
        debug=config.DEBUG,
        allow_unsafe_werkzeug=True,
    )
