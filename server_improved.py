"""
Enhanced Server with Error Handling & Logging
Improved version of server.py with:
- Structured logging
- Face loss detection
- Better error recovery
- Session management
"""

import argparse
import os
import sys
import cv2
import numpy as np
import threading
import time
import logging
from pathlib import Path
from io import BytesIO
import base64
from datetime import datetime

from flask import Flask, render_template, jsonify, Response, request
from flask_socketio import SocketIO, emit, join_room, leave_room
from PIL import Image

# Add parent directory to path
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
from logging_config import setup_logging, log_event

# Setup logging
logger = setup_logging(
    log_level=logging.INFO,
    log_file='logs/eyetrax.log'
)

# Initialize Flask app
config = get_config(os.getenv("FLASK_ENV", "development"))
app = Flask(__name__, template_folder="templates", static_folder="static")
app.config.from_object(config)
socketio = SocketIO(app, cors_allowed_origins="*", ping_timeout=60, ping_interval=25)

# Global state
class GazeServer:
    """Enhanced GazeServer with error handling and monitoring"""
    
    def __init__(self, session_id):
        self.session_id = session_id
        self.is_running = False
        self.is_calibrating = False
        self.gaze_estimator = None
        self.camera = None
        self.thread = None
        
        # Gaze data
        self.latest_gaze = {"x": 0, "y": 0, "confidence": 0, "blink": False}
        self.latest_frame = None
        self.frame_count = 0
        self.fps = 0
        self.last_fps_time = time.time()
        
        # Error tracking
        self.consecutive_face_losses = 0
        self.max_consecutive_failures = 30  # 1 second at 30 FPS
        self.face_lost = False
        self.last_error = None
        
        # Settings
        self.camera_index = config.CAMERA_INDEX
        self.calibration_method = config.CALIBRATION_METHOD
        self.gaze_filter = config.GAZE_FILTER
        self.ema_alpha = config.EMA_ALPHA
        self.min_confidence = config.MIN_CONFIDENCE
        
        # Head gesture tracking
        self.prev_head_pose = {'yaw': 0.0, 'pitch': 0.0, 'roll': 0.0}
        self.head_gesture_threshold = 0.15  # radians (~8.6 degrees)
        self.head_gesture_cooldown = 300  # ms between gestures
        self.last_gesture_time = 0
        
        logger.info(f"[{session_id}] GazeServer initialized")
    
    def init_gaze_estimator(self):
        """Initialize GazeEstimator with error handling"""
        try:
            logger.info(f"[{self.session_id}] Initializing GazeEstimator...")
            self.gaze_estimator = GazeEstimator()
            log_event(logger, 'gaze_estimator_initialized', session_id=self.session_id)
            return True
        except Exception as e:
            error_msg = f"Error initializing GazeEstimator: {str(e)}"
            logger.error(error_msg)
            self.last_error = error_msg
            socketio.server.emit('error', {"message": error_msg}, room=self.session_id, namespace='/')
            return False
    
    def setup_filter(self):
        """Setup gaze smoothing filter"""
        try:
            logger.info(f"[{self.session_id}] Setting up filter: {self.gaze_filter}")
            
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
            
            log_event(logger, 'filter_configured', 
                     session_id=self.session_id, filter=self.gaze_filter)
        except Exception as e:
            logger.error(f"[{self.session_id}] Filter setup error: {str(e)}")
            raise
    
    def calibrate(self):
        """Run calibration with error handling"""
        try:
            self.is_calibrating = True
            socketio.server.emit('calibration_started', {
                'method': self.calibration_method,
                'camera_index': self.camera_index
            }, room=self.session_id, namespace='/')
            
            logger.info(f"[{self.session_id}] Starting calibration: {self.calibration_method}")
            
            # Run appropriate calibration method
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
            socketio.server.emit('calibration_completed', room=self.session_id, namespace='/')
            log_event(logger, 'calibration_completed', 
                     session_id=self.session_id, method=self.calibration_method)
            return True
            
        except Exception as e:
            logger.error(f"[{self.session_id}] Calibration error: {str(e)}")
            self.is_calibrating = False
            self.last_error = f"Calibration failed: {str(e)}"
            
            socketio.server.emit('calibration_error', {
                'error': str(e),
                'camera_index': self.camera_index,
                'method': self.calibration_method,
            }, room=self.session_id, namespace='/')
            return False
    
    def start(self):
        """Start gaze tracking"""
        if self.is_running:
            logger.warning(f"[{self.session_id}] Tracking already running")
            return
        
        logger.info(f"[{self.session_id}] Starting gaze tracking...")
        
        # Initialize estimator
        if not self.init_gaze_estimator():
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
        
        socketio.server.emit('tracking_started', room=self.session_id, namespace='/')
        log_event(logger, 'tracking_started', session_id=self.session_id)
    
    def stop(self):
        """Stop gaze tracking"""
        self.is_running = False
        if self.camera:
            self.camera.release()
            self.camera = None
        
        logger.info(f"[{self.session_id}] Tracking stopped")
        socketio.server.emit('tracking_stopped', room=self.session_id, namespace='/')
        log_event(logger, 'tracking_stopped', session_id=self.session_id)
    
    def _tracking_loop(self):
        """Main tracking loop with face loss detection"""
        logger.info(f"[{self.session_id}] Opening camera {self.camera_index}...")
        
        try:
            self.camera = open_camera(self.camera_index)
        except Exception as e:
            msg = f"Cannot open camera {self.camera_index}: {str(e)}"
            logger.error(f"[{self.session_id}] {msg}")
            socketio.server.emit('error', {"message": msg, "camera_index": self.camera_index}, 
                 room=self.session_id, namespace='/')
            socketio.server.emit('tracking_stopped', room=self.session_id, namespace='/')
            self.is_running = False
            return
        
        logger.info(f"[{self.session_id}] Camera opened successfully")
        
        # Get screen size
        from eyetrax.utils.screen import get_screen_size
        screen_width, screen_height = get_screen_size()
        
        try:
            while self.is_running:
                ret, frame = self.camera.read()
                if not ret:
                    logger.error(f"[{self.session_id}] Camera read failed")
                    socketio.server.emit('error', {
                        "message": "Camera read failed",
                        "camera_index": self.camera_index
                    }, room=self.session_id, namespace='/')
                    break
                
                # Extract features
                try:
                    features, blink = self.gaze_estimator.extract_features(frame)
                except Exception as e:
                    logger.warning(f"[{self.session_id}] Feature extraction error: {str(e)}")
                    features = None
                    blink = False
                
                # **FACE LOSS DETECTION** 🔴 NEW FEATURE
                if features is None:
                    self.consecutive_face_losses += 1
                    
                    if self.consecutive_face_losses > self.max_consecutive_failures:
                        if not self.face_lost:
                            self.face_lost = True
                            logger.warning(f"[{self.session_id}] Face lost!")
                            socketio.server.emit('face_lost', {
                                'duration': self.consecutive_face_losses / 30,
                                'message': 'Face not detected. Move closer to camera.'
                            }, room=self.session_id, namespace='/')
                else:
                    # Face detected - reset counter
                    if self.consecutive_face_losses > 0:
                        logger.info(f"[{self.session_id}] Face re-detected")
                        socketio.server.emit('face_restored', room=self.session_id, namespace='/')
                    
                    self.consecutive_face_losses = 0
                    self.face_lost = False
                
                # Process gaze if face detected and not blinking
                if features is not None and not blink:
                    try:
                        gaze_x, gaze_y = self.gaze_estimator.predict([features])[0]
                        
                        # Clamp to screen bounds
                        gaze_x = max(0, min(screen_width, gaze_x))
                        gaze_y = max(0, min(screen_height, gaze_y))
                        
                        confidence = float(getattr(self.gaze_estimator, "last_confidence", 1.0))
                        
                        self.latest_gaze = {
                            "x": float(gaze_x),
                            "y": float(gaze_y),
                            "confidence": float(confidence),
                            "blink": False,
                        }
                        
                        # **HEAD GESTURE DETECTION** 🎯 NEW
                        try:
                            head_pose = self.gaze_estimator.get_head_pose()
                            current_time_ms = int(time.time() * 1000)
                            
                            # Check if enough time has passed since last gesture
                            if current_time_ms - self.last_gesture_time > self.head_gesture_cooldown:
                                # Detect head tilts
                                yaw_diff = abs(head_pose['yaw'] - self.prev_head_pose['yaw'])
                                pitch_diff = abs(head_pose['pitch'] - self.prev_head_pose['pitch'])
                                roll_diff = abs(head_pose['roll'] - self.prev_head_pose['roll'])
                                
                                # Yaw (left-right tilt)
                                if yaw_diff > self.head_gesture_threshold:
                                    if head_pose['yaw'] > self.prev_head_pose['yaw']:
                                        gesture = 'scroll_right'
                                    else:
                                        gesture = 'scroll_left'
                                    
                                    socketio.server.emit('head_gesture', {
                                        'gesture': gesture,
                                        'intensity': float(min(yaw_diff, 0.5)),  # Cap at 0.5
                                        'head_pose': head_pose
                                    }, room=self.session_id, namespace='/')
                                    self.last_gesture_time = current_time_ms
                                    log_event(logger, 'head_gesture_detected',
                                             session_id=self.session_id, gesture=gesture)
                                
                                # Pitch (up-down tilt)
                                elif pitch_diff > self.head_gesture_threshold:
                                    if head_pose['pitch'] > self.prev_head_pose['pitch']:
                                        gesture = 'scroll_down'
                                    else:
                                        gesture = 'scroll_up'
                                    
                                    socketio.server.emit('head_gesture', {
                                        'gesture': gesture,
                                        'intensity': float(min(pitch_diff, 0.5)),
                                        'head_pose': head_pose
                                    }, room=self.session_id, namespace='/')
                                    self.last_gesture_time = current_time_ms
                                    log_event(logger, 'head_gesture_detected',
                                             session_id=self.session_id, gesture=gesture)
                            
                            self.prev_head_pose = head_pose
                        except Exception as e:
                            logger.debug(f"[{self.session_id}] Head gesture detection error: {str(e)}")
                        
                    except Exception as e:
                        logger.error(f"[{self.session_id}] Prediction error: {str(e)}")
                        self.latest_gaze["blink"] = True
                else:
                    self.latest_gaze["confidence"] = 0.0
                    self.latest_gaze["blink"] = True
                
                # Draw visualization
                if features is not None:
                    h, w = frame.shape[:2]
                    frame_gaze_x = int((self.latest_gaze["x"] / screen_width) * w)
                    frame_gaze_y = int((self.latest_gaze["y"] / screen_height) * h)
                    
                    cv2.circle(frame, (frame_gaze_x, frame_gaze_y), 30, (0, 255, 0), 2)
                    cv2.circle(frame, (frame_gaze_x, frame_gaze_y), 5, (0, 255, 0), -1)
                
                self.latest_frame = frame
                
                # Update FPS
                self.frame_count += 1
                current_time = time.time()
                if current_time - self.last_fps_time >= 1.0:
                    self.fps = self.frame_count
                    self.frame_count = 0
                    self.last_fps_time = current_time
                
                # Store gaze data (use socketio.server.emit for thread safety)
                if self.session_id in sessions:
                    try:
                        # Emit to specific room/session
                        socketio.server.emit('gaze_update', self.latest_gaze, 
                                            room=self.session_id, namespace='/')
                    except Exception as emit_e:
                        logger.debug(f"Could not emit gaze data: {str(emit_e)}")
                
                # Frame rate control
                time.sleep(1 / config.FRAME_RATE)
        
        except Exception as e:
            logger.error(f"[{self.session_id}] Tracking loop error: {str(e)}", exc_info=True)
            self.last_error = str(e)
            try:
                # Use socketio.server.emit for thread safety
                socketio.server.emit('error', {"message": f"Tracking error: {str(e)}"}, 
                                    room=self.session_id, namespace='/')
            except Exception as emit_e:
                logger.debug(f"Could not emit error: {str(emit_e)}")
        
        finally:
            if self.camera:
                self.camera.release()
                self.camera = None
            self.is_running = False
            logger.info(f"[{self.session_id}] Tracking loop ended")

    def get_frame_jpg(self):
        """Get current frame as JPEG bytes"""
        if self.latest_frame is None:
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
        else:
            frame = self.latest_frame
        
        frame = cv2.resize(frame, (config.VIDEO_WIDTH, config.VIDEO_HEIGHT))
        
        # Add FPS
        cv2.putText(frame, f"FPS: {self.fps}", (10, 30),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        
        # Add status
        status = "TRACKING" if self.is_running else "STOPPED"
        status_color = (0, 255, 0) if self.is_running else (0, 0, 255)
        cv2.putText(frame, status, (10, 470),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, status_color, 2)
        
        # Add face loss indicator
        if self.face_lost:
            cv2.putText(frame, "FACE LOST", (320, 50),
                       cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)
        
        _, jpg = cv2.imencode('.jpg', frame)
        return jpg.tobytes()


# Global session manager
sessions = {}

@socketio.on('connect')
def on_connect(*args):
    """Handle new client connection"""
    session_id = request.sid
    sessions[session_id] = GazeServer(session_id)
    logger.info(f"Client connected: {session_id}")
    emit('connected', {'session_id': session_id})


@socketio.on('disconnect')
def on_disconnect(*args):
    """Handle client disconnection"""
    session_id = request.sid
    if session_id in sessions:
        server = sessions[session_id]
        if server.is_running:
            server.stop()
        del sessions[session_id]
    logger.info(f"Client disconnected: {session_id}")


@socketio.on('start_tracking')
def on_start_tracking(data=None):
    """Start tracking for this session"""
    session_id = request.sid
    if session_id in sessions:
        sessions[session_id].start()


@socketio.on('stop_tracking')
def on_stop_tracking(data=None):
    """Stop tracking for this session"""
    session_id = request.sid
    if session_id in sessions:
        sessions[session_id].stop()


@socketio.on('update_settings')
def on_update_settings(data):
    """Update server settings"""
    session_id = request.sid
    if session_id in sessions:
        server = sessions[session_id]
        server.gaze_filter = data.get('filter', server.gaze_filter)
        server.ema_alpha = data.get('ema_alpha', server.ema_alpha)
        log_event(logger, 'settings_updated', 
                 session_id=session_id, **data)


# HTTP Routes
@app.route('/')
def index():
    """Main control panel"""
    return render_template('index.html')


@app.route('/video_feed')
def video_feed():
    """MJPEG video stream"""
    # Get session_id BEFORE creating generator (outside streaming context)
    session_id = request.args.get('session_id', list(sessions.keys())[0] if sessions else None)
    if not session_id or session_id not in sessions:
        return Response("No session", status=400)
    
    server = sessions[session_id]
    
    def generate():
        """Generator function - called in streaming context"""
        
        while True:
            try:
                frame_data = server.get_frame_jpg()
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n'
                       b'Content-Length: ' + str(len(frame_data)).encode() + b'\r\n\r\n' +
                       frame_data + b'\r\n')
            except Exception as e:
                logger.error(f"Video feed error: {str(e)}")
                break
    
    try:
        return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame')
    except Exception as e:
        logger.error(f"Video feed initialization error: {str(e)}")
        return Response(f"Error: {str(e)}", status=500)


@app.route('/api/status')
def api_status():
    """Get server status"""
    if not sessions:
        return jsonify({'error': 'No active sessions'}), 404
    
    session_id = list(sessions.keys())[0]
    server = sessions[session_id]
    
    return jsonify({
        'is_running': server.is_running,
        'is_calibrating': server.is_calibrating,
        'fps': server.fps,
        'face_lost': server.face_lost,
        'last_error': server.last_error
    })


@app.route('/api/gaze')
def api_gaze():
    """Get latest gaze data"""
    if not sessions:
        return jsonify({'error': 'No active sessions'}), 404
    
    session_id = list(sessions.keys())[0]
    server = sessions[session_id]
    
    return jsonify(server.latest_gaze)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="EyeTrax Web Server (Improved)")
    parser.add_argument(
        "--camera",
        type=int,
        default=None,
        help="Camera index to use (e.g. 0 for default, 1 for external webcam)",
    )
    args = parser.parse_args()

    if args.camera is not None:
        config.CAMERA_INDEX = args.camera
        logger.info("[startup] Camera override from CLI: %s", args.camera)

    log_event(logger, 'server_started', port=config.PORT, host=config.HOST)
    socketio.run(app, host=config.HOST, port=config.PORT, debug=config.DEBUG)
