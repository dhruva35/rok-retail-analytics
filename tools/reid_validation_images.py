"""
ROK Retail Analytics — ReID Validation Image Downloader

Queries MongoDB for today's processed (valid/invalid) records and
downloads the associated images into separate folders for visual QA.

Environment Variables Required:
  MONGO_URI             — MongoDB connection string
  MONGO_DB              — MongoDB database name (default: rokServer)
  MONGO_COLLECTION      — MongoDB collection name (default: queue_length)
  STORE_CODE            — Store code to query (default: ABT)

Usage:
    python reid_validation_images.py
"""

import os
import requests
from datetime import datetime
from pymongo import MongoClient

# =============================================================================
# CONFIGURATION (from environment variables)
# =============================================================================
MONGO_URI       = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
DB_NAME         = os.environ.get("MONGO_DB", "rokServer")
COLLECTION_NAME = os.environ.get("MONGO_COLLECTION", "queue_length")
STORE_CODE      = os.environ.get("STORE_CODE", "ABT")
DOWNLOAD_DIR    = "reid_validation_images"

def download_processed_images():
    """
    Queries MongoDB for today's processed records and downloads the images,
    sorting them into 'valid' and 'invalid' directories for easy visual QA.
    """
    # 1. Connect to MongoDB
    print("🔄 Connecting to MongoDB...")
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    db = client[DB_NAME]
    col = db[COLLECTION_NAME]

    # 2. Build the query
    today_str = datetime.now().strftime("%Y-%m-%d")
    
    query = {
        "store_code": STORE_CODE,
        "date_time": {"$regex": f"^{today_str}"},
        "alert_type": {"$in": ["valid", "invalid"]}
    }

    print(f"🔍 Searching for processed records for {today_str}...")
    records = list(col.find(query))
    print(f"📦 Found {len(records)} processed records.")

    if not records:
        print("ℹ️ No processed records found for today. Exiting.")
        return

    # 3. Create target directories
    valid_dir = os.path.join(DOWNLOAD_DIR, "valid")
    invalid_dir = os.path.join(DOWNLOAD_DIR, "invalid")
    os.makedirs(valid_dir, exist_ok=True)
    os.makedirs(invalid_dir, exist_ok=True)

    # 4. Download images
    print(f"\n🚀 Starting downloads into './{DOWNLOAD_DIR}'...")
    
    for i, record in enumerate(records, 1):
        doc_id     = record.get("doc_id", f"unknown_{i}")
        alert_type = record.get("alert_type")
        image_url  = record.get("image_url")

        if not image_url:
            print(f"⚠️ [{i}/{len(records)}] Skipping {doc_id} — No image_url found.")
            continue

        target_dir = valid_dir if alert_type == "valid" else invalid_dir
        
        time_str = record.get('date_time', '').replace(' ', '_')
        filename = f"{time_str}_{doc_id}.jpg"
        filepath = os.path.join(target_dir, filename)

        if os.path.exists(filepath):
            print(f"⏭️ [{i}/{len(records)}] Already downloaded: {filename}")
            continue

        try:
            response = requests.get(image_url, timeout=10)
            if response.status_code == 200:
                with open(filepath, 'wb') as f:
                    f.write(response.content)
                print(f"✅ [{i}/{len(records)}] Saved ({alert_type}): {filename}")
            else:
                print(f"❌ [{i}/{len(records)}] Failed (HTTP {response.status_code}) for {doc_id}")
        except Exception as e:
            print(f"❌ [{i}/{len(records)}] Error downloading {doc_id}: {e}")

    client.close()
    print("\n🎉 All downloads complete!")

if __name__ == "__main__":
    download_processed_images()
