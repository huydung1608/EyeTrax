#!/bin/bash

echo "============================================"
echo "EyeTrax Web Server Startup"
echo "============================================"
echo ""

# Check if Python is installed
if ! command -v python3 &> /dev/null; then
    echo "Error: Python 3 is not installed"
    echo "Please install Python 3.9+ from https://www.python.org/"
    exit 1
fi

echo "Python found!"
echo ""

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
    echo ""
    echo "Activating virtual environment..."
    source venv/bin/activate
    echo ""
    echo "Installing dependencies..."
    pip install --upgrade pip
    pip install -r requirements.txt
else
    echo "Virtual environment found. Activating..."
    source venv/bin/activate
fi

echo ""
echo "============================================"
echo "Starting EyeTrax Web Server..."
echo "============================================"
echo ""
echo "Server will be available at:"
echo "   http://localhost:5000"
echo ""
echo "Press Ctrl+C to stop the server"
echo "============================================"
echo ""

python3 server.py "$@"
