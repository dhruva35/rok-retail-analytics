"""
ROK Retail Analytics — Flask API Server (MongoDB + Gemini)

Central server that receives data from Raspberry Pi edge devices and
provides API endpoints for:
  - Footfall data ingestion
  - Heatmap data ingestion
  - Gate activity data ingestion
  - ROK image data ingestion
  - Gemini/Qwen VLM inference (uniform detection)
  - MongoDB-backed ReID fetch & batch update

Environment Variables Required:
  MONGO_URI           — MongoDB connection string
  GEMINI_API_KEY      — Google Gemini API key
  AUTH_TOKENS         — Comma-separated list of valid bearer tokens (e.g. "token1,token2")
  SERVER_PORT         — Port to run the Flask server on (default: 5101)
"""

from flask import Flask, request, jsonify
from flask_restful import Resource, Api, reqparse
import json
import logging
import os
import threading
import pandas as pd
import base64
import asyncio
from google import genai
from google.genai import types
import tempfile
import mimetypes
import google.generativeai as google_genai
import nest_asyncio
from datetime import datetime, timedelta
import sys
import traceback

# --- MONGODB SETUP ---
from pymongo import MongoClient, UpdateOne
from bson.objectid import ObjectId
from bson.errors import InvalidId

# Apply nest_asyncio to fix asyncio event loop issues
nest_asyncio.apply()

app = Flask(__name__)
api = Api(app)

# Logging setup
server_logger = logging.getLogger('Safari Mongo Server')
server_logger.setLevel(logging.INFO)
formatter = logging.Formatter('%(asctime)s: %(levelname)s: %(message)s')
server_LOG_PATH = f'/tmp/rok_mongo_server.log'
log_handler = logging.FileHandler(server_LOG_PATH, mode='a')
log_handler.setFormatter(formatter)
server_logger.addHandler(log_handler)
server_logger.info("Authenticated Threaded Flask MongoDB API Started")


# =============================================================================
# CONFIGURATION — All credentials loaded from environment variables
# =============================================================================

# MongoDB connection
# Set MONGO_URI in your environment, e.g.:
#   export MONGO_URI="mongodb://user:pass@host:port"
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
mongo_client = MongoClient(MONGO_URI)
db = mongo_client['rokServer']
collection = db['queue_length']

# Gemini API key
# Set GEMINI_API_KEY in your environment, e.g.:
#   export GEMINI_API_KEY="AIzaSy..."
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# Authentication tokens
# Set AUTH_TOKENS as a comma-separated string, e.g.:
#   export AUTH_TOKENS="Token_1,Token_2"
valid_tokens = os.environ.get("AUTH_TOKENS", "").split(",")

# Server port
SERVER_PORT = int(os.environ.get("SERVER_PORT", "5101"))


# Creating the folder
def create_folder(folder_path):
    if not os.path.exists(folder_path):
        os.system(f'mkdir -p {folder_path}')

# Data folder setup
footfall_json_data_folder = '/datadrive/client_data/rok_data/FOOTFALL_DATA_RECEIVED/'
create_folder(footfall_json_data_folder)

heatmap_json_data_folder = '/datadrive/client_data/rok_data/HEATMAP_DATA_RECEIVED/'
create_folder(heatmap_json_data_folder)

gateactivity_json_data_folder = '/datadrive/client_data/rok_data/GATE_ACTIVITY_DATA_RECEIVED/'
create_folder(gateactivity_json_data_folder)

rok_json_data_folder = '/datadrive/client_data/rok_data/ROK_DATA_RECEIVED/'
create_folder(rok_json_data_folder)

# Define a lock for thread-safe operations
data_lock = threading.Lock()

# Authentication setup
def validate_token(token):
    return token in valid_tokens

