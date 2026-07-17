# ROK Retail Analytics

A production-ready, distributed computer vision and retail analytics platform engineered for real-time customer footfall counting, uniform verification, person re-identification (ReID) deduplication, and automated daily executive reporting across retail store networks.

---

## Architecture & Capabilities

The system is divided into edge device processing (Raspberry Pi / AI Edge Nodes) and central cloud/server infrastructure:

- **Edge VLM Filtering & Ingestion (`/device`)**: Captures real-time bounding box detections and cropped person images from camera feeds. Uses **Qwen Vision-Language Model (VLM)** APIs (`process_jsons.py`) to verify that entering individuals are customers (filtering out store staff and cleaners based on uniform colors). Extracts local 512-dimensional person feature embeddings (`code_utils.py`) using **PyTorch ResNet50**.
- **HMAC-SHA256 Authenticated Data Sync (`/device/sending_generic_data.py`)**: Central daemon running on a 5-minute cycle (`300s`) that synchronizes all 9 analytics streams (`age_group`, `dwell_time`, `heatmap`, `footfall`, `alert`, `nvr_monitoring`, `gate_activity`, `queue_length`, `reid`) with the centralized server using hardware serial-bound HMAC signatures and automatic retry queues.
- **Asynchronous Server Backend (`/server/server_mongo.py`)**: Flask + `nest_asyncio` backend exposing secure Bearer token-protected ingestion endpoints (`/api/queue_length_upload`, `/api/reid_upload`, `/fetch_data`, etc.) that index incoming JSON payloads into **MongoDB**.
- **Person Re-Identification De-Duplication (`/reid`)**: Solves multi-camera cross-tracking duplicate counts by grouping customer records chronologically by calendar date and computing **Cosine Similarity** across pre-computed person embeddings (`reid_api.py`, `reid_mongo.py`, `reid_device.py`). Matches above threshold (`0.85`) are marked `invalid` while unique visitors are marked `valid`.
- **Automated Executive Reporting (`/server/sending_email.py`)**: Scheduled daily cron job (`schedule` at 06:00 AM) that pulls hourly breakdown footfall numbers and device/DVR uptime percentages from **MySQL**, formats an Excel (`.xlsx`) report (`pandas`), and distributes it via SMTP.

---

## Directory Structure

```
rok-retail-analytics/
├── config/
│   └── config.example.yaml          # Sanitized configuration template for server & DB settings
├── deployment/
│   ├── install_services.sh          # Systemd installer for core analytics services on edge
│   ├── install_heartbeat_services.sh# Systemd installer for heartbeat monitoring services
│   ├── deploy_data_sender.sh        # Deployment script for the generic data sender daemon
│   └── disable_services.sh          # Utility script to safely stop and disable user services
├── device/
│   ├── process_jsons.py             # Edge JSON processor with Qwen VLM + ResNet50 ReID extraction
│   ├── sending_generic_data.py      # HMAC-SHA256 authenticated 9-stream data uploader
│   ├── code_utils.py                # Video recording, footfall saving, and debug display classes
│   └── log_manager.py               # Centralized named file logger utility
├── docs/
│   ├── ARCHITECTURE.md              # Detailed technical architecture & data flow specification
│   └── DEPLOYMENT_GUIDE.md          # Step-by-step setup and operational deployment guide
├── reid/
│   ├── reid_api.py                  # Server-side ReID deduplication engine (HTTP API version)
│   ├── reid_mongo.py                # Server-side ReID deduplication engine (Direct MongoDB version)
│   └── reid_device.py               # Edge-side ReID verification engine with local model loading
├── server/
│   ├── server_mongo.py              # Flask + MongoDB data ingestion backend server
│   └── sending_email.py             # Automated daily footfall Excel report generator & emailer
├── tools/
│   ├── verify_bbox.py               # Interactive OpenCV bounding box visual verification tool
│   ├── test_qwen.py                 # Standalone Qwen VLM API prompt diagnostic tester
│   ├── cross_verify_images.py       # Batch image extraction & VLM cross-verification script
│   └── reid_validation_images.py    # MongoDB query downloader for QA of valid/invalid images
├── .gitignore                       # Standard Git exclusion file for logs, keys, models, and tmp
├── LICENSE                          # MIT License
└── requirements.txt                 # Consolidated Python project dependencies
```

---

## Quick Start & Installation

### 1. Install Dependencies
Clone the repository and install the Python dependencies (`Python 3.9+` required):
```bash
git clone https://github.com/yourusername/rok-retail-analytics.git
cd rok-retail-analytics
pip install -r requirements.txt
```

### 2. Configure Environment Variables
All hardcoded credentials and sensitive tokens have been extracted to environment variables (`.env` supported) or `config.yaml`:

```bash
# Server API & MongoDB
export SERVER_API_TOKEN="your_secure_api_token"
export MONGO_URI="mongodb://user:password@localhost:27017"
export MONGO_DB="rokServer"

# Qwen Vision-Language Model API
export QWEN_API_KEY="your_qwen_api_key"
export QWEN_API_URL="https://kwen.tarsyer.com/v1/chat/completions"

# ReID Model & Thresholds
export REID_MODEL_PATH="/home/pi/model_epoch_180.pt"
export SIMILARITY_THRESHOLD="0.85"

# MySQL Database & Email Reporting
export ROK_DB_HOST="localhost"
export ROK_DB_USER="mysql_user"
export ROK_DB_PASSWORD="mysql_password"
export ROK_DB_NAME="rok_server"
export HEARTBEAT_DB_NAME="5150_server"
export SMTP_SERVER="smtp.gmail.com"
export SENDER_EMAIL="reports@yourdomain.com"
export SENDER_PASSWORD="email_app_password"
export RECIPIENT_EMAILS="team@yourdomain.com"
```

To use a YAML configuration file instead of environment variables, copy the template:
```bash
cp config/config.example.yaml config/config.yaml
```

### 3. Running Services

#### Server Backend (Flask & MongoDB Ingestion)
```bash
cd server
python3 server_mongo.py
```

#### Server-Side ReID De-Duplication Job
```bash
cd reid
python3 reid_mongo.py
```

#### Edge Device Data Sender Daemon (Raspberry Pi)
```bash
cd device
python3 sending_generic_data.py
```

---

## Documentation

For comprehensive technical specifications, operational runbooks, systemd installation details, and hardware requirements, refer to our internal documentation:
- **[System Architecture (docs/ARCHITECTURE.md)](docs/ARCHITECTURE.md)**: Deep dive into the data flow, Qwen VLM filtering logic, ResNet50 embedding structures, and HMAC-SHA256 authentication protocols.
- **[Deployment Guide (docs/DEPLOYMENT_GUIDE.md)](docs/DEPLOYMENT_GUIDE.md)**: Step-by-step instructions for provisioning Raspberry Pi edge nodes, setting up systemd services, and configuring server databases.

---

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
