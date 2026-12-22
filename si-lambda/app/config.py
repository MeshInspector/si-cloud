import os
from pathlib import Path

SI_BINARY = Path(os.environ.get("SI_BINARY", "/app/bin/SmileInspectorConsole"))
WORK_DIR = Path(os.environ.get("WORK_DIR", "/tmp"))
INTERNAL_API_KEY_PARAM = os.environ.get("INTERNAL_API_KEY_PARAM", "/services/workflow-jobs-service/INTERNAL_API_KEY")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
# Lambda timeout minus a minute: time left for the callback after a kill
RUN_TIMEOUT_SECONDS = int(os.environ.get("RUN_TIMEOUT_SECONDS", "840"))
HTTP_TIMEOUT_SECONDS = int(os.environ.get("HTTP_TIMEOUT_SECONDS", "60"))
SI_ENVIRONMENT = os.environ.get("SI_ENVIRONMENT", "dev")
