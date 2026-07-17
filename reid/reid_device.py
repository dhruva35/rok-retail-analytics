"""
ROK Retail Analytics — Device-Side ReID Verification (with Model Loading)

Runs on the Raspberry Pi device. Fetches records from the central server,
loads the ResNet50 model locally, extracts embeddings, compares them,
and sends batch updates back.

Scheduled to run twice daily: once in the morning (5-10 AM) and once
in the evening (10 PM - 3 AM).

Environment Variables Required:
  REID_MODEL_PATH       — Path to ReID model weights (default: /home/pi/model_epoch_180.pt)
  REID_SERVER_URL       — Server base URL (default: http://bridge.alt1.tarsyer.com:5101)
  SIMILARITY_THRESHOLD  — Cosine similarity threshold (default: 0.85)
"""

import json
import base64
import time
import os
import warnings
from io import BytesIO
from PIL import Image
import numpy as np
import torch
import torch.nn as nn
import torchvision.transforms as T
from torchvision import models
import requests
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from pathlib import Path
from log_manager import Logger

log_obj = Logger(log_dir="/tmp/logs", log_file="reid.log", name="reid")

warnings.filterwarnings("ignore")

class ReIDResNet50(nn.Module):
    """ResNet50 model for person re-identification"""
    
    def __init__(self, embedding_dim=512):
        super(ReIDResNet50, self).__init__()
        resnet = models.resnet50(pretrained=False)
        resnet.fc = nn.Linear(resnet.fc.in_features, embedding_dim)
        self.backbone = resnet

    def forward(self, x):
        return self.backbone(x)


class DataFetcher:
    """Handles data fetching operations with continuous retry logic"""
    
    def __init__(self, base_url: str = None, retry_delay: int = 120):
        # Server URL — loaded from environment variable
        self.base_url = base_url or os.environ.get("REID_SERVER_URL", "http://bridge.alt1.tarsyer.com:5101")
        self.retry_delay = retry_delay
    
    def fetch_data(self, store_code: str) -> Optional[Dict]:
        """Fetch data for a given store code with continuous retry logic"""
        url = f"{self.base_url}/fetch_data"
        params = {'store_code': store_code}
        
        attempt = 0
        while True:
            attempt += 1
            try:
                log_obj.info(f"🔄 Fetching data attempt {attempt}")
                response = requests.get(url, params=params, timeout=120)
                
                if response.status_code == 200:
                    data = response.json()
                    log_obj.info(f"✅ Found {data['count']} records for {store_code}")
                    return data
                else:
                    log_obj.info(f"❌ Error: {response.json()}")
                    
            except requests.exceptions.Timeout:
                log_obj.info(f"⏰ Request timed out on attempt {attempt}")
            except Exception as e:
                log_obj.info(f"❌ Request failed on attempt {attempt}: {e}")
            
            log_obj.info(f"⏳ Waiting {self.retry_delay} seconds before retry...")
            time.sleep(self.retry_delay)
    
    def update_reid_status_batch(self, updates: List[Dict]) -> bool:
        """Update reid_verified status for multiple records in batch with retry logic"""
        url = f"{self.base_url}/update_reid_batch"
        payload = {'updates': updates}
        headers = {'Content-Type': 'application/json'}
        
        attempt = 0
        while True:
            attempt += 1
            try:
                log_obj.info(f"🔄 Batch update attempt {attempt} for {len(updates)} records")
                response = requests.post(url, json=payload, headers=headers, timeout=120)
                
                if response.status_code == 200:
                    result = response.json()
                    log_obj.info(f"✅ Batch update successful: {result['message']}")
                    
                    if result.get('failed_updates'):
                        log_obj.info(f"⚠️ {len(result['failed_updates'])} updates failed:")
                        for failed in result['failed_updates']:
                            log_obj.info(f"   - ID {failed['id']}: {failed['error']}")
                    
                    return True
                else:
                    log_obj.info(f"❌ Batch update failed: {response.json()}")
                    
            except requests.exceptions.Timeout:
                log_obj.info(f"⏰ Batch update timed out on attempt {attempt}")
            except Exception as e:
                log_obj.info(f"❌ Batch update request failed on attempt {attempt}: {e}")
            
            log_obj.info(f"⏳ Waiting {self.retry_delay} seconds before retry...")
            time.sleep(self.retry_delay)


