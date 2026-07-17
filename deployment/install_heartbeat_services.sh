#!/bin/bash

# Path where heartbeat service files are located
SOURCE_DIR="/home/pi/retail_heartbeat/system_service_files"

# Systemd system service directory
TARGET_DIR="/etc/systemd/system"

SERVICES=(
    configuring_heartbeat.service
    heartbeat.service
)

echo "Copying heartbeat service files..."

for service in "${SERVICES[@]}"
do
    echo "Copying $service ..."
    sudo cp "$SOURCE_DIR/$service" "$TARGET_DIR/"
done

echo ""
echo "Reloading systemd daemon..."
sudo systemctl daemon-reload

echo ""
echo "Enabling heartbeat services..."

for service in "${SERVICES[@]}"
do
    sudo systemctl enable "$service"
done

echo ""
echo "Starting heartbeat services..."

for service in "${SERVICES[@]}"
do
    sudo systemctl restart "$service"
done

echo ""
echo "Checking service status..."

for service in "${SERVICES[@]}"
do
    echo "======================================"
    echo "$service"
    echo "======================================"
    sudo systemctl status "$service" --no-pager -l
done

echo ""
echo "Heartbeat services installed and started successfully."
