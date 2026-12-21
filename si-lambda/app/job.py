import json
import logging
import tempfile
from pathlib import Path

from . import config, si, workflow_api

logger = logging.getLogger(__name__)

COMPLETED = "Completed"
FAILED = "Failed"
ROLES = ("upper", "lower")


def run_job(event):
    # without a callback the job stays Started forever
    job_uid = event.get("job_uid")
    logger.info(json.dumps({"event": "job_start", "job_uid": job_uid, "case_id": event.get("case_id")}))

    status, error = FAILED, {"type": "UnknownError", "message": "the job did not run"}
    try:
        with tempfile.TemporaryDirectory(dir=config.WORK_DIR) as work:
            prepare_model(event, Path(work))
        status, error = COMPLETED, None
    except si.RunFailed as exception:
        logger.exception(json.dumps({"event": "job_failed", "job_uid": job_uid}))
        error = {"type": exception.error_type, "message": str(exception)}
    except Exception as exception:  # noqa: BLE001 - the callback must go out for any failure
        logger.exception(json.dumps({"event": "job_failed", "job_uid": job_uid}))
        error = {"type": type(exception).__name__, "message": str(exception)}

    try:
        workflow_api.complete(event["callback_url"], status, error)
    except Exception:  # noqa: BLE001 - already reporting; the log is all that is left
        logger.exception(json.dumps({"event": "callback_failed", "job_uid": job_uid, "status": status}))
    return {"job_uid": job_uid, "status": status}


def prepare_model(event, work: Path):
    if not event.get("case_id"):
        raise ValueError("The job has no case")
    scans = scans_in_case(event.get("input_files") or [])
    stop_after = event.get("stop_after") or si.STOP_AFTER
    task_path = si.write_task(work, event["case_id"], scans, event.get("metadata"), stop_after, event.get("steps"))
    report_path = work / si.OUTPUT_JSON

    try:
        si.run(si.build_argv(task_path, event.get("service_token")), report_path)
    except si.RunFailed:
        # as geom-lambda: the report of a failed run shows why
        if report_path.exists():
            try:
                keep_report(event, report_path)
            except Exception:  # noqa: BLE001 - report the run's failure, not this one
                logger.exception(json.dumps({"event": "report_upload_failed", "job_uid": event.get("job_uid")}))
        raise
    keep_report(event, report_path)


def keep_report(event, report_path: Path):
    urls = workflow_api.reserve_output_urls(event["output_presigned_urls_url"], [report_path.name])
    workflow_api.upload(urls[report_path.name], report_path)


def scans_in_case(input_files):
    # by role, not by file name: two jaw scans look alike
    scans = {}
    for entry in input_files:
        role = (entry.get("role") or "").lower()
        if role not in ROLES or role in scans:
            raise ValueError(f"Every input needs a distinct role of {', '.join(ROLES)}, got '{entry.get('role')}'")
        if not entry.get("path"):
            raise ValueError(f"The {role} scan has no path in the case")
        scans[role] = entry["path"]
    if not scans:
        raise ValueError("The job has no scans")
    return scans
