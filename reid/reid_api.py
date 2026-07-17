"""
ROK Retail Analytics — ReID Verification System (HTTP API Version)

Server-side ReID de-duplication that:
  1. Fetches all records for a store via HTTP API
  2. Groups records by calendar date
  3. Compares pre-computed embeddings using cosine similarity
  4. Marks duplicate persons as 'invalid', unique persons as 'valid'
  5. Sends batch updates back to the server

Runs on an hourly schedule.

Environment Variables Required:
  STORE_CODE            — Store code to process (default: ABT)
  SIMILARITY_THRESHOLD  — Cosine similarity threshold (default: 0.85)
  REID_SERVER_URL       — Server base URL (default: http://localhost:5101)
"""

import time
import os
import numpy as np
import requests
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from collections import defaultdict
from log_manager import Logger

# =============================================================================
# CONFIGURATION — loaded from environment variables
# =============================================================================
STORE_CODE           = os.environ.get("STORE_CODE", "ABT")
SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", "0.85"))
BASE_URL             = os.environ.get("REID_SERVER_URL", "http://localhost:5101")
RETRY_DELAY          = 120

log_obj = Logger(log_dir="/tmp/logs", log_file="reid.log", name="reid")


# =============================================================================
# CLASS 1: DataFetcher
# Handles all communication with the server (fetch records, send updates)
# =============================================================================
class DataFetcher:
    """Handles data fetching and batch update operations with continuous retry logic"""

    def __init__(self, base_url: str = BASE_URL, retry_delay: int = RETRY_DELAY):
        self.base_url   = base_url
        self.retry_delay = retry_delay

    def fetch_data(self, store_code: str) -> Optional[Dict]:
        """
        Fetch all records for a given store_code from the server.
        Retries forever (every retry_delay seconds) until the server responds successfully.
        """
        url    = f"{self.base_url}/fetch_data"
        params = {'store_code': store_code}

        attempt = 0
        while True:
            attempt += 1
            try:
                log_obj.info(f"🔄 Fetching data attempt {attempt} for store: {store_code}")
                response = requests.get(url, params=params, timeout=120)

                if response.status_code == 200:
                    data = response.json()
                    log_obj.info(f"✅ Fetched {data['count']} records for {store_code}")
                    return data
                else:
                    log_obj.info(f"❌ Server returned error: {response.json()}")

            except requests.exceptions.Timeout:
                log_obj.info(f"⏰ Request timed out on attempt {attempt}")
            except Exception as e:
                log_obj.info(f"❌ Request failed on attempt {attempt}: {e}")

            log_obj.info(f"⏳ Waiting {self.retry_delay}s before retry...")
            time.sleep(self.retry_delay)

    def update_reid_status_batch(self, updates: List[Dict]) -> bool:
        """
        Send batch update to the server.
        Each update is a dict: {'doc_id': '...', 'alert_type': 'valid'/'invalid'}
        Retries forever until the server accepts the update.
        """
        url     = f"{self.base_url}/update_reid_batch"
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

                    # Log any individual record failures reported by the server
                    if result.get('failed_updates'):
                        log_obj.info(f"⚠️ {len(result['failed_updates'])} updates failed:")
                        for failed in result['failed_updates']:
                            log_obj.info(f"   - doc_id {failed['doc_id']}: {failed['error']}")

                    return True
                else:
                    log_obj.info(f"❌ Batch update failed: {response.json()}")

            except requests.exceptions.Timeout:
                log_obj.info(f"⏰ Batch update timed out on attempt {attempt}")
            except Exception as e:
                log_obj.info(f"❌ Batch update request failed on attempt {attempt}: {e}")

            log_obj.info(f"⏳ Waiting {self.retry_delay}s before retry...")
            time.sleep(self.retry_delay)


