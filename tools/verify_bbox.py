"""
ROK Retail Analytics — Bounding Box Verification Tool

Debug utility that loads JSON files containing person detection data,
decodes the embedded base64 images, draws bounding boxes, and displays
them interactively for visual verification.

Usage:
    python verify_bbox.py                    # Uses default folder
    python verify_bbox.py /path/to/jsons     # Custom folder

Controls:
    - Press ANY KEY to go to the next image
    - Press 'q' to quit early
"""

import json
import base64
import cv2
import numpy as np
import os
import sys

def verify_folder(folder_path):
    if not os.path.exists(folder_path):
        print(f"Error: Could not find folder '{folder_path}'")
        return

    json_files = [f for f in os.listdir(folder_path) if f.endswith('.json')]
    
    if not json_files:
        print("No JSON files found in this folder.")
        return

    print(f"Found {len(json_files)} JSON files.")
    print("--------------------------------------------------")
    print("CONTROLS:")
    print(" - Press ANY KEY to go to the next image.")
    print(" - Press 'q' to quit early.")
    print("--------------------------------------------------\n")

    for filename in json_files:
        json_path = os.path.join(folder_path, filename)
        print(f"Viewing: {filename}")
        
        try:
            with open(json_path, 'r') as f:
                data = json.load(f)
        except json.JSONDecodeError:
            print("  -> Skipping: File is empty or corrupted (Invalid JSON).")
            continue

        base64_str = data.get('cropped_image') or data.get('image') or data.get('image_byte_str')
        
        if not base64_str:
            print("  -> Skipping: Could not find any image data in this JSON.")
            continue

        img_data = base64.b64decode(base64_str)
        nparr = np.frombuffer(img_data, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

        if img is None:
            print("  -> Skipping: Could not decode image.")
            continue

        img_height, img_width = img.shape[:2]

        if 'person_detections' in data and len(data['person_detections']) > 0:
            pixel_x1, pixel_y1, pixel_x2, pixel_y2 = data['person_detections'][0]
            print(f"  -> Format: Generic Server Payload")
            print(f"  -> Extracted Pixels: [{pixel_x1}, {pixel_y1}, {pixel_x2}, {pixel_y2}]")
        else:
            x1 = float(data.get('x1', 0))
            y1 = float(data.get('y1', 0))
            x2 = float(data.get('x2', 0))
            y2 = float(data.get('y2', 0))

            pixel_x1 = int(x1 * img_width)
            pixel_y1 = int(y1 * img_height)
            pixel_x2 = int(x2 * img_width)
            pixel_y2 = int(y2 * img_height)
            print(f"  -> Format: Raw Ratios")
            print(f"  -> Converted Pixels: [{pixel_x1}, {pixel_y1}, {pixel_x2}, {pixel_y2}]")

        cv2.rectangle(img, (pixel_x1, pixel_y1), (pixel_x2, pixel_y2), (0, 255, 0), 3)
        cv2.putText(img, "Person", (pixel_x1, max(20, pixel_y1 - 10)), 
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

        cv2.imshow("Bounding Box Verification", img)
        
        key = cv2.waitKey(0) & 0xFF
        if key == ord('q'):
            print("\nQuitting early...")
            break

    cv2.destroyAllWindows()
    print("Done viewing!")

if __name__ == "__main__":
    target_folder = sys.argv[1] if len(sys.argv) > 1 else "./data"
    verify_folder(target_folder)
