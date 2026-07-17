#!/bin/bash

SERVICES=(
    camera.service
    camera_check.service
    detector.service
    gemini.service
    heartbeat.service
    reid.service
    send_jsons.service
    sending_footfall_data.service
    sending_usecase_data.service
)

echo "Stopping and disabling user services..."

for service in "${SERVICES[@]}"
do
    echo "Processing: $service"

    systemctl --user stop "$service"
    systemctl --user disable "$service"

    echo "$service stopped and disabled"
    echo "--------------------------------"
done

echo "Done."
