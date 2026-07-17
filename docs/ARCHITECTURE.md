# ROK Retail Analytics — System Architecture

This document provides a comprehensive overview of the **ROK Retail Analytics System**, a distributed computer vision and data ingestion pipeline engineered for real-time customer behavior monitoring across retail store locations.

---

## 1. High-Level Architecture Overview

The ROK Retail Analytics platform operates across two primary environments:
1. **Edge Devices (Raspberry Pi / Jetson Edge Nodes)** deployed physically within retail stores (`/device`).
2. **Backend Server & Database Infrastructure (Flask / MongoDB / MySQL / Keygen API)** deployed on centralized cloud/on-premise servers (`/server`, `/reid`).

```
+-----------------------------------------------------------------------------------+
|                                 EDGE DEVICE LAYER                                 |
|                                                                                   |
|  +--------------------+       +--------------------+       +-------------------+  |
|  |  Camera Feed (RTSP)| ----> |  Object Detector   | ----> |   Alert Images    |  |
|  +--------------------+       |  (Yolo/Centroid)   |       |  (/tmp/alert_jsons)|  |
|                               +--------------------+       +-------------------+  |
|                                                                      |            |
|                                                                      v            |
|                               +--------------------+       +-------------------+  |
|                               | ReID Feature Extr. | <---- |   JsonProcessor   |  |
|                               | (ResNet50 Local)   |       |  (process_jsons)  |  |
|                               +--------------------+       +-------------------+  |
|                                                                      |            |
|                                                                      v            |
|                                                            +-------------------+  |
|                                                            | Qwen Vision VLM   |  |
|                                                            | (Customer Verify) |  |
|                                                            +-------------------+  |
+----------------------------------------------------------------------|------------+
                                                                       |
                                         +-----------------------------+
                                         | (HMAC-SHA256 Authenticated HTTP POST)
                                         v
+-----------------------------------------------------------------------------------+
|                              BACKEND SERVER LAYER                                 |
|                                                                                   |
|  +-----------------------------------------------------------------------------+  |
|  |                             API Gateway / Nginx                             |  |
|  +-----------------------------------------------------------------------------+  |
|         |                                 |                             |         |
|         v                                 v                             v         |
|  +-----------------------+     +-----------------------+     +-----------------+  |
|  | Generic Receiver API  |     |   ReID De-duplication |     |  Automated      |  |
|  | (Flask + MongoDB)     |     |   (ResNet50 Cosine)   |     |  Email Reports  |  |
|  +-----------------------+     +-----------------------+     +-----------------+  |
|         |                                 |                             |         |
|         +----------------+----------------+                             |         |
|                          |                                              |         |
|                          v                                              v         |
|                 +-----------------+                            +-----------------+  |
|                 | MongoDB / MySQL |                            | SMTP Gateway    |  |
|                 +-----------------+                            +-----------------+  |
+-----------------------------------------------------------------------------------+
```

---

## 2. Core Modules & Data Flow

### A. Device Ingestion & VLM Filtering (`/device`)
- **`process_jsons.py`**: Monitors directory polling queues (`/tmp/all_alert_images` and backup `/home/pi/all_alert_images`) for incoming bounding box JSONs from cameras.
- **Vision-Language Model (Qwen API)**: Before storing or transmitting alerts, cropped person images are sent to a VLM (`kwen.tarsyer.com`) with specific store manager prompts to filter out store employees/cleaners based on uniform colors (e.g., white shirt, black t-shirt, brown cleaning uniform). Only verified customer entries proceed.
- **Local ReID Embedding (`code_utils.py` & ResNet50)**: If verified as a customer, a 512-dimensional feature embedding is extracted using PyTorch ResNet50 (`REID_MODEL_PATH`) and attached to the record (`dwell_times_seconds`) to facilitate downstream deduplication.
- **`sending_generic_data.py`**: A centralized daemon that runs every 5 minutes (`300s`) to securely upload all 9 analytics data streams (`age_group`, `dwell_time`, `heatmap`, `footfall`, `alert`, `nvr_monitoring`, `gate_activity`, `queue_length`, `reid`) using **HMAC-SHA256 signatures** tied to the device's hardware serial ID.

### B. Server Backend & Data Storage (`/server`)
- **`server_mongo.py`**: An asynchronous Flask server (`nest_asyncio` enabled) exposing secure endpoints (`/api/queue_length_upload`, `/api/reid_upload`, `/fetch_data`, etc.). It verifies `Authorization: Bearer <token>` headers, extracts image base64 bytes into localized disk directories (`/datadrive/client_data/...`), and inserts indexed JSON documents into MongoDB (`MONGO_URI`).
- **`sending_email.py`**: A daily cron job (`schedule` at 06:00 AM) that aggregates multi-store footfall data from MySQL (`ROK_DB_NAME`), joins it with IoT device/DVR uptime metrics (`HEARTBEAT_DB_NAME`), formats an executive spreadsheet report (`pandas` + `openpyxl`), and emails it via SMTP with custom formatting.

### C. Person Re-Identification & De-Duplication (`/reid`)
Because cameras may capture the same customer multiple times across different zones or timestamps, the pipeline applies vector similarity matching:
- **`reid_api.py` / `reid_mongo.py`**: Runs on the server to partition records by calendar date (`%Y-%m-%d`) and compute **Cosine Similarity** (`np.dot(emb1, emb2)`) across person embeddings. Matches exceeding `SIMILARITY_THRESHOLD` (default `0.85`) are marked `invalid` (duplicate), while unique detections are marked `valid`.
- **`reid_device.py`**: Edge-side variant scheduled twice daily (morning and evening windows) that downloads pending records, runs ResNet50 inference locally on the Pi, and pushes batch verification updates back to the API bridge.

### D. Utility & Verification Tools (`/tools`)
- **`verify_bbox.py`**: Local OpenCV visualization utility for manual QA of camera bounding box alignments (`raw ratios` vs `pixel coordinates`).
- **`test_qwen.py` & `cross_verify_images.py`**: Diagnostic batch runners that decode base64 images from debugging queues and evaluate VLM accuracy against custom prompt parameters.
- **`reid_validation_images.py`**: Downloads processed `valid`/`invalid` images from MongoDB into structured directories (`./reid_validation_images/valid` and `./reid_validation_images/invalid`) for audit workflows.

---

## 3. Security & Authentication Model

1. **HMAC-SHA256 Device Registration**:
   - Edge devices do not store hardcoded passwords. Upon first boot, `sending_generic_data.py` queries `/keygen/generate_client_key` with a bootstrap token and hardware serial ID (`/sys/firmware/devicetree/base/serial-number`).
   - The server issues a unique `secret_key` saved securely to `/home/pi/retail_bootstrap_ui/ui/data/heartbeat_config.json` (chmod `0600`).
   - Every POST request includes headers: `X-Client-ID`, `X-Timestamp`, and `X-Signature = HMAC_SHA256(client_id + timestamp + json_body, secret_key)`.
2. **Bearer Token API Access**:
   - HTTP server endpoints check for `Authorization: Bearer <API_TOKEN>` loaded from `SERVER_API_TOKEN` in the environment (`config.yaml` overrides).
3. **Directory Isolation**:
   - Temporary frames are written to RAM disks (`/tmp/`) to protect SD card write cycles on Raspberry Pi edge nodes before being batched and synced.
