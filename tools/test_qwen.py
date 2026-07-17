"""
ROK Retail Analytics — Qwen VLM API Tester

Standalone script to test the Qwen Vision-Language Model API against
debug JSON files. Reads cropped person images from JSONs and asks Qwen
to determine if the person is a customer or staff.

Environment Variables Required:
  QWEN_API_KEY   — API key for the Qwen VLM service
  QWEN_API_URL   — Qwen API endpoint (default: https://kwen.tarsyer.com/v1/chat/completions)

Usage:
    python test_qwen.py /path/to/json/folder
"""

import base64
import requests
import json 
import os
import glob
import sys

# --- CONFIGURATION (from environment) ---
API_URL = os.environ.get("QWEN_API_URL", "https://kwen.tarsyer.com/v1/chat/completions")
API_KEY = os.environ.get("QWEN_API_KEY", "")
JSON_DIR = sys.argv[1] if len(sys.argv) > 1 else "./data"

# --- THE EXACT PROMPT FROM THE PIPELINE ---
prompt = """You are a store manager checking for customers entering the store. 
If you detect a person not wearing a white shirt or a black tshirt or a uniform then please answer with a yes otherwise no. 
If you see someone in a brown shirt or appear to clean something then answer with a no"""

headers = {
    "Content-Type": "application/json",
    "X-API-Key": API_KEY
}

json_files = glob.glob(os.path.join(JSON_DIR, "*.json"))
if not json_files:
    print(f"❌ Error: No JSON files found in {JSON_DIR}")
    exit()

print(f"Found {len(json_files)} JSON files to process.")

for json_path in json_files:
    print("-" * 60)
    print(f"Processing {os.path.basename(json_path)}...")
    
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            
        if "cropped_image" not in data or not data["cropped_image"]:
            print(f"⏭️ Skipping: No 'cropped_image' found in JSON.")
            continue
            
        image_base64 = data["cropped_image"]
        
    except Exception as e:
        print(f"❌ Error reading JSON: {e}")
        continue

    payload = {
        "project": "Trent",
        "enable_thinking": False,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": prompt
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{image_base64}"
                        }
                    }
                ]
            }
        ],
        "max_tokens": 20
    }

    print("Sending to Qwen...")

    try:
        response = requests.post(API_URL, json=payload, headers=headers)
        
        if response.status_code == 200:
            api_response = json.loads(response.text)
            output_text = api_response['choices'][0]['message']['content'].lower()
            
            print("\n" + "="*40)
            print("🤖 QWEN'S ANSWER:")
            print(f"   '{output_text}'")
            print("="*40 + "\n")
            
            if "yes" in output_text:
                print("🚨 RESULT: Violation Detected (JSON would be processed)")
            else:
                print("✅ RESULT: Uniform OK (JSON would be deleted)")
                
        else:
            print(f"❌ API Error: HTTP {response.status_code}")
            print(response.text)
            
    except Exception as e:
        print(f"❌ Connection Error: {e}")
