import logging
import os

from app.job import run_job

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper())
logging.getLogger().setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())


def handler(event, context):
    return run_job(event)
