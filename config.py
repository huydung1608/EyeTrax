"""Configuration for EyeTrax Web Server"""

import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    """Base configuration"""
    DEBUG = False
    TESTING = False
    
    # Flask-SocketIO
    SOCKETIO_CORS_ALLOWED_ORIGINS = "*"
    SOCKETIO_ASYNC_MODE = "threading"
    
    # EyeTrax Settings
    CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "1"))
    CALIBRATION_METHOD = os.getenv("CALIBRATION_METHOD", "9p")
    GAZE_FILTER = os.getenv("GAZE_FILTER", "kalman_ema")
    EMA_ALPHA = float(os.getenv("EMA_ALPHA", "0.5"))
    
    # Server
    HOST = os.getenv("HOST", "127.0.0.1")
    PORT = int(os.getenv("PORT", "5000"))
    
    # Video streaming
    FRAME_RATE = int(os.getenv("FRAME_RATE", "30"))
    VIDEO_WIDTH = int(os.getenv("VIDEO_WIDTH", "640"))
    VIDEO_HEIGHT = int(os.getenv("VIDEO_HEIGHT", "480"))
    
    # Gaze smoothing
    MIN_CONFIDENCE = float(os.getenv("MIN_CONFIDENCE", "0.5"))
    

class DevelopmentConfig(Config):
    """Development configuration"""
    DEBUG = True
    TESTING = False


class TestingConfig(Config):
    """Testing configuration"""
    DEBUG = True
    TESTING = True
    SOCKETIO_CORS_ALLOWED_ORIGINS = "*"


class ProductionConfig(Config):
    """Production configuration"""
    DEBUG = False
    TESTING = False


config = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}


def get_config(env=None):
    """Get configuration object"""
    if env is None:
        env = os.getenv("FLASK_ENV", "development")
    return config.get(env, config["default"])
