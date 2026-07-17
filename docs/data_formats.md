# ROK Retail Analytics — Data Formats & JSON Schemas

This document defines the exact JSON schemas and data structures expected by the backend ingestion API (`/server/server_mongo.py`) and transmitted by the edge device sender (`/device/sending_generic_data.py`).

---

## 1. Overview & Formatting Rules

Each JSON file written to the local `/tmp/` queue directories must adhere strictly to the schemas defined below. 

### Universal Schema Rules
- **`date_time`**: Must strictly be formatted as `"YYYY-MM-DD HH:MM:SS"` (24-hour timestamp).
- **`camera_no`**: Must strictly be an **integer** (e.g. `1` or `2`, never `"ChannelNo01"` or `"Cam1"`).
- **`device_serial_id`**: String matching the Raspberry Pi hardware serial (`/sys/firmware/devicetree/base/serial-number`).
- **`store_code`**: Unique string identifier for the store location (e.g., `"ABT"`, `"ETC"`).

---

## 2. Ingestion Endpoints & Local Queue Folders

| Data Stream | Local Queue Folder (`tmp_folder`) | Local Retry Folder (`pending_folder`) | Server Endpoint (`endpoint`) |
| :--- | :--- | :--- | :--- |
| **Age Group** | `/tmp/age_group_jsons/` | `/home/pi/pending_data/age_group_jsons/` | `/api/age_group_upload` |
| **Dwell Time** | `/tmp/dwell_time_output_json/` | `/home/pi/pending_data/dwell_time_output_json/` | `/api/dwell_time_upload` |
| **Heatmap** | `/tmp/heatmap_storage/` | `/home/pi/pending_data/heatmap_storage/` | `/api/heatmap_upload` |
| **Footfall** | `/tmp/footfall_storage/` | `/home/pi/pending_data/footfall_storage/` | `/api/footfall_upload` |
| **Alert** | `/tmp/alert_json/` | `/home/pi/pending_data/alert_json/` | `/api/alert_upload` |
| **NVR Monitoring** | `/tmp/nvr_storage/` | `/home/pi/pending_data/nvr_storage/` | `/api/nvr_monitoring_upload` |
| **Gate Activity** | `/tmp/gate_activity_json/` | `/home/pi/pending_data/gate_activity_json/` | `/api/gate_activity_upload` |
| **Queue Length** | `/tmp/queue_length_json/` | `/home/pi/pending_data/queue_length_json/` | `/api/queue_length_upload` |
| **ReID** | `/tmp/reid_storage/` | `/home/pi/pending_data/reid_storage/` | `/api/reid_upload` |

---

## 3. JSON Schemas by Data Type

### 1. Age Group (`age_group`)
```json
{
  "filename": "store_ABT_cam1_2026-05-27_10-15-00.jpg",
  "age_group": "25-34",
  "gender": "male",
  "date_time": "2026-05-27 10:15:00",
  "store_code": "ABT",
  "camera_no": 1,
  "device_serial_id": "10000000abc12345"
}
```

### 2. Dwell Time (`dwell_time`)
```json
{
  "date_time": "2026-05-27 10:15:00",
  "store_code": "ABT",
  "camera_no": 1,
  "device_serial_id": "10000000abc12345",
  "staff_stats": {
    "total_staff_excluded": 3
  },
  "matches": [
    {
      "match_id": 101,
      "gender": "female",
      "entry_filename": "entry_101.jpg",
      "entry_time": "2026-05-27 10:02:15",
      "exit_filename": "exit_101.jpg",
      "exit_time": "2026-05-27 10:14:30",
      "similarity_score": 0.912,
      "time_difference_seconds": 735.0,
      "time_difference_formatted": "12m 15s"
    }
  ]
}
```

