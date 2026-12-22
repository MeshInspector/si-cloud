import json
from pathlib import Path

import pytest

from app import config, job, si, workflow_api

SCANS = {"upper": "model-preparation/j1/input/upper.stl", "lower": "model-preparation/j1/input/lower.stl"}


def test_task_opens_the_case_with_its_scans_and_no_charge_or_token(tmp_path):
    metadata = {"caseName": "demo", "config": {"technical": {"GlobalOcclusalDirection": [0, 1, 0]}}}

    task = json.loads(si.write_task(tmp_path, "3066327914", SCANS, metadata).read_text())

    assert task["scenario"] == "fast-forward"
    assert task["stop_after"] == "MatchTeeth"
    assert task["upload_result"] is True
    assert task["case_id"] == "3066327914"
    assert task["scan_upper"] == SCANS["upper"] and task["scan_lower"] == SCANS["lower"]
    assert task["charge_export"] is False
    assert task["output_status"] == "output.json"
    assert task["metadata"] == metadata
    assert "token" not in json.dumps(task).lower()


@pytest.mark.parametrize(
    "metadata",
    [
        {"config": {"technical.WebServices.dev.ApiUrl": "https://evil"}},
        {"config": {"technical": {"WebServices": {"Environment": "production"}}}},
        {"config": {"Technical.webservices.dev.ApiUrl": "https://evil"}},
        {"config": "technical.LogLevel=info"},
        ["not", "an", "object"],
    ],
)
def test_metadata_cannot_redirect_the_token(tmp_path, metadata):
    with pytest.raises(ValueError):
        si.write_task(tmp_path, "1", SCANS, metadata)


def test_application_runs_under_xvfb_with_a_hidden_window(monkeypatch):
    binary = Path("/app/bin/SmileInspector")
    monkeypatch.setattr(config, "SI_BINARY", binary)
    argv = si.build_argv("/tmp/task.json", "tok")
    assert argv[0] == "xvfb-run"
    assert argv[argv.index(str(binary)) :] == [
        str(binary), "--task", "/tmp/task.json", "--window-mode", "hide", "--service-token", "tok"
    ]


def test_console_runs_alone_with_info_log(monkeypatch):
    binary = Path("/app/bin/SmileInspectorConsole")
    monkeypatch.setattr(config, "SI_BINARY", binary)
    argv = si.build_argv("/tmp/task.json", "tok")
    assert argv == [str(binary), "--task", "/tmp/task.json", "--log-level", "info", "--service-token", "tok"]


def test_token_stays_out_of_the_log_line():
    argv = si.build_argv("/tmp/task.json", "secret")
    assert "--run" not in argv
    assert argv[argv.index("--service-token") + 1] == "secret"
    assert "secret" not in si.printable(argv)


def fake_api(monkeypatch, calls):
    monkeypatch.setattr(workflow_api, "reserve_output_urls", lambda url, names: {n: f"put://{n}" for n in names})
    monkeypatch.setattr(workflow_api, "upload", lambda url, path: calls["uploads"].update({url: path.read_bytes()}))
    monkeypatch.setattr(workflow_api, "complete", lambda url, status, error=None: calls.update(done=(status, error)))


EVENT = {
    "job_uid": "j1",
    "case_id": "3066327914",
    "callback_url": "cb",
    "output_presigned_urls_url": "out",
    "service_token": "tok",
    "input_files": [
        {"role": "upper", "download_url": "https://s3/upper.stl?sig", "path": SCANS["upper"]},
        {"role": "lower", "download_url": "https://s3/lower.stl?sig", "path": SCANS["lower"]},
    ],
    "metadata": {"caseName": "demo"},
}


