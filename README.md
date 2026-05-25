# EyeTrax Web Server

Real-time eye tracking server for Chrome extension integration using Flask + SocketIO.

## Features

- 🎯 Real-time gaze estimation via WebSocket
- 📹 Live webcam MJPEG streaming
- 🔧 Multiple calibration methods (9-point, 5-point, Lissajous, Dense Grid)
- ✨ Optional gaze smoothing (Kalman, Kalman+EMA, KDE)
- 🔄 Dynamic filter configuration
- 📊 FPS monitoring

## Installation

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure settings (optional)

Edit `.env` file:

```env
FLASK_ENV=development
CAMERA_INDEX=0
CALIBRATION_METHOD=9p
GAZE_FILTER=kalman_ema
EMA_ALPHA=0.5
```

## Usage

### Start server

```bash
python server.py
```

Server will start at `http://localhost:5000`

### API Endpoints

#### REST API

- `GET /` - Web dashboard
- `GET /video_feed` - MJPEG video stream
- `GET /api/status` - Server status and current gaze
- `GET /api/settings` - Get current settings
- `POST /api/settings` - Update settings

#### SocketIO Events

**Client → Server:**
- `start_tracking` - Start eye tracking
- `stop_tracking` - Stop eye tracking
- `calibrate` - Run calibration (send `{"method": "9p"}`)
- `set_filter` - Set gaze filter (send `{"filter": "kalman_ema"}`)
- `set_ema_alpha` - Set EMA smoothing (send `{"alpha": 0.5}`)

**Server → Client:**
- `connected` - Connection established
- `gaze_update` - Gaze coordinates `{x, y, confidence, blink}`
- `tracking_started` - Tracking started
- `tracking_stopped` - Tracking stopped
- `calibration_started` - Calibration started
- `calibration_completed` - Calibration done
- `calibration_error` - Calibration failed
- `filter_changed` - Filter updated
- `ema_alpha_changed` - EMA alpha updated
- `error` - Error occurred

## Example Client Connection

```javascript
const socket = io('http://localhost:5000');

socket.on('connected', () => {
    console.log('Connected to server');
    socket.emit('start_tracking');
});

socket.on('gaze_update', (data) => {
    console.log(`Gaze: (${data.x}, ${data.y}), Blink: ${data.blink}`);
});
```

## Gaze Data Format

```json
{
    "x": 1920,           // Screen X coordinate
    "y": 1080,           // Screen Y coordinate
    "confidence": 0.95,  // Confidence level (0-1)
    "blink": false       // Blink detected
}
```

## Settings

| Setting | Default | Description |
|---------|---------|-------------|
| `CAMERA_INDEX` | 0 | Webcam device index |
| `CALIBRATION_METHOD` | 9p | 9p, 5p, lissajous, dense |
| `GAZE_FILTER` | kalman_ema | kalman, kalman_ema, kde, none |
| `EMA_ALPHA` | 0.5 | Smoothing strength (0-1) |
| `FRAME_RATE` | 30 | FPS for video streaming |
| `MIN_CONFIDENCE` | 0.5 | Min confidence threshold |

## Troubleshooting

### Camera not found
- Check camera index: `CAMERA_INDEX=0` or `1`, `2`, etc.
- On Windows: Camera might be used by another app

### Gaze jumps around
- Enable Kalman+EMA filter: `GAZE_FILTER=kalman_ema`
- Adjust EMA alpha: `EMA_ALPHA=0.3-0.7`

### High CPU usage
- Reduce `FRAME_RATE`
- Use simpler model (Ridge instead of SVR)

## Architecture

```
┌──────────────────────────┐
│ EyeTrax Web Server       │
├──────────────────────────┤
│ Flask (HTTP)             │
│ + Flask-SocketIO (WS)    │
├──────────────────────────┤
│ GazeEstimator            │
│ + Calibration            │
│ + Filtering              │
├──────────────────────────┤
│ OpenCV + MediaPipe       │
│ Webcam Processing        │
└──────────────────────────┘
        ↕ WebSocket ↕
┌──────────────────────────┐
│ Chrome Extension         │
│ + Side Panel             │
│ + Content Script         │
└──────────────────────────┘
```

## License

MIT - Same as EyeTrax
