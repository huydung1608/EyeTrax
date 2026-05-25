/**
 * EyeTrax Web Server - Client Application
 * Handles WebSocket communication and UI management
 */

// Global state
const state = {
    isConnected: false,
    isTracking: false,
    isCalibrating: false,
    socket: null,
    latestGaze: { x: 0, y: 0, confidence: 0, blink: false }
};

/**
 * Initialize WebSocket connection
 */
function initWebSocket() {
    state.socket = io('http://localhost:5000', {
        reconnection: true,
        reconnectionDelay: 1000,
        reconnectionDelayMax: 5000,
        reconnectionAttempts: 5
    });

    // Connection events
    state.socket.on('connect', onConnected);
    state.socket.on('disconnect', onDisconnected);
    state.socket.on('error', onError);

    // Server events
    state.socket.on('connected', onServerConnected);
    state.socket.on('tracking_started', onTrackingStarted);
    state.socket.on('tracking_stopped', onTrackingStopped);
    state.socket.on('calibration_started', onCalibrationStarted);
    state.socket.on('calibration_completed', onCalibrationCompleted);
    state.socket.on('calibration_error', onCalibrationError);
    state.socket.on('gaze_update', onGazeUpdate);
    state.socket.on('filter_changed', onFilterChanged);
    state.socket.on('ema_alpha_changed', onEmaAlphaChanged);
}

/**
 * WebSocket Event Handlers
 */

function onConnected() {
    console.log('✓ WebSocket Connected');
    state.isConnected = true;
    updateWSStatus(true);
    updateStatusInfo('Connected to server', 'success');
}

function onDisconnected() {
    console.log('✗ WebSocket Disconnected');
    state.isConnected = false;
    updateWSStatus(false);
    updateStatusInfo('Disconnected from server', 'error');
}

function onError(error) {
    console.error('WebSocket Error:', error);
    const message = (error && error.message) ? error.message : String(error);
    updateStatusInfo('Error: ' + message, 'error');
}

function onServerConnected(data) {
    console.log('Server Connected:', data);
}

function onTrackingStarted() {
    console.log('Tracking Started');
    state.isTracking = true;
    document.getElementById('startBtn').disabled = true;
    document.getElementById('stopBtn').disabled = false;
    document.getElementById('statusBadge').classList.add('connected');
    updateStatusInfo('Tracking active', 'success');
}

function onTrackingStopped() {
    console.log('Tracking Stopped');
    state.isTracking = false;
    document.getElementById('startBtn').disabled = false;
    document.getElementById('stopBtn').disabled = true;
    document.getElementById('statusBadge').classList.remove('connected');
    updateStatusInfo('Tracking stopped', 'info');
}

function onCalibrationStarted(data) {
    console.log('Calibration Started:', data);
    state.isCalibrating = true;
    disableControls(true);
    updateStatusInfo(`Calibration started: ${data.method} (camera ${data.camera_index})`, 'info');
}

function onCalibrationCompleted() {
    console.log('Calibration Completed');
    state.isCalibrating = false;
    disableControls(false);
    updateStatusInfo('Calibration completed successfully!', 'success');
}

function onCalibrationError(data) {
    console.error('Calibration Error:', data);
    state.isCalibrating = false;
    disableControls(false);
    const cameraInfo = (data && data.camera_index !== undefined)
        ? ` (camera ${data.camera_index})`
        : '';
    updateStatusInfo('Calibration error: ' + data.error + cameraInfo, 'error');
}

function onGazeUpdate(data) {
    state.latestGaze = data;
    
    // Update UI
    document.getElementById('gazeX').textContent = Math.round(data.x);
    document.getElementById('gazeY').textContent = Math.round(data.y);
    document.getElementById('gazeConfidence').textContent = (data.confidence * 100).toFixed(1) + '%';
    document.getElementById('gazeBlink').textContent = data.blink ? 'YES' : 'NO';
}

function onFilterChanged(data) {
    console.log('Filter Changed:', data);
    updateStatusInfo(`Filter set to: ${data.filter}`, 'success');
}

function onEmaAlphaChanged(data) {
    console.log('EMA Alpha Changed:', data);
    updateStatusInfo(`EMA Alpha set to: ${data.alpha}`, 'success');
}

/**
 * UI Event Handlers
 */

