# UploadWatcher Deployment & Local Validation

## Overview

UploadWatcher coordinates batch uploads after Submit has created an
`AWAITING_UPLOAD` ticket and returned presigned URLs:

**Story 2 rollout pending:** The application source uses the five-field start
input below, but deployed artifact versions and infrastructure wiring have not
been verified. Do not enable the S3 notification until compatible artifacts and
the downstream pipeline have been verified together.

```text
Submit ──► presigned S3 PUTs ──► UploadWatcher ──► Step Functions
                    │
                    └── scheduled sweeper expires incomplete batches and retries starts
```

The browser retries transient PUT failures independently (up to three attempts
with backoff). If a file still cannot be uploaded, the user can start a new
batch; resuming an expired ticket is not supported. The status route lets the
authenticated client check `AWAITING_UPLOAD`, `STARTING_PIPELINE`, `PROCESSING`,
`COMPLETED`, `FAILED`, `FAILED_NO_VALID_INPUTS`, and `UPLOAD_EXPIRED` without
submitting a ticket ID of its own. Pipeline terminal writes require the separately
owned infrastructure changes and deployed verification.

## Lambda Deployment

### Prerequisites

- Docker with arm64 emulation support
- Python 3.12 and `uv`
- `zip`, `shasum` (or `sha256sum`)

### Building the Package

Run from `backend/upload-watcher`:

```bash
uv lock
chmod +x build_n_package_lambda.sh
./build_n_package_lambda.sh
```

The script exports the locked production dependencies, installs them into a
Python 3.12 / Linux arm64 staging directory inside the AWS Lambda base image,
adds the `upload_watcher` package, removes test/build artifacts, and creates
`upload-watcher.zip` for the event handler and sweeper. The status Lambda has
its own package; build it from `backend/status-handler` using
`uv lock` and `./build_n_package_lambda.sh`. Each archive contains its own copy
of the shared `failure-catalog` package.

### Lambda Configuration

| Function | Handler | Runtime | Architecture | Memory | Timeout |
|---|---|---|---|---|---|
| S3 event watcher | `upload_watcher.lambda_handler.handler` | `python3.12` | `arm64` | `256 MB` | `30 seconds` |
| Scheduled sweeper | `upload_watcher.sweeper.handler` | `python3.12` | `arm64` | `256 MB` | `60 seconds` |
| Authenticated status (`status-handler.zip`) | `status_handler.lambda_handler.handler` | `python3.12` | `arm64` | `256 MB` | `10 seconds` |

Configure the environment variables each handler actually uses:

| Variable | Required by | Description |
|---|---|---|
| `TICKETS_TABLE_NAME` | All three | DynamoDB table containing ticket and upload state |
| `UPLOADS_BUCKET_NAME` | Watcher and sweeper | Bucket receiving presigned PDF uploads |
| `OUTPUT_BUCKET_NAME` | Watcher and sweeper (Story 2 artifact) | Bucket for the final PII report |
| `STATE_MACHINE_ARN` | Watcher and sweeper | ARN of the Standard Step Functions state machine |

Submit separately configures `PRESIGNED_EXPIRY_SECONDS=900`,
`UPLOAD_DEADLINE_SECONDS=3600`, and `TICKET_TTL_SECONDS=86400` by default. Require
`PRESIGNED_EXPIRY_SECONDS < UPLOAD_DEADLINE_SECONDS < TICKET_TTL_SECONDS`; Submit
rejects invalid upload-deadline configuration. It persists
`upload_deadline_at` as epoch seconds on the ticket row. DynamoDB TTL remains
based on `expires_at`; TTL is eventual cleanup and must not drive the upload
state transition.

## Event and State Contracts

### S3 ObjectCreated

Configure an S3 `ObjectCreated` notification for prefix `uploads/` to invoke the
watcher. The handler accepts the standard S3 notification `Records` shape and
URL-decodes each key before extracting `uploads/<ticketId>/...`. It counts PDF
objects under that prefix using paginated `ListObjectsV2` calls. For tickets with
an upload deadline, only objects whose `LastModified` is at or before that
deadline count toward completion.

When all expected PDFs are present, DynamoDB conditionally changes
`AWAITING_UPLOAD` to `STARTING_PIPELINE`. It then starts the Standard state
machine with the ticket ID as the execution name. The required Story 2 input
for both the watcher and sweeper is:

```json
{
  "uploads": "s3://<uploads-bucket>/uploads/<ticketId>/",
  "ticket": "<ticketId>",
  "inputCsv": "s3://<uploads-bucket>/<ticketId>/purchase_data.csv",
  "classifiedCsv": "s3://<uploads-bucket>/<ticketId>/classified.csv",
  "piiReportJson": "s3://<output-bucket>/<ticketId>/pii-report.json"
}
```

