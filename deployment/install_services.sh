#!/bin/bash

# Path where service files are located
SOURCE_DIR="/home/pi/retail_footfall_counting/system_service_files"

# Systemd system service directory
TARGET_DIR="/etc/systemd/system"

SERVICES=(
    camera.service
    detector.service
    embed.service
    manage_services.service
    sending_generic_retail_data.service
)

echo "Copying service files..."

for service in "${SERVICES[@]}"
do
    echo "Copying $service ..."
    sudo cp "$SOURCE_DIR/$service" "$TARGET_DIR/"
done

echo ""
echo "Reloading systemd daemon..."
sudo systemctl daemon-reload

echo ""
echo "Enabling services..."

for service in "${SERVICES[@]}"
do
    sudo systemctl enable "$service"
done

echo ""
echo "Performing clean reset of temp log files..."
sudo rm -f /tmp/*.log

echo ""
echo "Starting services..."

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
echo "All services installed and started successfully."