document.getElementById('startBtn').addEventListener('click', function() {
    console.log('Starting tracking...');
    const cameraIndex = parseInt(document.getElementById('cameraIndexSelect').value, 10);
    const filter = document.getElementById('filterSelect').value;
    const alpha = parseFloat(document.getElementById('emaAlphaSlider').value);
    const method = document.getElementById('calibrationSelect').value;

    state.socket.emit('start_tracking', {
        camera_index: Number.isNaN(cameraIndex) ? 0 : cameraIndex,
        gaze_filter: filter,
        ema_alpha: Number.isNaN(alpha) ? 0.5 : alpha,
        calibration_method: method
    });

    updateStatusInfo(`Start tracking: camera ${cameraIndex}, filter ${filter}`, 'info');
});

document.getElementById('stopBtn').addEventListener('click', function() {
    console.log('Stopping tracking...');
    state.socket.emit('stop_tracking');
});

document.getElementById('calibrateBtn').addEventListener('click', function() {
    const method = document.getElementById('calibrationSelect').value;
    console.log('Running calibration:', method);
    state.socket.emit('calibrate', { method: method });
});

document.getElementById('filterSelect').addEventListener('change', function(e) {
    const filter = e.target.value;
    console.log('Setting filter:', filter);
    
    // Enable/disable EMA alpha slider
    const emaSlider = document.getElementById('emaAlphaSlider');
    if (filter === 'kalman_ema') {
        emaSlider.disabled = false;
    } else {
        emaSlider.disabled = true;
    }
    
    state.socket.emit('set_filter', { filter: filter });
});

document.getElementById('emaAlphaSlider').addEventListener('input', function(e) {
    const alpha = parseFloat(e.target.value);
    document.getElementById('emaAlphaValue').textContent = alpha.toFixed(2);
    console.log('Setting EMA alpha:', alpha);
    state.socket.emit('set_ema_alpha', { alpha: alpha });
});

/**
 * Utility Functions
 */

function updateWSStatus(connected) {
    const badge = document.getElementById('wsStatus');
    if (connected) {
        badge.textContent = '✓';
        badge.classList.add('connected');
    } else {
        badge.textContent = '✗';
        badge.classList.remove('connected');
    }
}

function updateStatusInfo(message, type = 'info') {
    const statusDiv = document.getElementById('statusInfo');
    const time = new Date().toLocaleTimeString();
    const typeClass = `status-${type}`;
    
    statusDiv.innerHTML = `<p><strong>[${time}]</strong> ${message}</p>` + statusDiv.innerHTML;
    
    // Keep only last 5 messages
    if (statusDiv.children.length > 5) {
        statusDiv.removeChild(statusDiv.lastChild);
    }
}

function disableControls(disabled) {
    document.getElementById('calibrateBtn').disabled = disabled;
    document.getElementById('filterSelect').disabled = disabled;
    document.getElementById('emaAlphaSlider').disabled = disabled || 
        document.getElementById('filterSelect').value !== 'kalman_ema';
}

/**
 * Fetch and display server status periodically
 */
async function updateServerStatus() {
    try {
        const response = await fetch('/api/status');
        const data = await response.json();
        
        // Update FPS
        document.getElementById('fpsBadge').textContent = `FPS: ${data.fps}`;
    } catch (error) {
        console.error('Error fetching status:', error);
    }
}

/**
 * Initialize application
 */
function initApp() {
    console.log('Initializing EyeTrax Web Server...');
    
    // Initialize WebSocket
    initWebSocket();
    
    // Update server status every 500ms
    setInterval(updateServerStatus, 500);
    
    // Load current settings on page load
    loadSettings();
}

/**
 * Load current settings from server
 */
async function loadSettings() {
    try {
        const response = await fetch('/api/settings');
        const settings = await response.json();
        
        document.getElementById('calibrationSelect').value = settings.calibration_method;
        document.getElementById('filterSelect').value = settings.gaze_filter;
        document.getElementById('emaAlphaSlider').value = settings.ema_alpha;
        document.getElementById('emaAlphaValue').textContent = settings.ema_alpha.toFixed(2);
        document.getElementById('cameraIndexSelect').value = String(settings.camera_index);
        
        // Enable/disable EMA slider
        if (settings.gaze_filter === 'kalman_ema') {
            document.getElementById('emaAlphaSlider').disabled = false;
        } else {
            document.getElementById('emaAlphaSlider').disabled = true;
        }
        
        console.log('Settings loaded:', settings);
    } catch (error) {
        console.error('Error loading settings:', error);
    }
}

// Start app when DOM is ready
document.addEventListener('DOMContentLoaded', initApp);

// Cleanup on page unload
window.addEventListener('beforeunload', function() {
    if (state.socket) {
        state.socket.emit('stop_tracking');
        state.socket.disconnect();
    }
});
