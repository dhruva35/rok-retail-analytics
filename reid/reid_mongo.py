"""
ROK Retail Analytics — ReID Verification System (Direct MongoDB Version)

Same logic as reid_api.py but connects directly to MongoDB instead of
going through the HTTP API. More efficient for co-located server deployments.

Environment Variables Required:
  STORE_CODE            — Store code to process (default: ABT)
  SIMILARITY_THRESHOLD  — Cosine similarity threshold (default: 0.85)
  MONGO_URI             — MongoDB connection string
  MONGO_DB              — MongoDB database name (default: rokServer)
  MONGO_COLLECTION      — MongoDB collection name (default: queue_length)
"""

import time
import os
import numpy as np
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from collections import defaultdict
from pymongo import MongoClient, UpdateOne
from pymongo.errors import ConnectionFailure, OperationFailure
from log_manager import Logger

# =============================================================================
# CONFIGURATION
# =============================================================================
STORE_CODE           = os.environ.get("STORE_CODE", "ABT")
SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", "0.85"))
RETRY_DELAY          = 120

# MongoDB connection details — loaded from environment
MONGO_URI   = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB    = os.environ.get("MONGO_DB", "rokServer")
MONGO_COL   = os.environ.get("MONGO_COLLECTION", "queue_length")

log_obj = Logger(log_dir="/tmp/logs", log_file="reid.log", name="reid")


# =============================================================================
# CLASS 1: MongoHandler
# =============================================================================
class MongoHandler:
    """Directly connects to MongoDB to fetch and update records."""

    def __init__(self, uri=MONGO_URI, db_name=MONGO_DB, collection=MONGO_COL, retry_delay=RETRY_DELAY):
        self.uri = uri
        self.db_name = db_name
        self.collection = collection
        self.retry_delay = retry_delay
        self.client = None
        self.col = None
        self._connect()

    def _connect(self):
        attempt = 0
        while True:
            attempt += 1
            try:
                log_obj.info(f"🔄 Connecting to MongoDB (attempt {attempt})...")
                self.client = MongoClient(self.uri, serverSelectionTimeoutMS=10000)
                self.client.admin.command('ping')
                self.col = self.client[self.db_name][self.collection]
                log_obj.info(f"✅ Connected to MongoDB → {self.db_name}.{self.collection}")
                return
            except (ConnectionFailure, Exception) as e:
                log_obj.info(f"❌ MongoDB connection failed on attempt {attempt}: {e}")
                log_obj.info(f"⏳ Waiting {self.retry_delay}s before retry...")
                time.sleep(self.retry_delay)

    def fetch_data(self, store_code: str) -> List[Dict]:
        attempt = 0
        while True:
            attempt += 1
            try:
                log_obj.info(f"🔄 Fetching records for store: {store_code} (attempt {attempt})")
                query = {'store_code': store_code}
                projection = {'_id': 0}
                records = list(self.col.find(query, projection))
                log_obj.info(f"✅ Fetched {len(records)} total records for {store_code}")
                return records
            except Exception as e:
                log_obj.info(f"❌ Fetch failed on attempt {attempt}: {e}")
                log_obj.info(f"⏳ Waiting {self.retry_delay}s before retry...")
                time.sleep(self.retry_delay)

    def update_batch(self, updates: List[Dict]) -> bool:
        attempt = 0
        while True:
            attempt += 1
            try:
                log_obj.info(f"🔄 Writing {len(updates)} updates to MongoDB (attempt {attempt})")
                operations = [
                    UpdateOne(
                        {'doc_id': u['doc_id']},
                        {'$set': {'alert_type': u['alert_type']}}
                    )
                    for u in updates
                ]
                result = self.col.bulk_write(operations)
                log_obj.info(f"✅ Bulk write complete — matched: {result.matched_count}, modified: {result.modified_count}")
                return True
            except Exception as e:
                log_obj.info(f"❌ Bulk write failed on attempt {attempt}: {e}")
                log_obj.info(f"⏳ Waiting {self.retry_delay}s before retry...")
                time.sleep(self.retry_delay)


