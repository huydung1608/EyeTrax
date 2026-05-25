"""
Logging Configuration for EyeTrax Web Server
Structured JSON logging for better monitoring and debugging
"""

import logging
import logging.handlers
import json
from datetime import datetime
import os


class JSONFormatter(logging.Formatter):
    """Custom JSON formatter for structured logging"""
    
    def format(self, record):
        log_data = {
            'timestamp': datetime.utcnow().isoformat(),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
            'module': record.module,
            'function': record.funcName,
            'line': record.lineno,
        }
        
        # Add extra fields if provided
        if hasattr(record, 'user_id'):
            log_data['user_id'] = record.user_id
        if hasattr(record, 'session_id'):
            log_data['session_id'] = record.session_id
        if hasattr(record, 'event'):
            log_data['event'] = record.event
        if hasattr(record, 'metadata'):
            log_data['metadata'] = record.metadata
            
        # Add exception info if available
        if record.exc_info:
            log_data['exception'] = self.formatException(record.exc_info)
        
        return json.dumps(log_data)


def setup_logging(log_level=logging.INFO, log_file='logs/eyetrax.log'):
    """
    Setup logging configuration
    
    Args:
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        log_file: Path to log file
    """
    
    # Create logs directory if it doesn't exist
    log_dir = os.path.dirname(log_file)
    if log_dir and not os.path.exists(log_dir):
        os.makedirs(log_dir)
    
    # Get root logger
    logger = logging.getLogger()
    logger.setLevel(log_level)
    
    # Remove existing handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    
    # 1. File Handler - JSON format (for production)
    file_handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=10*1024*1024,  # 10 MB
        backupCount=5
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(JSONFormatter())
    logger.addHandler(file_handler)
    
    # 2. Console Handler - Simple format (for development)
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    
    if os.getenv('FLASK_ENV') == 'development':
        # Simple format for development
        console_formatter = logging.Formatter(
            '[%(levelname)s] %(asctime)s - %(name)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
    else:
        # JSON format for production
        console_formatter = JSONFormatter()
    
    console_handler.setFormatter(console_formatter)
    logger.addHandler(console_handler)
    
    return logger


# Example usage
def log_event(logger, event_name, **metadata):
    """
    Log an event with metadata
    
    Args:
        logger: Logger instance
        event_name: Name of the event
        **metadata: Additional metadata
    """
    logger.info(f'{event_name}', extra={
        'event': event_name,
        'metadata': metadata
    })


# Usage examples
if __name__ == '__main__':
    logger = setup_logging()
    
    # Example logs
    log_event(logger, 'server_started', port=5000, host='127.0.0.1')
    log_event(logger, 'tracking_started', user_id='user123', camera_index=1)
    log_event(logger, 'gaze_update', x=640, y=480, confidence=0.95)
    
    logger.warning('Example warning')
    logger.error('Example error', exc_info=None)
