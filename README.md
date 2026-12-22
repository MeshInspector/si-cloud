# cloud-smileinspector

SI, run headless as an AWS Lambda behind workflow-jobs-service. The same envelope as
[dental-geometry-ml](https://github.com/MeshInspector/dental-geometry-ml)'s `geom-lambda`: the service
invokes the function with the job, the wrapper hands the job to the binary and calls the service back. What
SI does is what the matching service does: it opens the job's case, prepares the model from its scans
(segmentation, teeth matching, gingiva) and saves it back as a case SI and the portal open.

```
client ──POST /v1/model-preparation──▶ workflow-jobs-service ──invoke (Event)──▶ cloud-smileinspector-<env>
        ◀──GET  /v1/model-preparation/{id}──      ▲                                  │ SI --task …
                                                  └──── output/presigned-urls, callback ──┘
```

| Path | What |
|---|---|
| `si-lambda/` | the Lambda image: `bootstrap.sh` (Xvfb, software GL), `handler.py`, `app/` (the wrapper), tests |

## The job

workflow-jobs-service creates a `MODEL_PREPARATION` job on two scans of a case, one `upper` and one `lower`,
and invokes the function with:

```json
{
  "job_uid": "...",
  "case_id": "...",
  "job_type": "model-preparation",
  "callback_url": "https://api.<env>.meshlib.io/v1/model-preparation/<job_uid>/callback",
  "output_presigned_urls_url": "https://api.<env>.meshlib.io/v1/model-preparation/<job_uid>/output/presigned-urls",
  "input_files": [
    { "role": "upper", "path": "model-preparation/<job_uid>/input/upper.stl", "download_url": "https://s3/..." },
    { "role": "lower", "path": "model-preparation/<job_uid>/input/lower.stl", "download_url": "https://s3/..." }
  ],
  "service_token": "...",
  "stop_after": "FinalPos",
  "steps": ["Segmentation", "MatchTeeth", "FinalPos"],
  "metadata": { "caseName": "demo", "config": { "technical.GlobalOcclusalDirection": [0, 1, 0] } }
}
```

One run, the way `geom-lambda` runs `DgmlService -segmentation task.json`, with the task.json and the report laid out as
theirs (transport fields in snake_case, case parameters in camelCase):

1. Write `/tmp/<run>/task.json` (the SI task format):
   ```json
   {
     "scenario": "fast-forward",
     "stop_after": "MatchTeeth",
     "case_id": "<case_id of the job>",
     "scan_upper": "model-preparation/<job_uid>/input/upper.stl",
     "scan_lower": "model-preparation/<job_uid>/input/lower.stl",
     "upload_result": true,
     "charge_export": false,
     "output_status": "output.json",
     "config": { "technical.WebServices.Environment": "dev", "...": "the defaults below" },
     "metadata": { "caseName": "demo", "config": { "technical.GlobalOcclusalDirection": [0, 1, 0] } }
   }
   ```
   The scans are the job's inputs, by their paths in the case: SI downloads them itself and does not
   search the case for them by name, so other files of the case - the inputs of earlier AI jobs among them - are
   never taken for scans.
2. Run `SI --task /tmp/<run>/task.json --window-mode hide --service-token …` under `xvfb-run`, or the console
   `SmileInspectorConsole --task … --log-level info --service-token …`, with no display - the task names its
   scenario: `fast-forward` up to `stop_after` - the job's, `MatchTeeth` when it names none - the result saved to
   the case (`upload_result`). Which steps it takes is the job's `steps`, set in the task as
   `technical.Workflow.FastForward.Enabled.Orthodontical`, or without them the account's list. SI locks the case,
   sets it IN_PROGRESS, runs its AI steps as workflow-jobs-service jobs of that case, matches the teeth, saves the
   case to it (`case_si_<case>.zip`, its preview), sets it DONE and unlocks it. `charge_export: false` leaves out
   the export charge of the matching service: the job is charged once, by the service.
3. Read `output.json`, SI's report, with the fields of DgmlService's: `status` (`ok` or `error`, with
   `error`), `task`, `caseName`, `unknown_fields`, and `case_id`, `output_url`. Anything but `ok`, or no report at all,
   is a failure.
4. Upload `output.json` into `model-preparation/<job_uid>/result/` of the case, next to the `request.json`
   workflow-jobs-service wrote at the start - the same files a geom job leaves. A failed run keeps its report too, as
   long as SI got far enough to write one, so the case shows why. task.json stays in `/tmp`.
5. POST `Completed`, or `Failed` with `{type, message}`, to `callback_url` with `X-Authorization`.

The callback goes out on every path the wrapper survives. One it does not - a timeout, an out-of-memory kill - is
reported by Lambda itself: the function's on-failure destination is workflow-jobs-service's `job-failure-reporter`,
which posts `Failed` for the job, as for the geom Lambda; with no retry, a dead run is not started again.

The outcome is the report, not the exit code: under software GL SI can crash on teardown after the
report is written.

### `metadata`

New SI parameters need no change in workflow-jobs-service or here: `metadata` goes into the
task.json as the client sent it, and SI lays it over the task field by field - `caseName`,
`patientFirstName`, `patientLastName` and `config` (nested objects or dotted keys). The scans, the output and the
case are taken from the task only, so a caller cannot change them. A field SI does not read is not an
error: it is listed under `unknown_fields` of `output.json` and in the log.

`config` comes over the defaults of the task: the `SI_ENVIRONMENT` backend, export-quality gingiva, `.ply` meshes.
The wrapper refuses a `metadata.config` under `technical.WebServices`, which says where SI sends the
service token; that fails the job.

The job is charged by workflow-jobs-service once it completes: the `MODEL_PREPARATION` metered action of CMS,
billed as `cloud:MODEL_PREPARATION`. The AI steps inside are charged as AI jobs of their own.

### The token

SI runs AI stages itself (`/v1/segmentation`, `/v1/articulation`), so it needs a session.
workflow-jobs-service issues a service token for the job's user with the job's permissions —
`cms_cases_*`, `allow_model_preparation`, `allow_ai_segmentation`, `allow_ai_articulation`, as far as the caller has
them — for `cloud-si.token-ttl-seconds` (1800 by default; the token service allows up to 3600), and
SI signs in with it through `--service-token`: a flag, never a field of task.json, which is a file on
disk. It is masked in the log line of the command.

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `SI_BINARY` | the executable: `SmileInspector` or `SmileInspectorConsole` decides the command | `/app/bin/SmileInspector`, a build arg of the image |
| `SI_ENVIRONMENT` | `technical.WebServices.Environment`: `dev`, `qa`, `production` | `dev`, Terraform per env |
| `INTERNAL_API_KEY_PARAM` | SSM `SecureString` with the shared key | `/services/workflow-jobs-service/INTERNAL_API_KEY` |
| `RUN_TIMEOUT_SECONDS` | kills the subprocess | `840`, Terraform: timeout minus 60 |
| `HTTP_TIMEOUT_SECONDS` | uploads, callback | `60` |
| `WORK_DIR` | scratch space of one run | `/tmp` |

## Building

SI is not built here. Its own CI, *Build Ubuntu x64 and Docker image* with `PUSH_TO_ECR`, pushes
`smileinspector:<tag>` to the ECR of each environment; the Lambda image is `si-lambda/Dockerfile` on top of it, so a
change of the wrapper builds in minutes, and a new SI is a new tag. The console image `smileinspector-console:<tag>`
makes the same Lambda with `--build-arg SI_BINARY=/app/bin/SmileInspectorConsole`.

Locally, with a SI image at hand (pulled from ECR, or built from the SI repository with
`docker build -f linux/docker/Dockerfile --target full -t smileinspector:local .` after its Linux build):

```bash
docker build --build-arg BASE_IMAGE=smileinspector:local -t cloud-smileinspector si-lambda
# or, from --target console:
docker build --build-arg BASE_IMAGE=smileinspector-console:local \
  --build-arg SI_BINARY=/app/bin/SmileInspectorConsole -t cloud-smileinspector-console si-lambda
```

Tests of the wrapper: `cd si-lambda && pip install boto3 pytest && pytest tests -q`.

# License

The source code in this repository is licensed under the GNU General Public License v3.0 only (`GPL-3.0-only`). The full text is in [LICENSE](LICENSE).
