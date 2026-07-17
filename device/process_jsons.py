"""
ROK Retail Analytics — Device-Side JSON Processor (Qwen VLM + ReID)

Monitors incoming alert JSONs from the camera pipeline, processes them through:
  1. Qwen VLM API — Determines if the person is a customer (not staff/cleaner)
  2. ReID ResNet50 — Extracts person embedding for duplicate detection
  3. Saves results to MySQL-format JSON, MongoDB-format JSON, and debug JSON

Runs as a continuous polling service on the Raspberry Pi.

Environment Variables Required:
  QWEN_API_KEY     — API key for the Qwen VLM service
  QWEN_API_URL     — Qwen API endpoint (default: https://kwen.tarsyer.com/v1/chat/completions)
  REID_MODEL_PATH  — Path to the ReID model weights (default: /home/pi/model_epoch_180.pt)
"""

import os
import json
import time
import base64
import requests
import shutil
import socket
from datetime import datetime, timedelta
import cv2
import numpy as np
import uuid
from log_manager import Logger

# --- REID IMPORTS ---
import torch
import torch.nn as nn
import torchvision.transforms as T
from torchvision import models
from PIL import Image

# --- REID CLASS ---
class ReIDResNet50(nn.Module):
    """ResNet50 model for person re-identification"""
    def __init__(self, embedding_dim=512):
        super(ReIDResNet50, self).__init__()
        resnet = models.resnet50(pretrained=False)
        resnet.fc = nn.Linear(resnet.fc.in_features, embedding_dim)
        self.backbone = resnet

    def forward(self, x):
        return self.backbone(x)


