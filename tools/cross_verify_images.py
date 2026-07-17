"""
ROK Retail Analytics — Batch Image Cross-Verification Tool

Extracts cropped person images from debug JSONs, saves them as JPGs for
visual inspection, and simultaneously queries the Qwen VLM API to verify
if each detection is a customer vs. staff member.

Environment Variables Required:
  QWEN_API_KEY   — API key for the Qwen VLM service
  QWEN_API_URL   — Qwen API endpoint (default: https://kwen.tarsyer.com/v1/chat/completions)

Usage:
    python cross_verify_images.py /path/to/debug/jsons /path/to/output/images
"""

import os
import json
import base64
import requests
import sys

# --- CONFIGURATION (from environment) ---
API_URL = os.environ.get("QWEN_API_URL", "https://kwen.tarsyer.com/v1/chat/completions")
API_KEY = os.environ.get("QWEN_API_KEY", "")

# Point these to the appropriate folders
INPUT_JSON_FOLDER = sys.argv[1] if len(sys.argv) > 1 else "./data/debug_images"
VERIFICATION_IMAGE_FOLDER = sys.argv[2] if len(sys.argv) > 2 else "./cross_verification_images"

# Create the output folder if it doesn't exist
os.makedirs(VERIFICATION_IMAGE_FOLDER, exist_ok=True)

# --- THE EXACT PROMPT ---
prompt = """You are a store manager checking for customers entering the store. 
If you detect a person not wearing a white shirt or a black tshirt or a uniform then please answer with a yes otherwise no. 
If you see someone in a brown shirt or appear to clean something then answer with a no"""

headers = {
    "Content-Type": "application/json",
    "X-API-Key": API_KEY
}

print(f"🔍 Scanning folder: {INPUT_JSON_FOLDER}")
print(f"📸 Images will be saved to: {VERIFICATION_IMAGE_FOLDER}\n")

# Process every JSON in the folder
for filename in os.listdir(INPUT_JSON_FOLDER):
    if not filename.endswith(".json"):
        continue
        
    json_path = os.path.join(INPUT_JSON_FOLDER, filename)
    print("-" * 60)
    print(f"📄 Processing: {filename}")
    
    try:
        # 1. Read the JSON
        with open(json_path, "r") as f:
            data = json.load(f)
            
        image_base64 = data.get("cropped_image")
        if not image_base64:
            print("   ❌ Error: 'cropped_image' key not found. Skipping.")
            continue
            
        # 2. Extract and Save the Image for Cross-Verification
        image_filename = filename.replace(".json", ".jpg")
        image_path = os.path.join(VERIFICATION_IMAGE_FOLDER, image_filename)
        
        with open(image_path, "wb") as f:
            f.write(base64.b64decode(image_base64))
        print(f"   💾 Saved verification image: {image_filename}")

        # 3. Build the Payload
        payload = {
            "project": "Trent",
            "enable_thinking": False,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
                    ]
                }
            ],
            "max_tokens": 20
        }

        # 4. Ask Qwen
        print("   🧠 Asking Qwen...")
        response = requests.post(API_URL, json=payload, headers=headers)
        
        if response.status_code == 200:
            api_response = json.loads(response.text)
            output_text = api_response['choices'][0]['message']['content'].lower()
            
            print(f"   🤖 Answer: '{output_text}'")
            
            if "yes" in output_text:
                print("   🚨 RESULT: Violation Detected")
            else:
                print("   ✅ RESULT: Uniform OK")
        else:
            print(f"   ❌ API Error: HTTP {response.status_code} - {response.text}")
            
    except Exception as e:
        print(f"   ❌ Failed to process {filename}: {e}")

print("\n" + "=" * 60)
print("🏁 Batch Processing Complete!")
print(f"You can now open the '{VERIFICATION_IMAGE_FOLDER}' folder to review the images.")