# =============================================================================
# CLASS 2: ReIDVerificationSystem
# Core logic — groups records by day, compares embeddings, prepares updates
# =============================================================================
class ReIDVerificationSystem:
    """
    Main ReID verification system.
    - Groups fetched records by calendar date
    - Processes each day in complete isolation (no cross-day comparison)
    - Uses pre-computed embeddings from dwell_times_seconds field
    - Skips already-processed records but loads them into the comparison pool
    """

    def __init__(self, similarity_threshold: float = SIMILARITY_THRESHOLD):
        self.data_fetcher        = DataFetcher()
        self.similarity_threshold = similarity_threshold
        self.processed_records   = []  # Comparison pool for the current day being processed
        self.batch_updates       = []  # Updates to send to server at the end

    # -------------------------------------------------------------------------
    # STEP 1 — Entry point
    # -------------------------------------------------------------------------
    def process_store_data(self, store_code: str):
        """
        Full pipeline:
          1. Fetch all records from server
          2. Group records by calendar date
          3. Process each day independently
          4. Send one batch update to server
        """
        log_obj.info(f"🔄 Starting ReID verification for store: {store_code}")

        # --- Fetch ---
        data = self.data_fetcher.fetch_data(store_code)
        if not data or not data.get('data'):
            log_obj.info("❌ No data returned from server or empty dataset")
            return

        all_records = data['data']
        log_obj.info(f"📦 Total records fetched: {len(all_records)}")

        # --- Group by date ---
        days = self.group_records_by_date(all_records)
        log_obj.info(f"📅 Found {len(days)} day(s) of data: {sorted(days.keys())}")

        # --- Process each day in chronological order ---
        for date_key in sorted(days.keys()):
            log_obj.info(f"\n{'='*50}")
            log_obj.info(f"📅 Processing day: {date_key}  ({len(days[date_key])} records)")
            log_obj.info(f"{'='*50}")
            self.process_single_day(date_key, days[date_key])

        # --- Send all collected updates in one batch ---
        if self.batch_updates:
            log_obj.info(f"\n📦 Sending batch update for {len(self.batch_updates)} records...")
            success = self.data_fetcher.update_reid_status_batch(self.batch_updates)
            if success:
                log_obj.info("✅ All batch updates completed successfully")
            else:
                log_obj.info("❌ Batch update failed")
                raise Exception("Batch update failed")
        else:
            log_obj.info("ℹ️ No pending records found — nothing to update")

    # -------------------------------------------------------------------------
    # STEP 2 — Group records by date
    # -------------------------------------------------------------------------
    def group_records_by_date(self, records: List[Dict]) -> Dict[str, List[Dict]]:
        """
        Splits a flat list of records into a dict keyed by calendar date.
        Example: {'2026-05-26': [record1, record2], '2026-05-27': [record3]}
        """
        days = defaultdict(list)
        for record in records:
            date_key = record['date_time'].split(' ')[0]
            days[date_key].append(record)
        return days

    # -------------------------------------------------------------------------
    # STEP 3 — Process one full day
    # -------------------------------------------------------------------------
    def process_single_day(self, date_key: str, records: List[Dict]):
        """
        Processes all records for one calendar date in complete isolation.
        - Resets the comparison pool (processed_records) fresh for this day
        - Already-processed records (valid/invalid) are loaded into the pool silently
        - Pending records are compared against the pool and decided
        """
        self.processed_records = []
        sorted_records = self.sort_records_chronologically(records)

        for i, record in enumerate(sorted_records):
            doc_id      = record['doc_id']
            alert_type  = record.get('alert_type', '')

            log_obj.info(f"\n🔍 Record {i+1}/{len(sorted_records)} | doc_id: {doc_id} | status: {alert_type} | time: {record['date_time']}")

            embedding = self.get_embedding(record)
            if embedding is None:
                log_obj.info(f"⚠️ Skipping record {doc_id} — missing or invalid dwell_times_seconds")
                continue

            if alert_type != 'pending':
                log_obj.info(f"⏭️ Already processed ({alert_type}) — loading into pool silently")
                self.processed_records.append({
                    'doc_id'   : doc_id,
                    'status'   : alert_type,
                    'embedding': embedding,
                    'date_time': record['date_time']
                })
                continue

            self.process_pending_record(record, embedding)

    # -------------------------------------------------------------------------
    # STEP 4 — Process a single pending record
    # -------------------------------------------------------------------------
    def process_pending_record(self, record: Dict, embedding: np.ndarray):
        """
        Decides valid/invalid for one pending record:
        - If comparison pool is empty → first record of the day → auto valid
        - Otherwise → compare against all records in pool → decide by threshold
        """
        doc_id = record['doc_id']

        if len(self.processed_records) == 0:
            log_obj.info(f"🥇 First record of the day — marking as valid")
            self.prepare_record_update(record, 'valid', embedding)
            return

        max_similarity  = 0.0
        best_match_id   = None

        for prev in self.processed_records:
            similarity = self.cosine_similarity(embedding, prev['embedding'])
            log_obj.info(f"   🔎 vs {prev['doc_id']} ({prev['status']}): {similarity:.4f}")

            if similarity > max_similarity:
                max_similarity = similarity
                best_match_id  = prev['doc_id']

        if max_similarity > self.similarity_threshold:
            log_obj.info(f"🎯 Duplicate found! Max similarity: {max_similarity:.4f} with {best_match_id} → invalid")
            self.prepare_record_update(record, 'invalid', embedding)
        else:
            log_obj.info(f"✅ Unique person. Max similarity: {max_similarity:.4f} → valid")
            self.prepare_record_update(record, 'valid', embedding)

    # -------------------------------------------------------------------------
    # STEP 5 — Store result and queue update
    # -------------------------------------------------------------------------
    def prepare_record_update(self, record: Dict, status: str, embedding: np.ndarray):
        doc_id = record['doc_id']

        self.processed_records.append({
            'doc_id'   : doc_id,
            'status'   : status,
            'embedding': embedding,
            'date_time': record['date_time']
        })

        self.batch_updates.append({
            'doc_id'    : doc_id,
            'alert_type': status
        })

        log_obj.info(f"📝 Queued update: {doc_id} → {status}")

    # -------------------------------------------------------------------------
    # HELPERS
    # -------------------------------------------------------------------------
    def get_embedding(self, record: Dict) -> Optional[np.ndarray]:
        raw = record.get('dwell_times_seconds')
        if not raw or len(raw) == 0:
            return None
        return np.array(raw, dtype=np.float32)

    def cosine_similarity(self, emb1: np.ndarray, emb2: np.ndarray) -> float:
        return float(np.dot(emb1, emb2))

    def sort_records_chronologically(self, records: List[Dict]) -> List[Dict]:
        return sorted(
            records,
            key=lambda x: datetime.strptime(x['date_time'], '%Y-%m-%d %H-%M-%S')
        )

    def get_processing_summary(self) -> Dict:
        total         = len(self.processed_records)
        valid_count   = sum(1 for r in self.processed_records if r['status'] == 'valid')
        invalid_count = sum(1 for r in self.processed_records if r['status'] == 'invalid')
        return {
            'total_in_pool'        : total,
            'valid_records'        : valid_count,
            'invalid_records'      : invalid_count,
            'batch_updates_queued' : len(self.batch_updates)
        }


