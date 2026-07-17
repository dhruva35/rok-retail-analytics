#!/usr/bin/env python3
"""
Generic Data Sender for RPI Devices
Sends all retail analytics data to the generic receiving server.
Uses HMAC-SHA256 authentication (same keys as heartbeat registration).
Auto-registers with keygen server if no secret key is found.
Runs all 9 data types on a 5-minute cycle.

Environment Variables Required:
  GENERIC_DATA_SERVER_URL — Base URL for generic data receiver (default: https://database.tarsyer.com/generic)
  HEARTBEAT_CONFIG_PATH   — Path to heartbeat config JSON (default: /home/pi/retail_bootstrap_ui/ui/data/heartbeat_config.json)

Data types handled:
  - age_group
  - dwell_time
  - heatmap
  - footfall
  - alert
  - nvr_monitoring
  - gate_activity
  - queue_length
  - reid
"""

import os
import json
import glob
import hmac
import hashlib
import subprocess
import logging
import time
import requests
import shutil
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from datetime import datetime

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# =====================================================================================
# Constants (loaded from environment)
# =====================================================================================

HEARTBEAT_CONFIG_PATH    = os.environ.get('HEARTBEAT_CONFIG_PATH', '/home/pi/retail_bootstrap_ui/ui/data/heartbeat_config.json')
REGISTRATION_RETRY_DELAY = 300   # 5 minutes

BASE_SERVER_URL = os.environ.get('GENERIC_DATA_SERVER_URL', "https://database.tarsyer.com/generic")

# =====================================================================================
# HMAC Signature (byte-identical to heartbeat server's auth_utils)
# =====================================================================================

