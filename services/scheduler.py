# -*- coding: utf-8 -*-
"""Local scheduler: run the whole pipeline nightly and serve a liveness probe.

    python scheduler.py

Was `main.py`. It runs on the home server (workspace TASKS.md §5), not in a
GitHub Actions cron: nine of eleven sources are manual drops, and they reach the
server through git -- committed and pushed from the desktop, pulled here before
every build.
"""

import os
import subprocess
import sys

import uvicorn
from loguru import logger
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from contextlib import asynccontextmanager
from apscheduler.schedulers.background import BackgroundScheduler

HERE = os.path.dirname(os.path.abspath(__file__))

# Every step runs in a fresh interpreter, never imported into this process.
# The scheduler lives for months and pulls new code every night; an imported
# pipeline is the code as it was when the service started. That bit on the very
# first start on the server: the process imported publish and manifest, then
# sync() pulled the contract gate and the date-stamp fix -- and the run that
# followed would have pushed with neither, because both were already in memory.
STEPS = [
    # First, and fatal on failure: a build that skips the pull uses stale manual
    # drops and cannot push. A missed night is visible in the log; a stale chart
    # is not visible anywhere.
    ("sync", ["-c", "from publish import sync; sync()"]),
    ("scrape", ["scrape.py"]),
    # pipeline.py runs main(), not build(): build() only registers charts, and
    # without the manifest written and stale files pruned around it the frontend
    # reads a manifest that predates the run.
    ("pipeline", ["pipeline.py"]),
    # publish() gates on check_contract before it commits anything.
    ("publish", ["publish.py"]),
]


def build_dashboard():
    logger.info("Starting dashboard build...")
    for name, args in STEPS:
        result = subprocess.run([sys.executable] + args, cwd=HERE)
        if result.returncode != 0:
            logger.error("Dashboard build failed at step '%s' (exit %d); nothing after it ran."
                         % (name, result.returncode))
            return False
    logger.info("Dashboard build completed.")
    return True


### scheduler process 
@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = BackgroundScheduler(timezone="Europe/Vienna")
    
    trigger = CronTrigger(hour=0, minute=1, timezone="Europe/Vienna")
    scheduler.add_job(
        build_dashboard,
        trigger=trigger,
        misfire_grace_time=3600,   # allow 1 hour delay
        coalesce=True,
        max_instances=1
    )

    scheduler.start()
    logger.info("Scheduler started")

    try:
        yield
    finally:
        scheduler.shutdown()
        logger.info("Scheduler stopped")

### scheduling server 
app = FastAPI(lifespan=lifespan)

@app.get('/')
def index():
    return 'running'

if __name__ == "__main__": 
    build_dashboard()
    logger.info("Started automatic build process.")
    uvicorn.run(app, host = "0.0.0.0", port = 8200)
