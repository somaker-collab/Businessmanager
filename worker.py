"""Dedicated persistent background worker for reliable Meta webhook & AI reply processing.

Run alongside the Flask API server on Docker, VPS, Railway, Render, or Cloud Run Jobs:
    python worker.py
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time

from app import create_app
from app.services.message_pipeline import process_pending_jobs

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [worker] %(message)s",
)
logger = logging.getLogger("worker")

_RUNNING = True


def _stop_handler(_signum, _frame):
    global _RUNNING
    logger.info("Shutdown signal received; stopping after current batch.")
    _RUNNING = False


def main() -> None:
    signal.signal(signal.SIGINT, _stop_handler)
    signal.signal(signal.SIGTERM, _stop_handler)

    poll_interval = float(os.getenv("WORKER_POLL_SECONDS", "2.0"))
    app = create_app()
    cfg = app.config["APP_CONFIG"]

    logger.info(
        "RetailFlow persistent worker started (backend=%s, poll=%.1fs, batch=%d).",
        cfg.data_backend,
        poll_interval,
        cfg.job_batch_size,
    )

    with app.app_context():
        while _RUNNING:
            try:
                stats = process_pending_jobs(
                    db=app.extensions["db"],
                    cipher=app.extensions["token_cipher"],
                    ai_service=app.extensions["ai_service"],
                    meta_client=app.extensions["meta_client"],
                    limit=cfg.job_batch_size,
                    max_attempts=cfg.job_max_attempts,
                )
                if stats["claimed"] > 0:
                    logger.info("Processed webhook batch: %s", stats)
                    continue  # immediately check for more due jobs
            except Exception as exc:
                logger.exception("Worker loop error: %s", exc)
            time.sleep(poll_interval)

    logger.info("Worker stopped cleanly.")
    sys.exit(0)


if __name__ == "__main__":
    main()