def create_hmac_signature(client_id: str, timestamp: str, body: Dict, secret_key: str) -> str:
    """
    Create HMAC-SHA256 signature for request authentication.
    Byte-identical to heartbeat server's auth_utils.create_hmac_signature.
    """
    body_str  = json.dumps(body, sort_keys=True, separators=(',', ':'))
    message   = f"{client_id}{timestamp}{body_str}"
    signature = hmac.new(
        secret_key.encode('utf-8'),
        message.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return signature


# =====================================================================================
# Authentication Manager
# =====================================================================================

class AuthenticationManager:
    """Handles device registration and secret key management."""

    def __init__(self, heartbeat_config: Dict):
        self.secret_key_file    = heartbeat_config['registration']['secret_key_file']
        self.registration_token = heartbeat_config['registration']['token']
        self.keygen_url = f"{heartbeat_config['server']['base_url']}/keygen/generate_client_key"
        self.verify_ssl = heartbeat_config['server']['verify_ssl']
        self.timeout    = heartbeat_config['server']['request_timeout']

    def _ensure_secret_directory(self) -> bool:
        """Create secret key directory if it does not exist."""
        try:
            directory = os.path.dirname(self.secret_key_file)
            if directory and not os.path.exists(directory):
                os.makedirs(directory, mode=0o700)
                logging.info(f"Created secret key directory: {directory}")
            return True
        except Exception as e:
            logging.error(f"Failed to create secret directory: {e}")
            return False

    def load_secret_key(self) -> Optional[str]:
        """Load secret key from file."""
        try:
            if not os.path.exists(self.secret_key_file):
                return None
            with open(self.secret_key_file, 'r') as f:
                secret_key = f.read().strip()
            if not secret_key:
                logging.error("Secret key file is empty")
                return None
            logging.info(f"Loaded secret key from {self.secret_key_file}")
            return secret_key
        except Exception as e:
            logging.error(f"Error loading secret key: {e}")
            return None

    def save_secret_key(self, secret_key: str) -> bool:
        """Save secret key to file with restricted permissions."""
        try:
            if not self._ensure_secret_directory():
                return False
            with open(self.secret_key_file, 'w') as f:
                f.write(secret_key)
            os.chmod(self.secret_key_file, 0o600)
            logging.info(f"Secret key saved to {self.secret_key_file}")
            return True
        except Exception as e:
            logging.error(f"Error saving secret key: {e}")
            return False

    @staticmethod
    def get_hardware_serial() -> Optional[str]:
        """Get Raspberry Pi hardware serial number."""
        try:
            result = subprocess.run(
                ['cat', '/sys/firmware/devicetree/base/serial-number'],
                capture_output=True, text=True, check=True
            )
            serial = result.stdout.replace('\x00', '').strip()
            return serial if serial else None
        except Exception as e:
            logging.warning(f"Could not read hardware serial: {e}")
            return None

    def register_device(self, store_code: str, project_name: str) -> Optional[str]:
        """
        Register device with keygen server to obtain a secret key.
        """
        logging.info("Starting device registration...")

        serial_id = self.get_hardware_serial()
        if not serial_id:
            logging.error("Could not get hardware serial ID for registration")
            return None

        registration_data = {
            "serial_id": serial_id,
            "device_info": {
                "store_code":        store_code,
                "project_name":      project_name,
                "device_type":       "Raspberry Pi",
                "registration_time": datetime.now().isoformat() + 'Z'
            }
        }

        try:
            response = requests.post(
                self.keygen_url,
                headers={
                    "Authorization": f"Bearer {self.registration_token}",
                    "Content-Type":  "application/json"
                },
                json=registration_data,
                timeout=self.timeout,
                verify=self.verify_ssl
            )

            if response.status_code == 201:
                data       = response.json()
                secret_key = data.get('secret_key')
                logging.info("Device registration successful!")
                logging.info(f"Client ID    : {data.get('client_id')}")
                logging.info(f"Registered At: {data.get('registered_at')}")
                if self.save_secret_key(secret_key):
                    return secret_key
                logging.error("Failed to save secret key after registration")
                return None

            elif response.status_code == 409:
                logging.warning("Device already registered — loading existing key")
                return self.load_secret_key()

            else:
                logging.error(f"Registration failed: HTTP {response.status_code}")
                try:
                    err = response.json()
                    logging.error(f"Server message: {err.get('message', 'Unknown error')}")
                except Exception:
                    logging.error(f"Response body: {response.text}")
                return None

        except requests.exceptions.Timeout:
            logging.error("Registration request timed out")
            return None
        except requests.exceptions.ConnectionError:
            logging.error(f"Could not connect to registration server: {self.keygen_url}")
            return None
        except Exception as e:
            logging.error(f"Error during registration: {e}")
            return None


# =====================================================================================
# Generic Data Sender
# =====================================================================================

class GenericDataSender:
    """
    Unified data sender for all retail analytics data types.
    Authenticates using HMAC-SHA256 (heartbeat registration keys).
    Runs all 9 data types on a 5-minute cycle.
    Retries failed files from the pending directory on every cycle.
    """

    DATA_TYPES = {
        'age_group': {
            'endpoint':       '/api/age_group_upload',
            'tmp_folder':     '/tmp/age_group_jsons/',
            'pending_folder': '/home/pi/pending_data/age_group_jsons/'
        },
        'dwell_time': {
            'endpoint':       '/api/dwell_time_upload',
            'tmp_folder':     '/tmp/dwell_time_output_json/',
            'pending_folder': '/home/pi/pending_data/dwell_time_output_json/'
        },
        'heatmap': {
            'endpoint':       '/api/heatmap_upload',
            'tmp_folder':     '/tmp/heatmap_storage/',
            'pending_folder': '/home/pi/pending_data/heatmap_storage/'
        },
        'footfall': {
            'endpoint':       '/api/footfall_upload',
            'tmp_folder':     '/tmp/footfall_storage/',
            'pending_folder': '/home/pi/pending_data/footfall_storage/'
        },
        'alert': {
            'endpoint':       '/api/alert_upload',
            'tmp_folder':     '/tmp/alert_json/',
            'pending_folder': '/home/pi/pending_data/alert_json/'
        },
        'nvr_monitoring': {
            'endpoint':       '/api/nvr_monitoring_upload',
            'tmp_folder':     '/tmp/nvr_storage/',
            'pending_folder': '/home/pi/pending_data/nvr_storage/'
        },
        'gate_activity': {
            'endpoint':       '/api/gate_activity_upload',
            'tmp_folder':     '/tmp/gate_activity_json/',
            'pending_folder': '/home/pi/pending_data/gate_activity_json/'
        },
        'queue_length': {
            'endpoint':       '/api/queue_length_upload',
            'tmp_folder':     '/tmp/queue_length_json/',
            'pending_folder': '/home/pi/pending_data/queue_length_json/'
        },
        'reid': {
            'endpoint':       '/api/reid_upload',
            'tmp_folder':     '/tmp/reid_storage/',
            'pending_folder': '/home/pi/pending_data/reid_storage/'
        }
    }

    CYCLE_INTERVAL   = 300   # 5 minutes
    REQUEST_TIMEOUT  = 60    # seconds per HTTP request
    INTER_FILE_DELAY = 0.5   # seconds between consecutive file uploads

    def __init__(self):
        self._setup_logging()
        self._setup_directories()

        self.heartbeat_config = self._load_heartbeat_config()

        self.client_id:    Optional[str]               = None
        self.secret_key:   Optional[str]               = None
        self.auth_manager: Optional[AuthenticationManager] = None
        self._initialize_authentication()

        # Per-type cumulative stats
        self.stats: Dict[str, Dict[str, int]] = {
            dt: {'uploaded': 0, 'failed': 0}
            for dt in self.DATA_TYPES
        }

        logging.info("=" * 80)
        logging.info("GENERIC DATA SENDER INITIALIZED")
        logging.info("=" * 80)
        logging.info(f"Server    : {BASE_SERVER_URL}")
        logging.info(f"Client ID : {self.client_id}")
        logging.info(f"Auth      : HMAC-SHA256")
        logging.info(f"Cycle     : every {self.CYCLE_INTERVAL}s (5 minutes)")
        for dt, cfg in self.DATA_TYPES.items():
            logging.info(
                f"  [{dt}]  tmp={cfg['tmp_folder']}  "
                f"pending={cfg['pending_folder']}"
            )
        logging.info("=" * 80)

    def _setup_logging(self):
        """Rotating file logger + console output."""
        log_dir  = '/tmp/'
        log_file = os.path.join(log_dir, 'generic_data_sender.log')
        Path(log_dir).mkdir(parents=True, exist_ok=True)

        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,   # 10 MB
            backupCount=2
        )
        file_handler.setFormatter(
            logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        )

        console_handler = logging.StreamHandler()
        console_handler.setFormatter(
            logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        )

        logging.basicConfig(
            level=logging.INFO,
            handlers=[file_handler, console_handler]
        )

    def _setup_directories(self):
        """Create all tmp and pending directories if they do not exist."""
        Path('/home/pi/pending_data/').mkdir(parents=True, exist_ok=True)

        for dt, cfg in self.DATA_TYPES.items():
            Path(cfg['tmp_folder']).mkdir(parents=True, exist_ok=True)
            Path(cfg['pending_folder']).mkdir(parents=True, exist_ok=True)

        logging.info("All directories verified / created")

    def _load_heartbeat_config(self) -> Dict:
        """Load heartbeat config for HMAC registration settings."""
        if not os.path.exists(HEARTBEAT_CONFIG_PATH):
            raise FileNotFoundError(
                f"Heartbeat config not found: {HEARTBEAT_CONFIG_PATH}"
            )
        with open(HEARTBEAT_CONFIG_PATH, 'r') as f:
            config = json.load(f)
        logging.info(f"Loaded heartbeat config from {HEARTBEAT_CONFIG_PATH}")
        return config

    def _initialize_authentication(self) -> bool:
        """Load or register for a secret key."""
        logging.info("Initializing authentication...")
        self.auth_manager = AuthenticationManager(self.heartbeat_config)

        self.secret_key = self.auth_manager.load_secret_key()

        if not self.secret_key:
            logging.warning("No secret key found — registering device...")
            self.secret_key = self.auth_manager.register_device(
                store_code=self.heartbeat_config.get('store_code', 'UNKNOWN'),
                project_name=self.heartbeat_config.get('project_name', 'generic')
            )
            if not self.secret_key:
                logging.error("Device registration failed. Will retry on next cycle.")
                return False

        self.client_id = AuthenticationManager.get_hardware_serial()
        if not self.client_id:
            logging.error("Could not read hardware serial ID")
            return False

        logging.info("Authentication initialized successfully")
        return True

    def _retry_authentication(self) -> bool:
        """Re-attempt authentication after a 401/403 response."""
        logging.warning(
            f"Auth failure detected — retrying in {REGISTRATION_RETRY_DELAY}s..."
        )
        time.sleep(REGISTRATION_RETRY_DELAY)
        return self._initialize_authentication()

    def _build_auth_headers(self, body: Dict) -> Dict[str, str]:
        """Build HMAC-SHA256 authentication headers for a specific request body."""
        timestamp = datetime.now().isoformat()
        signature = create_hmac_signature(
            self.client_id, timestamp, body, self.secret_key
        )
        return {
            'Content-Type': 'application/json',
            'X-Client-ID':  self.client_id,
            'X-Timestamp':  timestamp,
            'X-Signature':  signature
        }

    def _get_files(self, directory: str) -> List[str]:
        """Return sorted list of JSON files in a directory."""
        files = glob.glob(os.path.join(directory, '*.json'))
        files.sort()
        return files

    def _move_to_pending(self, file_path: str, pending_dir: str, data_type: str):
        """Move a failed file to the pending directory for retry next cycle."""
        try:
            dest = os.path.join(pending_dir, os.path.basename(file_path))
            if os.path.exists(dest):
                name, ext = os.path.splitext(os.path.basename(file_path))
                dest = os.path.join(pending_dir, f"{name}_{int(time.time())}{ext}")
            shutil.move(file_path, dest)
            logging.info(
                f"[PENDING] [{data_type}] {os.path.basename(file_path)} "
                f"→ pending for retry"
            )
        except Exception as e:
            logging.error(
                f"[ERROR] [{data_type}] Could not move "
                f"{os.path.basename(file_path)} to pending: {e}"
            )
            try:
                os.remove(file_path)
                logging.warning(
                    f"[DELETED] [{data_type}] Deleted after failed move: "
                    f"{os.path.basename(file_path)}"
                )
            except Exception as del_e:
                logging.error(
                    f"[ERROR] [{data_type}] Could not delete either: {del_e}"
                )

    def _upload_file(
        self,
        file_path: str,
        data_type: str,
        is_pending: bool = False
    ) -> bool:
        """Upload a single JSON file to the server."""
        cfg          = self.DATA_TYPES[data_type]
        url          = BASE_SERVER_URL + cfg['endpoint']
        pending_dir  = cfg['pending_folder']
        filename     = os.path.basename(file_path)
        source_label = "PENDING" if is_pending else "NEW"

        if not self.client_id or not self.secret_key:
            logging.error(
                f"[SKIP] [{data_type}] {filename} — authentication not ready"
            )
            if not is_pending:
                self._move_to_pending(file_path, pending_dir, data_type)
            self.stats[data_type]['failed'] += 1
            return False

        try:
            with open(file_path, 'r') as f:
                data = json.load(f)

            logging.info(f"[UPLOAD] [{data_type}] [{source_label}] {filename}")

            headers  = self._build_auth_headers(data)
            response = requests.post(
                url,
                headers=headers,
                json=data,
                timeout=self.REQUEST_TIMEOUT,
                verify=False
            )

            if response.status_code == 200:
                resp_data = response.json()
                if resp_data.get('status') == 'success':
                    logging.info(
                        f"[SUCCESS] [{data_type}] {filename} uploaded successfully"
                    )
                    os.remove(file_path)
                    self.stats[data_type]['uploaded'] += 1
                    return True
                else:
                    logging.warning(
                        f"[WARNING] [{data_type}] {filename} — "
                        f"server returned non-success: {resp_data}"
                    )
                    if not is_pending:
                        self._move_to_pending(file_path, pending_dir, data_type)
                    self.stats[data_type]['failed'] += 1
                    return False

            elif response.status_code in (401, 403):
                logging.error(
                    f"[AUTH ERROR] [{data_type}] {filename} — "
                    f"HTTP {response.status_code}. Re-authenticating..."
                )
                if self._retry_authentication():
                    logging.info(
                        f"[RETRY] [{data_type}] Re-attempting upload for {filename}"
                    )
                    headers    = self._build_auth_headers(data)
                    retry_resp = requests.post(
                        url,
                        headers=headers,
                        json=data,
                        timeout=self.REQUEST_TIMEOUT,
                        verify=False
                    )
                    if retry_resp.status_code == 200:
                        retry_data = retry_resp.json()
                        if retry_data.get('status') == 'success':
                            logging.info(
                                f"[SUCCESS] [{data_type}] {filename} uploaded on retry"
                            )
                            os.remove(file_path)
                            self.stats[data_type]['uploaded'] += 1
                            return True

                if not is_pending:
                    self._move_to_pending(file_path, pending_dir, data_type)
                self.stats[data_type]['failed'] += 1
                return False

            else:
                extra_details = ""
                try:
                    err_json = response.json()
                    if "detail" in err_json:
                        detail_msg = json.dumps(err_json["detail"])
                        extra_details = f" - Validation Error: {detail_msg}"
                    else:
                        extra_details = f" - Response: {json.dumps(err_json)}"
                except Exception:
                    pass

                logging.error(
                    f"[ERROR] [{data_type}] {filename} — HTTP {response.status_code}{extra_details}"
                )
                if not is_pending:
                    self._move_to_pending(file_path, pending_dir, data_type)
                self.stats[data_type]['failed'] += 1
                return False

        except requests.Timeout:
            logging.error(f"[TIMEOUT] [{data_type}] {filename} — request timed out")
            if not is_pending:
                self._move_to_pending(file_path, pending_dir, data_type)
            self.stats[data_type]['failed'] += 1
            return False

        except json.JSONDecodeError:
            logging.error(
                f"[BAD JSON] [{data_type}] {filename} — invalid JSON, deleting"
            )
            try:
                os.remove(file_path)
            except Exception as e:
                logging.error(
                    f"[ERROR] [{data_type}] Could not delete bad JSON {filename}: {e}"
                )
            self.stats[data_type]['failed'] += 1
            return False

        except Exception as e:
            logging.error(f"[ERROR] [{data_type}] {filename} — {e}")
            if not is_pending:
                self._move_to_pending(file_path, pending_dir, data_type)
            self.stats[data_type]['failed'] += 1
            return False

    def _process_data_type(self, data_type: str):
        """Process one data type."""
        cfg           = self.DATA_TYPES[data_type]
        pending_files = self._get_files(cfg['pending_folder'])
        new_files     = self._get_files(cfg['tmp_folder'])

        if not pending_files and not new_files:
            return

        if pending_files:
            logging.info(
                f"[{data_type}] Retrying {len(pending_files)} pending file(s)"
            )
            for file_path in pending_files:
                self._upload_file(file_path, data_type, is_pending=True)
                time.sleep(self.INTER_FILE_DELAY)

        if new_files:
            logging.info(
                f"[{data_type}] Uploading {len(new_files)} new file(s)"
            )
            for file_path in new_files:
                self._upload_file(file_path, data_type, is_pending=False)
                time.sleep(self.INTER_FILE_DELAY)

    def _log_pending_counts(self):
        """Log pending file counts across all types."""
        total = 0
        for dt, cfg in self.DATA_TYPES.items():
            count = len(self._get_files(cfg['pending_folder']))
            if count > 0:
                logging.info(f"[PENDING] [{dt}] {count} file(s) awaiting retry")
                total += count
        if total > 0:
            logging.info(f"[PENDING] Total pending across all types: {total}")

    def _log_cycle_stats(self):
        """Log cumulative upload/fail stats for all data types."""
        logging.info("-" * 60)
        logging.info("CUMULATIVE STATS")
        for dt, s in self.stats.items():
            logging.info(
                f"  [{dt}]  uploaded={s['uploaded']}  failed={s['failed']}"
            )
        logging.info("-" * 60)

    def process_all(self):
        """Run one full cycle — all 9 data types."""
        logging.info("=" * 60)
        logging.info("STARTING CYCLE")
        logging.info("=" * 60)

        if not self.client_id or not self.secret_key:
            logging.warning("Auth not ready — attempting initialization before cycle")
            if not self._initialize_authentication():
                logging.error("Auth init failed — skipping this cycle")
                return

        self._log_pending_counts()

        for data_type in self.DATA_TYPES:
            try:
                self._process_data_type(data_type)
            except Exception as e:
                logging.error(
                    f"[ERROR] Unexpected error processing [{data_type}]: {e}"
                )

        self._log_cycle_stats()
        logging.info("CYCLE COMPLETE")

    def run(self):
        """Main loop — runs process_all() every 5 minutes."""
        logging.info("Starting main loop — cycle interval: 5 minutes")
        logging.info("Press Ctrl+C to stop")

        cycle = 0
        while True:
            try:
                cycle += 1
                logging.info(f"--- Cycle {cycle} ---")
                self.process_all()
                logging.info(
                    f"Sleeping {self.CYCLE_INTERVAL}s until next cycle..."
                )
                time.sleep(self.CYCLE_INTERVAL)

            except KeyboardInterrupt:
                logging.info("Shutdown requested by user — stopping gracefully")
                break
            except Exception as e:
                logging.error(f"Unexpected error in main loop: {e}")
                time.sleep(60)


def main():
    print("=" * 80)
    print("Generic Data Sender for RPI Devices")
    print("=" * 80)
    print(f"Server : {BASE_SERVER_URL}")
    print("Auth   : HMAC-SHA256 (heartbeat registration key)")
    print("Cycle  : every 5 minutes")
    print("")
    print("Data types & directories:")
    for dt, cfg in GenericDataSender.DATA_TYPES.items():
        print(f"  [{dt}]")
        print(f"      tmp     : {cfg['tmp_folder']}")
        print(f"      pending : {cfg['pending_folder']}")
    print("=" * 80)
    print("Starting...")

    try:
        sender = GenericDataSender()
        sender.run()
    except KeyboardInterrupt:
        print("\nShutdown requested by user")
    except Exception as e:
        print(f"Fatal error: {e}")
        logging.error(f"Fatal error: {e}")


if __name__ == "__main__":
    main()