The trailing slash on `uploads` is required. The execution name does not
populate `ticket`. Both handlers reject missing bucket configuration, and the
watcher ignores unexpected event buckets and invalid or non-matching decoded
keys. Older artifacts send the incompatible single-field `input-s3-uri` input.

After Step Functions accepts the start, the handler conditionally changes the
ticket to `PROCESSING`. `ExecutionAlreadyExists` is treated as accepted, so a
retry after an ambiguous response does not start a duplicate execution. Other
AWS failures surface for retry; `STARTING_PIPELINE` remains durable until a
later S3 event or scheduled sweep retries it.

### Scheduled sweeper

Create an EventBridge Scheduler or EventBridge rule that invokes
`upload_watcher.sweeper.handler` every five minutes. It scans tickets in
`AWAITING_UPLOAD` and `STARTING_PIPELINE`:

- Before `upload_deadline_at`, an awaiting ticket is left unchanged.
- At or after its deadline, S3 is reconciled first. A complete batch starts the
  pipeline; an incomplete one is conditionally changed to `UPLOAD_EXPIRED`.
- A `STARTING_PIPELINE` ticket retries the same ticket-named Step Functions
  execution and advances to `PROCESSING` after acceptance.
- Legacy awaiting rows without `upload_deadline_at` are not expired by the
  sweeper. Let them finish through S3 events or handle them through an explicit
  migration; do not infer a deadline from DynamoDB TTL.

The conditional status updates ensure expiry cannot overwrite a concurrent
transition to `STARTING_PIPELINE`, and the processing transition cannot
overwrite a later status.

### Authenticated upload status

Deploy `status_handler.lambda_handler.handler` from `status-handler.zip` as the protected `GET
/pii-report-status` integration. The API Gateway custom authorizer must supply
`ticketId` in `requestContext.authorizer` (or
`requestContext.authorizer.lambda` for HTTP API Lambda authorizers). The handler
uses only that trusted context value, reads status/deadline/count/error code, and never
accepts a caller-supplied ticket ID. Add an API-root link with relation
`upload-status`; the frontend sends `Authorization: Ticket <ticketId>:<secret>`
to that link. The route returns `jobStatus`, optional `uploadDeadlineAt`, and
optional `expectedFileCount`; catalogued failures add `failure` and an API-only
`upload` link. Unknown or absent error codes on `FAILED` use the generic failure
message and log a warning. The route never returns the secret hash or raw errors.

Allow the `OPTIONS` preflight through without Ticket authorization (or configure
API Gateway to answer it directly) and allow the `Authorization` header from the
frontend origin.

### IAM and infrastructure wiring

- Watcher role: `s3:ListBucket` constrained to `uploads/*`, DynamoDB `GetItem`
  and `UpdateItem` on the tickets table, and `states:StartExecution` on the
  configured state machine.
- Sweeper role: DynamoDB `Scan` and `UpdateItem`, S3 `ListBucket` constrained to
  `uploads/*`, and `states:StartExecution` on the configured state machine.
- Status role: DynamoDB `GetItem` on the tickets table only.
- Permit S3/EventBridge to invoke the matching Lambda functions and keep the
  S3 notification prefix scoped to `uploads/`.
- The state machine must be Standard: Express executions do not support the
  ticket-named idempotency behavior used here.

The infrastructure and API Gateway route are managed outside this repository;
deploy them before relying on expiry status or automated sweeping.

For Story 2, the infrastructure owner must pass
`module.datapipeline.output_bucket_name` to the upload-watcher module as a new
`output_bucket_name` input and set `OUTPUT_BUCKET_NAME` for both watcher and
sweeper, retaining `UPLOADS_BUCKET_NAME` as the input bucket. Deploy the same
compatible application artifact to both handlers. Keep the existing S3
notification Terraform precondition in place until the start contract and all
downstream paths are reconciled and verified end to end; do not bypass it to
enable notifications.