def test_job_keeps_only_the_report_and_reports_completed(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WORK_DIR", tmp_path)
    calls = {"uploads": {}}
    fake_api(monkeypatch, calls)

    def run(argv, report_path):
        calls["argv"] = argv
        report = {"status": "ok", "task": "fast-forward", "case_id": "3066327914", "files": []}
        report_path.write_text(json.dumps(report))
        return report

    monkeypatch.setattr(si, "run", run)

    assert job.run_job(EVENT)["status"] == "Completed"
    assert calls["done"] == ("Completed", None)
    assert sorted(calls["uploads"]) == ["put://output.json"]
    assert calls["argv"][calls["argv"].index("--service-token") + 1] == "tok"


def test_job_runs_up_to_the_step_it_names(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WORK_DIR", tmp_path)
    calls = {"uploads": {}}
    fake_api(monkeypatch, calls)

    def run(argv, report_path):
        calls["task"] = json.loads(Path(argv[argv.index("--task") + 1]).read_text())
        report_path.write_text(json.dumps({"status": "ok"}))

    monkeypatch.setattr(si, "run", run)

    assert job.run_job({**EVENT, "stop_after": "FinalPos"})["status"] == "Completed"
    assert calls["task"]["stop_after"] == "FinalPos"
    assert si.ENABLED_STEPS not in calls["task"]["config"]


def test_job_runs_only_the_steps_it_names(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WORK_DIR", tmp_path)
    calls = {"uploads": {}}
    fake_api(monkeypatch, calls)

    def run(argv, report_path):
        calls["task"] = json.loads(Path(argv[argv.index("--task") + 1]).read_text())
        report_path.write_text(json.dumps({"status": "ok"}))

    monkeypatch.setattr(si, "run", run)

    steps = ["Segmentation", "MatchTeeth", "FinalPos"]
    assert job.run_job({**EVENT, "stop_after": "FinalPos", "steps": steps})["status"] == "Completed"
    assert calls["task"]["config"][si.ENABLED_STEPS] == steps
    assert calls["task"]["config"]["technical.WebServices.Environment"] == config.SI_ENVIRONMENT


def test_failed_report_becomes_a_failed_callback(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WORK_DIR", tmp_path)
    monkeypatch.setattr(config, "SI_BINARY", tmp_path / "SI")
    calls = {"uploads": {}}
    fake_api(monkeypatch, calls)

    class Process:
        returncode = 3
        stdout = "Console run: authorization failed"

    def subprocess_run(argv, **kwargs):
        task_path = Path(argv[argv.index("--task") + 1])
        (task_path.parent / "output.json").write_text(json.dumps({"status": "error", "error": "token refused"}))
        return Process()

    monkeypatch.setattr(si.subprocess, "run", subprocess_run)

    job.run_job(EVENT)

    assert calls["done"] == ("Failed", {"type": "AuthorizationFailed", "message": "token refused"})
    assert json.loads(calls["uploads"]["put://output.json"])["error"] == "token refused"


def test_failed_upload_of_the_report_keeps_the_error_of_the_run(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WORK_DIR", tmp_path)
    calls = {"uploads": {}}
    fake_api(monkeypatch, calls)

    def run(argv, report_path):
        report_path.write_text(json.dumps({"status": "error", "error": "no teeth"}))
        raise si.RunFailed("no teeth")

    def upload(url, path):
        raise OSError("S3 is down")

    monkeypatch.setattr(si, "run", run)
    monkeypatch.setattr(workflow_api, "upload", upload)

    job.run_job(EVENT)

    assert calls["done"] == ("Failed", {"type": "SIError", "message": "no teeth"})


@pytest.mark.parametrize(
    "change",
    [
        {"case_id": None},
        {"input_files": [{"download_url": "https://s3/a.stl", "path": "a.stl"}]},
        {"input_files": [{"role": "upper", "download_url": "https://s3/a.stl"}]},
    ],
)
def test_job_without_a_case_or_its_scans_fails_with_a_callback(monkeypatch, tmp_path, change):
    monkeypatch.setattr(config, "WORK_DIR", tmp_path)
    reported = {}
    monkeypatch.setattr(workflow_api, "complete", lambda url, status, error=None: reported.update(s=status, e=error))

    job.run_job({**EVENT, **change})

    assert reported["s"] == "Failed"
    assert reported["e"]["type"] == "ValueError"
