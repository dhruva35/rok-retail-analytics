#!/bin/bash

# Exit immediately if a command exits with a non-zero status
set -e

REPO_DIR=$(pwd)
SERVICE_NAME="sending_generic_data.service"
SERVICE_FILE_PATH="$REPO_DIR/system_service_files/$SERVICE_NAME"
SYSTEMD_PATH="/etc/systemd/system/"

echo "Starting deployment for $SERVICE_NAME..."

# Check if the service file exists
if [ ! -f "$SERVICE_FILE_PATH" ]; then
    echo "Error: Service file not found at $SERVICE_FILE_PATH"
    echo "Please run this script from the root of the device_sender_code repository."
    exit 1
fi

echo "Copying $SERVICE_NAME to $SYSTEMD_PATH..."
sudo cp "$SERVICE_FILE_PATH" "$SYSTEMD_PATH"

echo "Reloading systemd daemon..."
sudo systemctl daemon-reload

echo "Enabling $SERVICE_NAME..."
sudo systemctl enable "$SERVICE_NAME"

echo "Restarting $SERVICE_NAME..."
sudo systemctl restart "$SERVICE_NAME"

echo "Deployment complete! Checking service status..."
sudo systemctl status "$SERVICE_NAME" --no-pager