### 3. Heatmap (`heatmap`)
```json
{
  "date_time": "2026-05-27 10:15:00",
  "store_code": "ABT",
  "store_location": "Ambattur",
  "camera_no": 1,
  "device_serial_id": "10000000abc12345",
  "count": {
    "male": 12,
    "female": 15,
    "child": 2,
    "staff": 4
  },
  "person_bbox_list": {
    "male": [[100, 150, 200, 400], [220, 180, 310, 450]],
    "female": [[50, 60, 140, 320]],
    "child": [[300, 320, 360, 480]],
    "staff": [[400, 100, 480, 390]]
  }
}
```

### 4. Footfall (`footfall`)
```json
{
  "date_time": "2026-05-27 10:15:00",
  "device_serial_id": "10000000abc12345",
  "store_code": "ABT",
  "camera_no": 1,
  "count_male": 45,
  "count_female": 52,
  "count_staff": 8,
  "count_child": 5,
  "opp_count_male": 42,
  "opp_count_female": 50,
  "opp_count_staff": 8,
  "opp_count_child": 5,
  "fps": 15.2
}
```

### 5. Alert (`alert`)
```json
{
  "date_time": "2026-05-27 10:15:00",
  "device_serial_id": "10000000abc12345",
  "store_code": "ABT",
  "camera_no": 1,
  "explanation": "Person entered store without required uniform shirt",
  "alert_type": "uniform_violation",
  "response": "valid",
  "image_byte_str": "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDA..."
}
```

### 6. NVR Monitoring (`nvr_monitoring`)
```json
{
  "date_time": "2026-05-27 10:15:00",
  "device_serial_id": "10000000abc12345",
  "store_code": "ABT",
  "nvr_ip": "192.168.1.100",
  "nvr_username": "admin",
  "nvr_password": "sanitized_or_env_referenced",
  "stream_type": "main",
  "camera_no": 1,
  "resolution": "1920x1080",
  "fps": 25.0,
  "codec": "h264",
  "image_byte_str": "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDA..."
}
```

### 7. Gate Activity (`gate_activity`)
```json
{
  "date_time": "2026-05-27 10:15:00",
  "store_code": "ABT",
  "device_serial_id": "10000000abc12345",
  "nvr_ip": "192.168.1.100",
  "camera_no": 1,
  "type": "entry_gate",
  "footfall_count": "15",
  "gate_status": "open",
  "image_byte_str": "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDA..."
}
```

### 8. Queue Length & ReID Dwell (`queue_length`)
*Note: This is the primary schema generated by `process_jsons.py` after Qwen VLM validation and ResNet50 embedding extraction.*
```json
{
  "date_time": "2026-05-27 10:15:00",
  "store_code": "ABT",
  "device_serial_id": "10000000abc12345",
  "camera_no": 1,
  "alert_type": "pending",
  "person_detections": [[120, 80, 240, 380]],
  "avg_wait_time": 45.5,
  "dwell_times_seconds": [0.0124, -0.0451, 0.0892, 0.1102, "... (512-dim ResNet50 embedding vector) ..."],
  "image_byte_str": "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDA..."
}
```

### 9. ReID (`reid`)
```json
{
  "date_time": "2026-05-27 10:15:00",
  "store_code": "ABT",
  "store_location": "Ambattur",
  "camera_no": 1,
  "device_serial_id": "10000000abc12345",
  "gender": {
    "male": ["person_uuid_1", "person_uuid_2"],
    "female": ["person_uuid_3"],
    "child": [],
    "staff": []
  },
  "person_bbox_list": {
    "person_uuid_1": [[100, 150, 200, 400]],
    "person_uuid_2": [[220, 180, 310, 450]],
    "person_uuid_3": [[50, 60, 140, 320]]
  }
}
```

---

## 4. Error Handling & Validation Failures

The backend Flask server enforces schema validity. If an uploaded JSON payload has missing required fields or incorrect data types (e.g. `camera_no` as a string instead of integer), the server responds with **HTTP 422 Unprocessable Entity** and exact validation trace errors in the response body.

The `sending_generic_data.py` sender logs these validation errors directly to `/tmp/generic_data_sender.log` and automatically routes rejected files to `/home/pi/pending_data/...` for subsequent cycle retries or inspection.