# =============================================================================
# MAIN & SCHEDULER
# =============================================================================
def main():
    log_obj.info("🚀 ReID Verification System started")
    log_obj.info(f"📍 Store Code         : {STORE_CODE}")
    log_obj.info(f"🎯 Similarity Threshold: {SIMILARITY_THRESHOLD}")
    log_obj.info("-" * 50)

    system     = ReIDVerificationSystem(SIMILARITY_THRESHOLD)
    start_time = time.time()

    system.process_store_data(STORE_CODE)

    total_time = time.time() - start_time
    summary    = system.get_processing_summary()

    log_obj.info("\n" + "=" * 50)
    log_obj.info("📊 PROCESSING SUMMARY")
    log_obj.info("=" * 50)
    log_obj.info(f"Total Processing Time  : {total_time:.2f} seconds")
    log_obj.info(f"Records in Pool        : {summary['total_in_pool']}")
    log_obj.info(f"Valid Records          : {summary['valid_records']}")
    log_obj.info(f"Invalid Records        : {summary['invalid_records']}")
    log_obj.info(f"Batch Updates Sent     : {summary['batch_updates_queued']}")
    log_obj.info("=" * 50)


def seconds_until_next_hour() -> float:
    now         = datetime.now()
    next_hour   = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    return (next_hour - now).total_seconds()


if __name__ == "__main__":
    log_obj.info("⏰ Hourly ReID Scheduler started")
    log_obj.info(f"📍 Store: {STORE_CODE} | Threshold: {SIMILARITY_THRESHOLD} | Server: {BASE_URL}")

    while True:
        try:
            main()
            log_obj.info("✅ Run completed successfully")
        except Exception as e:
            log_obj.info(f"❌ Error during run: {e}")
            log_obj.info("⏳ Will retry at the next scheduled hour")

        sleep_seconds = seconds_until_next_hour()
        next_run      = (datetime.now() + timedelta(seconds=sleep_seconds)).strftime('%H:%M:%S')
        log_obj.info(f"💤 Sleeping {sleep_seconds:.0f}s — next run at {next_run}")
        time.sleep(sleep_seconds)