class JsonProcessor:
    def __init__(self, json_dir, backup_dir, output_dir, debug_dir, mongo_dir, poll_interval=60):
        self.json_dir = json_dir
        self.backup_dir = backup_dir
        self.output_dir = output_dir
        self.debug_dir = debug_dir
        self.mongo_dir = mongo_dir  
        self.poll_interval = poll_interval
        
        # --- QWEN API SETUP (loaded from environment) ---
        self.qwen_host = "kwen.tarsyer.com"
        self.qwen_url = os.environ.get("QWEN_API_URL", f"https://{self.qwen_host}/v1/chat/completions")
        self.qwen_api_key = os.environ.get("QWEN_API_KEY", "")
        
        self.log_obj = Logger(log_dir="/tmp/logs", log_file="gemini.log", name="gemini")
        
        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)
        os.makedirs(self.mongo_dir, exist_ok=True)

        # --- INITIALIZE REID MODEL ---
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.log_obj.info(f"Loading ResNet50 ReID model on {self.device}...")
        
        reid_model_path = os.environ.get("REID_MODEL_PATH", "/home/pi/model_epoch_180.pt")
        self.reid_model = ReIDResNet50().to(self.device)
        self.reid_model.load_state_dict(torch.load(reid_model_path, map_location=self.device))
        self.reid_model.eval() 
        
        self.transform = T.Compose([
            T.Resize((224, 224)),
            T.ToTensor(),
            T.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])
        ])
        self.log_obj.info("ResNet50 model loaded and ready.")

    def get_embedding(self, cv2_image):
        """Convert cv2 BGR image to PIL, transform, and extract embedding."""
        try:
            rgb_image = cv2.cvtColor(cv2_image, cv2.COLOR_BGR2RGB)
            pil_image = Image.fromarray(rgb_image)
            
            img_tensor = self.transform(pil_image).unsqueeze(0).to(self.device)
            with torch.no_grad():
                embedding = self.reid_model(img_tensor).squeeze().cpu().numpy()
            
            embedding = embedding / np.linalg.norm(embedding)
            return embedding.tolist()
        except Exception as e:
            self.log_obj.info(f"❌ Failed to extract embedding: {e}")
            return [0.0] 

    def base64_to_image(self, base64_string):
        """Convert base64 string to image"""
        image_data = base64.b64decode(base64_string)
        nparr = np.frombuffer(image_data, np.uint8)
        return cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    
    def check_api_availability(self):
        """Check if the Qwen API endpoint is reachable via HTTPS port 443"""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(5)
            s.connect((self.qwen_host, 443))
            s.close()
            self.log_obj.info(f"Successfully connected to {self.qwen_host}:443")
            return True
        except (socket.timeout, socket.error) as e:
            self.log_obj.info(f"Failed to connect to {self.qwen_host}:443 - {str(e)}")
            return False
    
    def move_to_backup(self, json_file_path):
        """Move JSON file to backup directory when API is unreachable"""
        try:
            json_filename = os.path.basename(json_file_path)
            backup_path = os.path.join(self.backup_dir, json_filename)
            shutil.copy2(json_file_path, backup_path)
            os.remove(json_file_path)
            self.log_obj.info(f"Moved {json_file_path} to backup location {backup_path}")
            return True
        except Exception as e:
            self.log_obj.info(f"Failed to move {json_file_path} to backup: {str(e)}")
            return False
    
    def process_json(self, json_file_path):
        """Process a single JSON file with Qwen API and ReID Extraction"""
        try:
            api_available = self.check_api_availability()
            if not api_available:
                self.log_obj.info(f"API not reachable. Moving {json_file_path} to backup directory.")
                return self.move_to_backup(json_file_path)
            
            with open(json_file_path, 'r') as f:
                data = json.load(f)
            
            cropped_image_base64 = data.get('cropped_image')
            if not cropped_image_base64:
                self.log_obj.info(f"No cropped image found in {json_file_path}")
                os.remove(json_file_path)
                return True
            
            # Keep image decoded for later ReID use
            cropped_image = self.base64_to_image(cropped_image_base64)
            
            self.log_obj.info(f"Sending request to Qwen for {json_file_path}...")
            
            # --- QWEN PAYLOAD BUILDER ---
            prompt = """You are a store manager checking for customers entering the store. 
If you detect a person not wearing a white shirt or a black tshirt or a uniform then please answer with a yes otherwise no. 
If you see someone in a brown shirt or appear to clean something then answer with a no"""

            payload = {
                "project": "Trent",
                "enable_thinking": False,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{cropped_image_base64}"}}
                        ]
                    }
                ],
                "max_tokens": 20
            }

            headers = {
                "Content-Type": "application/json",
                "X-API-Key": self.qwen_api_key
            }

            response = None
            try:
                response = requests.post(self.qwen_url, json=payload, headers=headers, timeout=120)
            except (requests.ConnectionError, requests.Timeout, requests.RequestException) as req_err:
                self.log_obj.info(f"Qwen API request failed: {str(req_err)}")
                return self.move_to_backup(json_file_path)
            
            debug_data = {k: v for k, v in data.items() if k != 'full_image'}
            debug_data['unique_id'] = str(uuid.uuid4())
            
            # Handle response
            if response and response.status_code == 200:
                api_response = response.json()
                output = api_response.get('choices', [{}])[0].get('message', {}).get('content', '').lower()
                
                if "yes" in output:
                    if 'full_image' in data:
                        data['image'] = data.pop('cropped_image')
                        del data['full_image']
                        
                    debug_data['gemini_response'] = "valid"
                    json_filename = os.path.basename(json_file_path)
                    
                    # 1. Save standard MySQL JSON
                    output_json_path = os.path.join(self.output_dir, json_filename)
                    with open(output_json_path, 'w') as f:
                        json.dump(data, f, indent=4)

                    # 2. Extract ReID & Save NEW Mongo JSON
                    raw_date = str(data.get('date_time', ''))
                    if len(raw_date) == 19 and raw_date[13] == '-' and raw_date[16] == '-':
                        formatted_date = f"{raw_date[:13]}:{raw_date[14:16]}:{raw_date[17:]}"
                    else:
                        formatted_date = raw_date 

                    try:
                        cam_no_int = int(data.get('camera_no', 0))
                    except ValueError:
                        cam_no_int = 0

                    img_h, img_w = cropped_image.shape[:2]
                    x1 = int(float(data.get('x1', 0.0)) * img_w)
                    y1 = int(float(data.get('y1', 0.0)) * img_h)
                    x2 = int(float(data.get('x2', 0.0)) * img_w)
                    y2 = int(float(data.get('y2', 0.0)) * img_h)
                    time_passed = float(data.get('time_passed', 0.0))

                    self.log_obj.info(f"Extracting ReID embedding for {json_filename}...")
                    reid_embedding = self.get_embedding(cropped_image)

                    mongo_data = {
                        "date_time": formatted_date,
                        "store_code": str(data.get('store_code', '')),
                        "device_serial_id": str(data.get('device_serial_id', '')),
                        "camera_no": cam_no_int,
                        "alert_type": "pending",
                        "person_detections": [[x1, y1, x2, y2]], 
                        "avg_wait_time": time_passed, 
                        "dwell_times_seconds": reid_embedding,
                        "image_byte_str": str(data.get('image', ''))
                    }
                    
                    mongo_json_path = os.path.join(self.mongo_dir, json_filename)
                    with open(mongo_json_path, 'w') as f:
                        json.dump(mongo_data, f, indent=4)
                        
                    # 3. Save Debug JSON
                    debug_json_path = os.path.join(self.debug_dir, json_filename)
                    with open(debug_json_path, 'w') as f:
                        json.dump(debug_data, f, indent=4)
                    
                    os.remove(json_file_path)
                    self.log_obj.info(f"Alert detected! JSONs saved to {output_json_path} and {mongo_json_path}")
                else:
                    json_filename = os.path.basename(json_file_path)
                    debug_json_path = os.path.join(self.debug_dir, json_filename)
                    debug_data['gemini_response'] = "invalid"
                    with open(debug_json_path, 'w') as f:
                        json.dump(debug_data, f, indent=4)
                    self.log_obj.info(f"No alert detected for {json_file_path}")
                    os.remove(json_file_path)
                return True
            else:
                self.log_obj.info(f"API request failed for {json_file_path}: HTTP {response.status_code if response else 'None'} - {response.text if response else ''}")
                return self.move_to_backup(json_file_path)
            
        except Exception as e:
            self.log_obj.info(f"Error processing {json_file_path}: {str(e)}")
            return self.move_to_backup(json_file_path)
    
    def process_directory(self, directory):
        """Process all eligible JSON files in a directory"""
        processed_count = 0
        if not os.path.exists(directory):
            return processed_count
        
        current_time = datetime.now()
        cutoff_time = current_time - timedelta(minutes=0, seconds=5)
        
        for filename in os.listdir(directory):
            if filename.endswith('.json'):
                file_path = os.path.join(directory, filename)
                mod_time = datetime.fromtimestamp(os.path.getmtime(file_path))
                
                if mod_time < cutoff_time:
                    self.log_obj.info(f"Processing {filename} from {directory} (modified at {mod_time.strftime('%Y-%m-%d %H:%M:%S')})")
                    if self.process_json(file_path):
                        processed_count += 1
            time.sleep(1) 
        
        return processed_count
    
    def run(self):
        """Main processing loop with handling for backup directory"""
        self.log_obj.info(f"Monitoring directories {self.json_dir} and {self.backup_dir} for JSON files...")
        
        while True:
            try:
                api_available = self.check_api_availability()
                
                primary_processed = self.process_directory(self.json_dir)
                if primary_processed > 0:
                    self.log_obj.info(f"Processed {primary_processed} files from primary directory")
                
                if api_available:
                    backup_processed = self.process_directory(self.backup_dir)
                    if backup_processed > 0:
                        self.log_obj.info(f"Processed {backup_processed} files from backup directory")
                else:
                    self.log_obj.info("API not available. Skipping backup directory processing.")
                
                time.sleep(self.poll_interval)
                
            except Exception as e:
                self.log_obj.info(f"Error in main loop: {str(e)}")
                time.sleep(self.poll_interval)


if __name__ == "__main__":
    PRIMARY_JSON_DIR = "/tmp/all_alert_images"
    BACKUP_JSON_DIR = "/home/pi/all_alert_images"
    DEBUG_JSON_DIR = "/tmp/debug_images"
    MONGO_JSON_DIR = "/tmp/queue_length_json" 
    
    processor = JsonProcessor(
        json_dir=PRIMARY_JSON_DIR, 
        backup_dir=BACKUP_JSON_DIR, 
        output_dir="/tmp/alert_images", 
        debug_dir=DEBUG_JSON_DIR, 
        mongo_dir=MONGO_JSON_DIR,
        poll_interval=60
    )
    processor.run()