class ImageProcessor:
    """Handles image processing and similarity calculations"""
    
    def __init__(self, model_path: str, device: str = None):
        self.device = torch.device(device if device else ("cuda" if torch.cuda.is_available() else "cpu"))
        self.model = self._load_model(model_path)
        self.transform = T.Compose([
            T.Resize((224, 224)),
            T.ToTensor(),
            T.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])
        ])
        log_obj.info(f"Model loaded on device: {self.device}")
    
    def _load_model(self, model_path: str) -> ReIDResNet50:
        """Load the ReID model"""
        start_time = time.time()
        model = ReIDResNet50().to(self.device)
        model.load_state_dict(torch.load(model_path, map_location=self.device))
        model.eval()
        log_obj.info(f"Model loading time: {time.time() - start_time:.3f} seconds")
        return model
    
    def get_image_from_source(self, source: str) -> Optional[Image.Image]:
        """Fetch image from HTTP URL or decode from Base64 string"""
        if not source:
            return None
            
        try:
            # Handle Base64 strings (check length or common prefix)
            if len(source) > 500 or source.startswith('data:image'):
                if ',' in source:
                    source = source.split(',')[1]
                img_data = base64.b64decode(source)
                return Image.open(BytesIO(img_data)).convert("RGB")
            
            # Handle standard HTTP URLs
            elif source.startswith('http'):
                response = requests.get(source, timeout=30)
                if response.status_code == 200:
                    return Image.open(BytesIO(response.content)).convert("RGB")
                else:
                    log_obj.info(f"❌ Failed to download image from URL: {response.status_code}")
                    return None
            return None
        except Exception as e:
            log_obj.info(f"❌ Error decoding/downloading image: {e}")
            return None

    def download_and_crop_image(self, source: str, bbox: List[float]) -> Optional[Image.Image]:
        """Get image and crop using bounding box"""
        try:
            img = self.get_image_from_source(source)
            if img is None:
                return None
                
            # Only crop if bbox has valid coordinates
            if any(coord != 0.0 for coord in bbox):
                w, h = img.size
                x1 = int(bbox[0] * w)
                y1 = int(bbox[1] * h)
                x2 = int(bbox[2] * w)
                y2 = int(bbox[3] * h)
                return img.crop((x1, y1, x2, y2))
            else:
                return img
        except Exception as e:
            log_obj.info(f"❌ Error cropping image: {e}")
            return None
    
    def extract_embedding(self, image: Image.Image) -> np.ndarray:
        """Extract embedding from image"""
        img_tensor = self.transform(image).unsqueeze(0).to(self.device)
        with torch.no_grad():
            embedding = self.model(img_tensor).squeeze().cpu().numpy()
        return embedding / np.linalg.norm(embedding)
    
    def cosine_similarity(self, emb1: np.ndarray, emb2: np.ndarray) -> float:
        """Calculate cosine similarity between two embeddings"""
        return np.dot(emb1, emb2)


class SystemMonitor:
    """Monitors system resources"""
    
    @staticmethod
    def get_load_average() -> float:
        """Get system load average"""
        try:
            return os.getloadavg()[0]
        except (OSError, AttributeError):
            return 0.5
    
    @staticmethod
    def wait_for_low_load(threshold: float = 3.0, wait_time: int = 10):
        """Wait until system load is below threshold"""
        while SystemMonitor.get_load_average() >= threshold:
            log_obj.info(f"⏳ System load too high ({SystemMonitor.get_load_average():.2f}), waiting {wait_time} seconds...")
            time.sleep(wait_time)


