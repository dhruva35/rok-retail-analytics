# ROK Retail Analytics — Deployment Guide

This guide details the steps required to configure, deploy, and maintain the **ROK Retail Analytics** platform across both edge device hardware (Raspberry Pi) and centralized cloud/on-premise servers.

---

## 1. Prerequisites

### System Requirements
- **Edge Devices**: Raspberry Pi 4 (4GB/8GB RAM recommended) running Raspberry Pi OS / Ubuntu 20.04+ (ARM64). PyTorch (`torch`, `torchvision`) and OpenCV must be installed.
- **Server Infrastructure**: Ubuntu 20.04/22.04 LTS x86_64 server with Python 3.9+, MongoDB 5.0+, and MySQL 8.0+.
- **Network**: HTTPS outbound connectivity (Port 443) from edge devices to `kwen.tarsyer.com` and `database.tarsyer.com`.

### Python Dependencies
Install all required libraries using the consolidated `requirements.txt`:
```bash
pip install -r requirements.txt
```

---

## 2. Server Configuration & Deployment

### Step 1: Environment Setup
All hardcoded credentials have been removed in favor of environment variables or configuration files. Create a `.env` file or export the following environment variables on your server:

```bash
# Flask & Security
export FLASK_PORT=5101
export SERVER_API_TOKEN="your_secure_server_api_token"

# MongoDB Database
export MONGO_URI="mongodb://username:password@localhost:27017"
export MONGO_DB="rokServer"

# MySQL Database (For Footfall & Heartbeat Reports)
export ROK_DB_HOST="localhost"
export ROK_DB_USER="mysql_user"
export ROK_DB_PASSWORD="mysql_password"
export ROK_DB_NAME="rok_server"
export HEARTBEAT_DB_NAME="5150_server"

# SMTP Email Configuration (For Daily Reports)
export SMTP_SERVER="smtp.gmail.com"
export SMTP_PORT=587
export SENDER_EMAIL="reports@yourdomain.com"
export SENDER_PASSWORD="email_app_password"
export RECIPIENT_EMAILS="manager1@domain.com,manager2@domain.com"
```

Alternatively, copy `config/config.example.yaml` to `config.yaml` and update the values:
```bash
cp config/config.example.yaml config/config.yaml
```

### Step 2: Running the Flask Backend Server
To start the primary asynchronous data receiver:
```bash
cd server
python3 server_mongo.py
```
For production, run under `gunicorn` or `supervisord` behind an Nginx reverse proxy.

### Step 3: Starting the ReID De-Duplication Engine
To run the hourly ReID deduplication cron service (API or direct MongoDB version):
```bash
cd reid
export STORE_CODE="ABT"
export SIMILARITY_THRESHOLD="0.85"

# Option A: Direct MongoDB connection (Recommended for co-located server)
python3 reid_mongo.py

# Option B: HTTP API connection
python3 reid_api.py
```

### Step 4: Starting the Daily Email Scheduler
```bash
cd server
python3 sending_email.py
```
This runs continuously and triggers at `06:00 AM` local server time every day.

---

## 3. Edge Device (Raspberry Pi) Deployment

### Step 1: Directory Preparation
Ensure the standard directory structure exists on the Raspberry Pi:
```bash
sudo mkdir -p /tmp/all_alert_images /home/pi/all_alert_images /tmp/debug_images /tmp/queue_length_json
sudo mkdir -p /home/pi/pending_data/{age_group_jsons,dwell_time_output_json,heatmap_storage,footfall_storage,alert_json,nvr_storage,gate_activity_json,queue_length_json,reid_storage}
```

### Step 2: Environment Setup on Edge
Add the following variables to `/etc/environment` or your systemd service environment definitions:
```bash
export QWEN_API_KEY="your_qwen_vlm_api_key"
export QWEN_API_URL="https://kwen.tarsyer.com/v1/chat/completions"
export REID_MODEL_PATH="/home/pi/model_epoch_180.pt"
export GENERIC_DATA_SERVER_URL="https://database.tarsyer.com/generic"
```

### Step 3: Installing & Starting Systemd Services
The repository includes automated shell scripts in `/deployment` to install systemd service definitions:

```bash
cd deployment

# 1. Install core analytics services (camera, detector, embed, sending_generic_data)
chmod +x install_services.sh
./install_services.sh

# 2. Install heartbeat services
chmod +x install_heartbeat_services.sh
./install_heartbeat_services.sh

# 3. Deploy/update just the data sender daemon
chmod +x deploy_data_sender.sh
./deploy_data_sender.sh
```

### Step 4: Verifying Device Operation
Check service logs using `journalctl` or inspect the central log output:
```bash
# Check generic data sender logs
tail -f /tmp/generic_data_sender.log

# Check VLM filtering / Qwen API logs
tail -f /tmp/logs/gemini.log

# Check ReID model logs
tail -f /tmp/logs/reid.log
```

---

## 4. Troubleshooting & Maintenance

- **API Disconnection on Device**: If `kwen.tarsyer.com` is unreachable, `process_jsons.py` automatically moves frames from `/tmp/all_alert_images` to `/home/pi/all_alert_images` (SD card backup) and resumes processing automatically once network connectivity is restored.
- **HMAC Authentication Failures**: If `sending_generic_data.py` logs `HTTP 401/403`, verify `/home/pi/retail_bootstrap_ui/ui/data/heartbeat_config.json` contains valid registration tokens or delete the existing `secret_key_file` to trigger automatic device re-registration with the keygen server.
- **Disabling Services**: To stop and disable all background analytics services on an edge device during maintenance:
  ```bash
  cd deployment
  chmod +x disable_services.sh
  ./disable_services.sh
  ```