The separate [infrastructure repository](https://github.com/HAWS-Product-Team/pii-infrastructure)
source at commit `8e71638a871a4473ceb8b9f69e47d459f0997b9e` has no
upload-watcher module in its tree. Its `Infrastructure/modules/datapipeline/step_functions.tf`
maps `$.uploads` to both normalizer URIs and to the merge input, and maps
`$.inputCsv` to the merge output. The merge implementation in this repository
expects CSV input with a numeric ticket in the first key segment, not the
`uploads/<ticketId>/` PDF prefix. These source observations do not establish
what is deployed or prove the pipeline works. Reconcile the deployed state
machine mappings, PDF-to-CSV intermediate paths, classifier and report
destinations and all artifact versions before enabling notifications. Bucket
configuration alone does not create any CSV or report.

### Coordinated cutover and recovery

1. Deploy Submit's deadline attribute first. Arrange a maintenance window: stop
   new old-contract starts from both S3 notifications and the sweeper, including
   queued/in-flight invocations, without discarding upload events. Reconcile
   uploads after the window.
2. With automatic start sources paused, selectively retry only existing
   `STARTING_PIPELINE` tickets using the old artifact and unchanged bucket
   configuration. Repeatedly inspect the table
   until no such rows or in-flight old starts remain; investigate ambiguous starts
   against execution history and input. `ExecutionAlreadyExists` alone does not
   prove an execution used the new payload.
3. Coordinate compatible state machine and watcher/sweeper artifact versions,
   configure both bucket names, and keep both start sources stopped while
   versions are mixed. Never retry a pending start with a changed payload or
   bucket configuration. If the drain or deployment fails, keep starts paused;
   restore the matching old versions and configuration only after inspecting
   execution history and resolving any new-contract pending starts separately.
4. With the notification precondition retained, the owner validates in dev using
   controlled invocations. Verify exact inputs from each handler, encoded and
   invalid keys, unexpected buckets, missing bucket configuration, retries,
   complete and incomplete batches at the deadline, and a start interrupted
   across deployment. Confirm paginated PDF counting excludes post-deadline
   objects; complete batches start before expiry, and legacy rows without a
   deadline are not automatically expired.
5. Record the evidence below, obtain the owner's approval, then enable event and
   scheduled processing through the infrastructure's normal gated deployment.
   Reconcile uploads accumulated during the pause and monitor executions and
   `STARTING_PIPELINE` rows. If validation fails, leave starts paused and
   investigate; do not change payloads on pending retries.

### Dev verification evidence — pending owner deployment

- Environment, date, operator and infrastructure revision: **pending**.
- Deployed state machine definition/version and watcher, sweeper, normalizer,
  merge, classifier and calculator artifact versions: **pending**.
- Ticket/execution name and exact five-field execution input for each handler:
  **pending** (use non-sensitive test data).
- PDF-to-CSV intermediate outputs, merged and classified CSV locations, and
  final PII report location and contents: **pending**.
- Deadline, invalid-event, missing-configuration and cross-deployment retry
  results, including the verified old-contract drain: **pending**.

## Direct Testing

Run unit tests from the project directory:

```bash
cd backend/upload-watcher
uv run pytest --cov=upload_watcher --cov-report=term-missing
```

The tests use mocked S3, DynamoDB, and Step Functions clients and cover
paginated reconciliation, count-short and complete batches, conditional races,
execution retries, expiry, and legacy tickets. Run status authorization tests
separately from `backend/status-handler` with
`uv run pytest --cov=status_handler --cov-report=term-missing`.

For a deployed invocation, prepare a real ticket with uploaded test PDFs and
invoke the S3 handler with the matching event:

```bash
aws lambda invoke \
  --function-name pii-upload-watcher-dev \
  --payload '{"Records":[{"s3":{"bucket":{"name":"<uploads-bucket>"},"object":{"key":"uploads%2F<ticketId>%2Fstatement.pdf"}}}]}' \
  --cli-binary-format raw-in-base64-out response.json
```

Invoke the scheduled reconciliation directly with an empty event:

```bash
aws lambda invoke \
  --function-name pii-upload-sweeper-dev \
  --payload '{}' \
  --cli-binary-format raw-in-base64-out response.json
```

Use the protected API route, rather than direct invocation, to verify status
authorization. Never put a real secret or presigned URL in logs, shell history,
or shared test fixtures.

## Retention and Rollout Notes

- The sweeper marks incomplete tickets `UPLOAD_EXPIRED`; it does not delete
  partial S3 objects. Configure an S3 lifecycle backstop for the upload prefix
  only after confirming its expiration period exceeds the maximum pipeline
  processing/recovery time. A blanket lifecycle rule can otherwise delete PDFs
  still needed by a running pipeline.
- Presigned URLs expire independently from `upload_deadline_at`. The default
  one-hour upload deadline is intentionally longer than the 15-minute URL
  lifetime; users should retry transient PUT failures while their URL is valid.
- Ticket credentials remain valid until `expires_at` (24 hours by default), so
  users can read `UPLOAD_EXPIRED` after the upload deadline. Once the credential
  itself expires, the authorizer correctly denies status access.
- Deploy Submit with the deadline attribute first and follow the coordinated
  cutover above before enabling watcher and sweeper starts. Wire the protected
  status route and API-root link; existing rows without the attribute are
  intentionally not auto-expired.