import glob
import json
import logging
import os
import subprocess
from pathlib import Path

from . import config

logger = logging.getLogger(__name__)

TASK_JSON = "task.json"
OUTPUT_JSON = "output.json"
# the scenario, and what makes it the matching service: up to the teeth matching, the result saved to the case
SCENARIO = "fast-forward"
STOP_AFTER = "MatchTeeth"
# the steps a run takes, in their order; the case is built as Orthodontical
ENABLED_STEPS = "technical.Workflow.FastForward.Enabled.Orthodontical"

# where SI sends the service token
FORBIDDEN_CONFIG = "technical.WebServices"

EXIT_CODE_ERRORS = {2: "UnknownScenario", 3: "AuthorizationFailed", 4: "RunNotCompleted"}

# the application logs to /tmp/MeshInspector, the console to /tmp/MeshLib
_MR_LOG_GLOB = "/tmp/*/Logs/MRLog_*.txt"


class RunFailed(Exception):
    def __init__(self, message, error_type="SIError"):
        super().__init__(message)
        self.error_type = error_type


def default_config():
    return {
        "technical.WebServices.Environment": config.SI_ENVIRONMENT,
        "technical.Plugins.Save.SaveExportQualityGingiva": True,
        "technical.Plugins.Save.SerializeMeshFormat": ".ply",
    }


def config_keys(value, prefix=""):
    if not isinstance(value, dict):
        return [prefix]
    return [key for name, inner in value.items() for key in config_keys(inner, f"{prefix}.{name}" if prefix else name)]


def write_task(work: Path, case_id, scans, metadata, stop_after=STOP_AFTER, steps=None):
    metadata = metadata or {}
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be an object")
    caller_config = metadata.get("config") or {}
    if not isinstance(caller_config, dict):
        raise ValueError("metadata.config must be an object")
    prefix = FORBIDDEN_CONFIG.lower()
    forbidden = [k for k in config_keys(caller_config) if k.lower() == prefix or k.lower().startswith(prefix + ".")]
    if forbidden:
        raise ValueError(f"metadata.config may not set {', '.join(forbidden)}")

    task_config = default_config()
    if steps:
        task_config[ENABLED_STEPS] = steps

    task = {
        "scenario": SCENARIO,
        "stop_after": stop_after,
        "case_id": case_id,
        **{f"scan_{role}": path for role, path in scans.items()},
        "upload_result": True,
        "charge_export": False,
        "output_status": OUTPUT_JSON,
        "config": task_config,
        "metadata": metadata,
    }
    path = work / TASK_JSON
    path.write_text(json.dumps(task, indent=2))
    return path


# a display of its own for each run, as the image of SI runs it
XVFB_RUN = ["xvfb-run", "--auto-servernum", "--server-args=-screen 0 1280x1024x24 -nolisten tcp"]
CONSOLE = "SmileInspectorConsole"


def build_argv(task_path, service_token):
    if config.SI_BINARY.name == CONSOLE:
        # no display and no window; its default level is warn, which hides the steps of a run
        argv = [str(config.SI_BINARY), "--task", str(task_path), "--log-level", "info"]
    else:
        argv = XVFB_RUN + [str(config.SI_BINARY), "--task", str(task_path), "--window-mode", "hide"]
    if service_token:
        argv += ["--service-token", service_token]
    return argv


def printable(argv):
    return " ".join("***" if i > 0 and argv[i - 1] == "--service-token" else arg for i, arg in enumerate(argv))


def run(argv, report_path: Path):
    # the report decides, not the exit code: under software GL SI can crash on exit after a good run
    logger.info("Running: %s", printable(argv))
    try:
        process = subprocess.run(
            argv,
            cwd=config.SI_BINARY.parent,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=config.RUN_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exception:
        dump_mr_log("timeout")
        raise RunFailed(f"SI did not finish in {exception.timeout}s", "Timeout") from exception

    tail = "\n".join((process.stdout or "").splitlines()[-40:])
    logger.info("SI exited %d:\n%s", process.returncode, tail)
    error_type = EXIT_CODE_ERRORS.get(process.returncode, "SIError")

    if not report_path.exists():
        dump_mr_log(f"exit {process.returncode}, no report")
        raise RunFailed(f"SI exited {process.returncode} without a report: {tail[-1000:]}", error_type)

    report = json.loads(report_path.read_text())
    if report.get("status") != "ok":
        dump_mr_log(f"exit {process.returncode}")
        raise RunFailed(str(report.get("error") or "SI reported a failed run"), error_type)
    if report.get("unknown_fields"):
        logger.warning("SI ignored %s", report["unknown_fields"])
    return report


def dump_mr_log(reason):
    # MRLog is flushed as it goes, so it shows where a killed run stopped
    files = glob.glob(_MR_LOG_GLOB)
    if not files:
        return
    newest = max(files, key=os.path.getmtime)
    lines = Path(newest).read_text(errors="replace").splitlines()
    logger.info("MRLog (%s) %s, last 300 of %d lines:\n%s", reason, newest, len(lines), "\n".join(lines[-300:]))