# =============================================================================
# CLASS 2: ReIDVerificationSystem (same logic as reid_api.py)
# =============================================================================
class ReIDVerificationSystem:
    """Main ReID verification system using direct MongoDB access."""

    def __init__(self, similarity_threshold: float = SIMILARITY_THRESHOLD):
        self.mongo_handler = MongoHandler()
        self.similarity_threshold = similarity_threshold
        self.processed_records = []
        self.batch_updates = []

    def process_store_data(self, store_code: str):
        log_obj.info(f"🔄 Starting ReID verification for store: {store_code}")
        all_records = self.mongo_handler.fetch_data(store_code)
        if not all_records:
            log_obj.info("ℹ️ No records found in MongoDB for this store")
            return

        log_obj.info(f"📦 Total records fetched: {len(all_records)}")
        days = self.group_records_by_date(all_records)
        log_obj.info(f"📅 Found {len(days)} day(s) of data: {sorted(days.keys())}")

        for date_key in sorted(days.keys()):
            log_obj.info(f"\n{'='*50}")
            log_obj.info(f"📅 Processing day: {date_key}  ({len(days[date_key])} records)")
            log_obj.info(f"{'='*50}")
            self.process_single_day(date_key, days[date_key])

        if self.batch_updates:
            log_obj.info(f"\n📦 Writing {len(self.batch_updates)} updates to MongoDB...")
            self.mongo_handler.update_batch(self.batch_updates)
        else:
            log_obj.info("ℹ️ No pending records found — nothing to update")

    def group_records_by_date(self, records):
        days = defaultdict(list)
        for record in records:
            date_key = record['date_time'].split(' ')[0]
            days[date_key].append(record)
        return days

    def process_single_day(self, date_key, records):
        self.processed_records = []
        sorted_records = self.sort_records_chronologically(records)

        for i, record in enumerate(sorted_records):
            doc_id = record['doc_id']
            alert_type = record.get('alert_type', '')

            log_obj.info(f"\n🔍 Record {i+1}/{len(sorted_records)} | doc_id: {doc_id} | status: {alert_type} | time: {record['date_time']}")

            embedding = self.get_embedding(record)
            if embedding is None:
                log_obj.info(f"⚠️ Skipping {doc_id} — missing or empty dwell_times_seconds")
                continue

            if alert_type != 'pending':
                log_obj.info(f"⏭️ Already {alert_type} — loading into pool silently")
                self.processed_records.append({'doc_id': doc_id, 'status': alert_type, 'embedding': embedding, 'date_time': record['date_time']})
                continue

            self.process_pending_record(record, embedding)

    def process_pending_record(self, record, embedding):
        doc_id = record['doc_id']
        if len(self.processed_records) == 0:
            log_obj.info(f"🥇 First record of the day — marking as valid")
            self.prepare_record_update(record, 'valid', embedding)
            return

        max_similarity = 0.0
        best_match_id = None
        for prev in self.processed_records:
            similarity = self.cosine_similarity(embedding, prev['embedding'])
            log_obj.info(f"   🔎 vs {prev['doc_id']} ({prev['status']}): {similarity:.4f}")
            if similarity > max_similarity:
                max_similarity = similarity
                best_match_id = prev['doc_id']

        if max_similarity > self.similarity_threshold:
            log_obj.info(f"🎯 Duplicate! Similarity: {max_similarity:.4f} with {best_match_id} → invalid")
            self.prepare_record_update(record, 'invalid', embedding)
        else:
            log_obj.info(f"✅ Unique person. Max similarity: {max_similarity:.4f} → valid")
            self.prepare_record_update(record, 'valid', embedding)

    def prepare_record_update(self, record, status, embedding):
        doc_id = record['doc_id']
        self.processed_records.append({'doc_id': doc_id, 'status': status, 'embedding': embedding, 'date_time': record['date_time']})
        self.batch_updates.append({'doc_id': doc_id, 'alert_type': status})
        log_obj.info(f"📝 Queued: {doc_id} → {status}")

    def get_embedding(self, record):
        raw = record.get('dwell_times_seconds')
        if not raw or len(raw) == 0:
            return None
        return np.array(raw, dtype=np.float32)

    def cosine_similarity(self, emb1, emb2):
        return float(np.dot(emb1, emb2))

    def sort_records_chronologically(self, records):
        return sorted(records, key=lambda x: datetime.strptime(x['date_time'], '%Y-%m-%d %H-%M-%S'))

    def get_processing_summary(self):
        total = len(self.processed_records)
        valid_count = sum(1 for r in self.processed_records if r['status'] == 'valid')
        invalid_count = sum(1 for r in self.processed_records if r['status'] == 'invalid')
        return {'total_in_pool': total, 'valid_records': valid_count, 'invalid_records': invalid_count, 'batch_updates_queued': len(self.batch_updates)}


# =============================================================================
# MAIN & SCHEDULER
# =============================================================================
def main():
    log_obj.info("🚀 ReID Verification System started")
    log_obj.info(f"📍 Store Code          : {STORE_CODE}")
    log_obj.info(f"🎯 Similarity Threshold : {SIMILARITY_THRESHOLD}")
    log_obj.info(f"🗄️  MongoDB DB           : {MONGO_DB}.{MONGO_COL}")
    log_obj.info("-" * 50)

    system = ReIDVerificationSystem(SIMILARITY_THRESHOLD)
    start_time = time.time()
    system.process_store_data(STORE_CODE)
    total_time = time.time() - start_time
    summary = system.get_processing_summary()

    log_obj.info("\n" + "=" * 50)
    log_obj.info("📊 PROCESSING SUMMARY")
    log_obj.info("=" * 50)
    log_obj.info(f"Total Processing Time  : {total_time:.2f} seconds")
    log_obj.info(f"Records in Pool        : {summary['total_in_pool']}")
    log_obj.info(f"Valid Records          : {summary['valid_records']}")
    log_obj.info(f"Invalid Records        : {summary['invalid_records']}")
    log_obj.info(f"Batch Updates Written  : {summary['batch_updates_queued']}")
    log_obj.info("=" * 50)


def seconds_until_next_hour():
    now = datetime.now()
    next_hour = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    return (next_hour - now).total_seconds()


if __name__ == "__main__":
    log_obj.info("⏰ Hourly ReID Scheduler started")
    log_obj.info(f"📍 Store: {STORE_CODE} | Threshold: {SIMILARITY_THRESHOLD}")
    log_obj.info(f"🗄️  MongoDB: {MONGO_DB}.{MONGO_COL}")

    while True:
        try:
            main()
            log_obj.info("✅ Run completed successfully")
        except Exception as e:
            log_obj.info(f"❌ Error during run: {e}")
            log_obj.info("⏳ Will retry at the next scheduled hour")

        sleep_seconds = seconds_until_next_hour()
        next_run = (datetime.now() + timedelta(seconds=sleep_seconds)).strftime('%H:%M:%S')
        log_obj.info(f"💤 Sleeping {sleep_seconds:.0f}s — next run at {next_run}")
        time.sleep(sleep_seconds)