class ReIDVerificationSystem:
    """Main system for ReID verification with batch processing"""
    
    def __init__(self, model_path: str, similarity_threshold: float = 0.85):
        self.data_fetcher = DataFetcher()
        self.image_processor = ImageProcessor(model_path)
        self.similarity_threshold = similarity_threshold
        self.processed_records = []
        self.batch_updates = []
    
    def sort_records_chronologically(self, records: List[Dict]) -> List[Dict]:
        """Sort records by date_time in chronological order"""
        return sorted(records, key=lambda x: datetime.strptime(x['date_time'], '%Y-%m-%d %H:%M:%S'))
    
    def process_store_data(self, store_code: str):
        """Main processing function for a store with batch updates"""
        log_obj.info(f"🔄 Starting ReID verification for store: {store_code}")
        
        data = self.data_fetcher.fetch_data(store_code)
        if not data or not data.get('data'):
            log_obj.info("❌ No data fetched or empty data")
            return
        
        records = self.sort_records_chronologically(data['data'])
        log_obj.info(f"📊 Processing {len(records)} records in chronological order")
        
        for i, record in enumerate(records):
            log_obj.info(f"\n🔍 Processing record {i+1}/{len(records)} - ID: {record['id']}")
            
            if record.get('reid_verified', '') != 'pending':
                log_obj.info(f"⏭️ Skipping record {record['id']} - Status: {record.get('reid_verified')}")
                continue
            
            SystemMonitor.wait_for_low_load()
            self.process_single_record(record, i == 0)
        
        if self.batch_updates:
            log_obj.info(f"\n📦 Sending batch update for {len(self.batch_updates)} records...")
            success = self.data_fetcher.update_reid_status_batch(self.batch_updates)
            
            if success:
                log_obj.info("✅ All batch updates completed successfully")
            else:
                log_obj.info("❌ Batch update failed")
                raise Exception("Batch update failed")
        else:
            log_obj.info("ℹ️ No updates to send")
    
    def process_single_record(self, record: Dict, is_first: bool):
        """Process a single record and prepare for batch update"""
        record_id = record['id']
        
        image_source = record.get('image_link') or record.get('image_byte_str')
        
        if 'person_detections' in record and record['person_detections']:
            bbox = record['person_detections'][0]
        else:
            bbox = [
                record.get('x1', 0.0), 
                record.get('y1', 0.0), 
                record.get('x2', 0.0), 
                record.get('y2', 0.0)
            ]
        
        image = self.image_processor.download_and_crop_image(image_source, bbox)
        if image is None:
            log_obj.info(f"❌ Failed to process image for record {record_id}")
            return
        
        start_time = time.time()
        embedding = self.image_processor.extract_embedding(image)
        inference_time = time.time() - start_time
        log_obj.info(f"⚡ Embedding extraction time: {inference_time:.3f} seconds")
        
        if is_first:
            log_obj.info(f"🥇 First record - marking as valid")
            self.prepare_record_update(record, 'valid', embedding)
            return
        
        max_similarity = 0.0
        best_match_id = None
        
        for prev_record in self.processed_records:
            similarity = self.image_processor.cosine_similarity(embedding, prev_record['embedding'])
            log_obj.info(f"🔍 Similarity with record {prev_record['id']} ({prev_record['status']}): {similarity:.4f}")
            
            if similarity > max_similarity:
                max_similarity = similarity
                best_match_id = prev_record['id']
        
        if max_similarity > self.similarity_threshold:
            log_obj.info(f"🎯 Match found! Similarity: {max_similarity:.4f} with record {best_match_id}")
            self.prepare_record_update(record, 'invalid', embedding)
        else:
            log_obj.info(f"✅ No match found. Max similarity: {max_similarity:.4f}")
            self.prepare_record_update(record, 'valid', embedding)
    
    def prepare_record_update(self, record: Dict, status: str, embedding: np.ndarray):
        """Prepare record update for batch processing"""
        record_id = record['id']
        record['reid_verified'] = status
        
        self.processed_records.append({
            'id': record_id,
            'status': status,
            'embedding': embedding,
            'date_time': record['date_time']
        })
        
        self.batch_updates.append({
            'id': record_id,
            'reid_verified': status
        })
        log_obj.info(f"📝 Prepared update: ID {record_id} -> {status}")

    def get_processing_summary(self) -> Dict:
        """Get summary of processing results"""
        total = len(self.processed_records)
        valid_count = sum(1 for r in self.processed_records if r['status'] == 'valid')
        invalid_count = sum(1 for r in self.processed_records if r['status'] == 'invalid')
        
        return {
            'total_processed': total,
            'valid_records': valid_count,
            'invalid_records': invalid_count,
            'batch_updates_prepared': len(self.batch_updates)
        }