@app.before_request
def check_authentication():
    # Skip authentication for the Gemini and Data endpoints
    if request.path in ['/gemini', '/gemini_rok', '/endpoint_server', '/fetch_data', '/update_reid_batch']:
        server_logger.info(request.path)
        return
        
    auth_header = request.headers.get('Authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        server_logger.info("Bearer token is missing")
        return jsonify({'message': 'Bearer token is missing'}), 401

    auth_token = auth_header.split(' ')[1]
    if not validate_token(auth_token):
        server_logger.info(f"Invalid Bearer token, {request.path}")
        return jsonify({'message': 'Invalid Bearer token'}), 401


# =====================================================================
# FILE SAVING ENDPOINTS
# =====================================================================

class FootfallServer(Resource):
    def post(self):
        parser = reqparse.RequestParser()  
        parser.add_argument('date_time', required=True, type=str)  
        parser.add_argument('device_serial_id', required=True, type=str)  
        parser.add_argument('store_code', required=True, type=str)  
        parser.add_argument('camera_no', required=True, type=str)  
        parser.add_argument('count', required=True, type=str)  
        parser.add_argument('opp_count', required=True, type=str)  
        parser.add_argument('ignore_count', required=True, type=str)  
        parser.add_argument('interval_detection_count', type=str, default=0)  
        parser.add_argument('extended_count', type=str, default=0)  
        parser.add_argument('extended_ignore_count', type=str, default=0)  
        parser.add_argument('extended_opp_count', type=str, default=0)  

        args = parser.parse_args()  
        curr_time = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')

        rec_data_dict = {
            "curr_time" : curr_time,
            "date_time" : args['date_time'],
            "serial_id" : args['device_serial_id'],
            "client" : args['store_code'],
            "camera_no" : args['camera_no'],
            "count" : args['count'],
            "opp_count" : args['opp_count'],
            "ignore_count" : args['ignore_count'],
            "extended_count" : args['extended_count'],
            "extended_ignore_count" : args['extended_ignore_count'],
            "extended_opp_count" : args['extended_opp_count'],
            "interval_detection_count" : args["interval_detection_count"]
        }

        json_object = json.dumps(rec_data_dict, indent=4)
        saving_json_file_folder_name = os.path.join(footfall_json_data_folder, f"{args['device_serial_id']}__{args['store_code']}", args['camera_no'])
        create_folder(saving_json_file_folder_name)

        json_name = f"{args['date_time'].replace(' ', '_').replace(':', '-')}_{args['camera_no'].replace(' ', '_')}.json"
        with open(os.path.join(saving_json_file_folder_name, json_name), "w") as outfile:
            outfile.write(json_object)

        return jsonify({'curr_datetime' : curr_time, 'message': 'msg received successfully'}), 201

class HeatmapServer(Resource):
    def post(self):
        try:
            imp_msg = request.json
            with data_lock:
                curr_time = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
                imp_msg['curr_time'] = curr_time

                json_object = json.dumps(imp_msg, indent=4)
                saving_json_file_folder_name = os.path.join(heatmap_json_data_folder, imp_msg['device_serial_id'], imp_msg['store_code'], imp_msg['camera_no'].replace(' ', '_'))
                create_folder(saving_json_file_folder_name)
                
                json_name = f"{imp_msg['date_time'].replace(' ', '_').replace(':', '-')}_{imp_msg['camera_no'].replace(' ', '_')}.json"
                with open(os.path.join(saving_json_file_folder_name, json_name), "w") as outfile:
                    outfile.write(json_object)

                return jsonify({'message': 'Tarsyer Server : Data received successfully'}), 200
        except Exception as err:
            return jsonify({'message': f'Error processing message: {str(err)}'}), 500

class GateActivityServer(Resource):
    def post(self):
        try:
            imp_msg = request.json
            with data_lock:
                curr_time = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
                imp_msg['curr_time'] = curr_time

                json_object = json.dumps(imp_msg, indent=4)
                saving_json_file_folder_name = os.path.join(gateactivity_json_data_folder, f"{imp_msg['serial_id']}_{imp_msg['store_code']}")
                create_folder(saving_json_file_folder_name)

                json_name = f"{imp_msg['date_time'].replace(' ', '_').replace(':', '-')}_{imp_msg['store_code']}_{imp_msg['serial_id']}.json"
                with open(os.path.join(saving_json_file_folder_name, json_name), "w") as outfile:
                    outfile.write(json_object)

                return jsonify({'message': 'Data received successfully', 'date_time' : curr_time}), 200
        except Exception as err:
            return jsonify({'message': f'Error processing message: {str(err)}'}), 500

class ROKImagesDataServer(Resource):
    def post(self):
        try:
            imp_msg = request.json
            with data_lock:
                curr_time = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
                imp_msg['curr_time'] = curr_time

                json_object = json.dumps(imp_msg, indent=4)
                saving_json_file_folder_name = os.path.join(rok_json_data_folder, f"{imp_msg['device_serial_id']}_{imp_msg['store_code']}")
                create_folder(saving_json_file_folder_name)

                json_name = f"{imp_msg['date_time'].replace(' ', '_').replace(':', '-')}_{imp_msg['store_code']}_{imp_msg['camera_no']}_{imp_msg['device_serial_id']}.json"
                with open(os.path.join(saving_json_file_folder_name, json_name), "w") as outfile:
                    outfile.write(json_object)

                return jsonify({'message': 'Data received successfully', 'date_time' : curr_time}), 200
        except Exception as err:
            return jsonify({'message': f'Error processing message: {str(err)}'}), 500


# =====================================================================
# GEMINI ENDPOINTS
# =====================================================================

client = genai.Client(api_key=GEMINI_API_KEY)

def generate(file_data, mime_type):
    extension = mimetypes.guess_extension(mime_type) or '.jpg' 
    with tempfile.NamedTemporaryFile(delete=False, suffix=extension) as temp_file:
        temp_file.write(file_data)
        temp_file_path = temp_file.name
    try:
        files = [client.files.upload(file=temp_file_path)]
        model = "gemini-2.0-flash"
        contents = [
            types.Content(
                role="user",
                parts=[
                    types.Part.from_uri(file_uri=files[0].uri, mime_type=mime_type),
                    types.Part.from_text(text="""INSERT_INPUT_HERE"""),
                ],
            ),
        ]
        generate_content_config = types.GenerateContentConfig(
            temperature=0, top_p=0.95, top_k=40, max_output_tokens=8192,
            response_mime_type="text/plain",
            system_instruction=[
                types.Part.from_text(text="""You are a store manager checking for customers entering the store. If you detect a person not wearing a white shirt or a black tshirt or a uniform then please answer with a yes otherwise no. If you see someone in a brown shirt or appear to clean something then answer with a no"""),
            ],
        )
        response_text = client.models.generate_content(model=model, contents=contents, config=generate_content_config)
        return response_text.text
    except Exception as e:
        raise Exception("Error during Gemini generation: " + str(e))
    finally:
        if os.path.exists(temp_file_path):
            os.unlink(temp_file_path)

class GeminiServer(Resource):
    def post(self):
        try:
            if 'file' not in request.files or request.files['file'].filename == '':
                return jsonify({"error": "No file provided"}), 400
            file = request.files['file']
            file_data = file.read()
            mime_type = file.content_type
            gemini_output = generate(file_data, mime_type)
            return jsonify({"response": gemini_output}), 200
        except Exception as e:
            return jsonify({'message': 'Invalid request', 'error': str(e)}), 400

google_genai.configure(api_key=GEMINI_API_KEY)

class GeminiROK2Server(Resource):
    def post(self):
        try:
            imp_msg = request.json
            base64_image = imp_msg.get("base64_image")
            gemini_prompt = imp_msg.get("gemini_prompt")
            
            if not base64_image or not gemini_prompt:
                return jsonify({"error": "Missing required parameters"}), 400
            
            model = google_genai.GenerativeModel('gemini-2.0-flash')
            contents = [{"mime_type": "image/jpeg", "data": base64_image}, gemini_prompt]
            response_obj = model.generate_content(contents)
            
            return jsonify({"response": response_obj.text}), 200
        except Exception as e:
            return jsonify({'error': 'Invalid request', 'details': str(e)}), 400

class EndpointServer(Resource):
    def get(self):
        return jsonify({
            "endpoint": os.environ.get("UPLOAD_ENDPOINT", "http://localhost:5000/upload_json"),
            "api_key": os.environ.get("UPLOAD_API_KEY", "your_api_key"),
            "send_json": True,
            "timestamp": datetime.now().strftime('%Y-%m-%d_%H-%M-%S'),
            "message": "Static IP retrieved successfully"
        }), 200


# =====================================================================
# MONGODB FETCH AND UPDATE ENDPOINTS
# =====================================================================

class FetchData(Resource):
    def get(self):
        try:
            store_code = request.args.get('store_code')
            if not store_code:
                return jsonify({'error': 'Missing store_code query parameter'}), 400
            
            now = datetime.now()
            target_date = now
            if now.hour < 18:
                target_date = now - timedelta(days=3)
            target_date_str = target_date.strftime('%Y-%m-%d')

            query = {
                "store_code": store_code,
                "date_time": {"$regex": f"^{target_date_str}"}
            }
            
            cursor = collection.find(query)
            rows = list(cursor)
            
            for row in rows:
                row['_id'] = str(row['_id'])
                row['id'] = row.get('id', row['_id']) 
                
                for key in ['curr_time', 'date_time', 'created_at']:
                    if key in row and isinstance(row[key], datetime):
                        row[key] = row[key].strftime('%Y-%m-%d %H:%M:%S')

            server_logger.info(f"Fetched {len(rows)} Mongo records for {store_code}")
            
            return jsonify({
                'store_code': store_code,
                'date': target_date_str,
                'count': len(rows),
                'data': rows
            }), 200

        except Exception as e:
            server_logger.error(f'Error fetching Mongo data: {e}')
            return jsonify({'error': 'Failed to fetch data', 'details': str(e)}), 500


class UpdateReidBatch(Resource):
    def post(self):
        try:
            data = request.get_json()
            updates = data.get('updates', [])

            if not updates or not isinstance(updates, list):
                return jsonify({'error': 'Missing or invalid parameters. `updates` array is required.'}), 400

            successful_updates = []
            failed_updates = []
            operations = []

            for update in updates:
                record_id = update.get('id')
                status = update.get('status')
                
                if not status:
                    status = update.get('reid_verified')

                if not record_id or status not in ['valid', 'invalid']:
                    failed_updates.append({'id': record_id, 'error': 'Invalid format'})
                    continue

                try:
                    filter_query = {"_id": ObjectId(record_id)}
                    update_op = {"$set": {"reid_verified": status}}
                    
                    operations.append(UpdateOne(filter_query, update_op))
                    successful_updates.append({'id': record_id, 'status': status})
                    
                except InvalidId:
                    filter_query = {"id": record_id}
                    update_op = {"$set": {"reid_verified": status}}
                    operations.append(UpdateOne(filter_query, update_op))
                    successful_updates.append({'id': record_id, 'status': status})

            if operations:
                result = collection.bulk_write(operations)
                server_logger.info(f"Mongo Bulk Write: {result.modified_count} documents updated.")

            response_data = {
                'message': f'Mongo Batch update completed. Prepared {len(successful_updates)}, Failed {len(failed_updates)}.',
                'successful_updates': successful_updates,
                'failed_updates': failed_updates,
                'total_processed': len(updates)
            }

            return jsonify(response_data), 200

        except Exception as e:
            server_logger.error(f'Error in Mongo batch update: {e}')
            return jsonify({'error': 'Failed to process batch update', 'details': str(e)}), 500

# =====================================================================
# API ROUTING
# =====================================================================

api.add_resource(FootfallServer, '/footfall_server')
api.add_resource(HeatmapServer, '/heatmap_server')
api.add_resource(GateActivityServer, '/gate_activity_server')
api.add_resource(ROKImagesDataServer, '/rok_imaage_server')
api.add_resource(GeminiServer, '/gemini')  
api.add_resource(GeminiROK2Server, '/gemini_rok') 
api.add_resource(EndpointServer, '/endpoint_server') 

# MONGODB API Endpoints
api.add_resource(FetchData, '/fetch_data')
api.add_resource(UpdateReidBatch, '/update_reid_batch')

if __name__ == '__main__':
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    
    # Note: Ensure no other service is using the configured port before starting!
    app.run(host='0.0.0.0', port=SERVER_PORT, threaded=True)