def evening_range():
    now = datetime.now().time()
    start = datetime.strptime("22:00", "%H:%M").time()  
    end = datetime.strptime("03:00", "%H:%M").time()    
    
    return now >= start or now < end

def morning_range():
    now = datetime.now().time()
    start = datetime.strptime("05:00", "%H:%M").time()
    end = datetime.strptime("10:00", "%H:%M").time()   
    
    return start <= now <= end


# Path to the config file
CONFIG_PATH = Path("/home/pi/retail_bootstrap_ui/ui/data/footfall_config.json")

# Load store_code from JSON file
def get_store_code():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r") as f:
            config = json.load(f)
            return config.get("store_code", "ROK")
    else:
        log_obj.info("Config file not found. Using default store code.")
        return "ROK"


def main():
    """Main execution function"""
    # Model path — loaded from environment variable
    MODEL_PATH = os.environ.get("REID_MODEL_PATH", "/home/pi/model_epoch_180.pt")
    
    STORE_CODE = get_store_code()
    SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", "0.85"))
    
    log_obj.info("🚀 Starting ReID Verification System")
    log_obj.info(f"📍 Store Code: {STORE_CODE}")
    log_obj.info(f"🎯 Similarity Threshold: {SIMILARITY_THRESHOLD}")
    log_obj.info(f"🧠 Model Path: {MODEL_PATH}")
    log_obj.info("-" * 50)
    
    system = ReIDVerificationSystem(MODEL_PATH, SIMILARITY_THRESHOLD)
    
    start_time = time.time()
    system.process_store_data(STORE_CODE)
    total_time = time.time() - start_time
    
    summary = system.get_processing_summary()
    log_obj.info("\n" + "="*50)
    log_obj.info("📊 PROCESSING SUMMARY")
    log_obj.info("="*50)
    log_obj.info(f"Total Processing Time: {total_time:.2f} seconds")
    log_obj.info(f"Records Processed: {summary['total_processed']}")
    log_obj.info(f"Valid Records: {summary['valid_records']}")
    log_obj.info(f"Invalid Records: {summary['invalid_records']}")
    log_obj.info(f"Batch Updates Prepared: {summary['batch_updates_prepared']}")
    log_obj.info("="*50)


if __name__ == "__main__":
    morning = False
    evening = False 
    while True:
        try:
            if morning != True and  morning_range():
                main()
                morning = True
                log_obj.info("✅ Program completed successfully in the morning.")
                
            elif evening != True and evening_range():
                main()
                evening = True
                log_obj.info("✅ Program completed successfully in the evening.")
            
            if morning == True and evening == True:
                log_obj.info("✅ Program completed successfully in morning and evening exiting..")
                break
            else:
                log_obj.info("Not in time range, sleeping for 2 minutes...")
                time.sleep(120)

        except Exception as e:
            log_obj.info(f"❌ Error in main function: {e}")
            log_obj.info("⏳ Waiting 120 seconds before retrying...")
            time.sleep(120)
