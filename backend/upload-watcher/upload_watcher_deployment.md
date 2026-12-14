# UploadWatcher Deployment & Local Validation

## Overview

UploadWatcher coordinates batch uploads after Submit has created an
`AWAITING_UPLOAD` ticket and returned presigned URLs:

```text
Submit ──► presigned S3 PUTs ──► UploadWatcher ──► Step Functions
                    │
                    └── scheduled sweeper expires incomplete batches and retries starts
```

The browser retries transient PUT failures independently (up to three attempts
with backoff). If a file still cannot be uploaded, the user can start a new
batch; resuming an expired ticket is not supported. The status route lets the
authenticated client check `AWAITING_UPLOAD`, `UPLOAD_EXPIRED`,
`STARTING_PIPELINE`, and `PROCESSING` without submitting a ticket ID of its own.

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
`upload-watcher.zip`. The archive can be shared by the event handler, sweeper,
and status handler Lambdas; configure each function with its own handler below.

### Lambda Configuration

| Function | Handler | Runtime | Architecture | Memory | Timeout |
|---|---|---|---|---|---|
| S3 event watcher | `upload_watcher.lambda_handler.handler` | `python3.12` | `arm64` | `256 MB` | `30 seconds` |
| Scheduled sweeper | `upload_watcher.sweeper.handler` | `python3.12` | `arm64` | `256 MB` | `60 seconds` |
| Authenticated status | `upload_watcher.status_handler.handler` | `python3.12` | `arm64` | `256 MB` | `10 seconds` |

Configure the environment variables each handler actually uses:

| Variable | Required by | Description |
|---|---|---|
| `TICKETS_TABLE_NAME` | All three | DynamoDB table containing ticket and upload state |
| `UPLOADS_BUCKET_NAME` | Watcher and sweeper | Bucket receiving presigned PDF uploads |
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
machine with the ticket ID as the execution name and input:

```json
{"input-s3-uri":"s3://<uploads-bucket>/uploads/<ticketId>"}
```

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

Deploy `upload_watcher.status_handler.handler` as the protected `GET
/pii-report-status` integration. The API Gateway custom authorizer must supply
`ticketId` in `requestContext.authorizer` (or
`requestContext.authorizer.lambda` for HTTP API Lambda authorizers). The handler
uses only that trusted context value, reads status/deadline/count, and never
accepts a caller-supplied ticket ID. Add an API-root link with relation
`upload-status`; the frontend sends `Authorization: Ticket <ticketId>:<secret>`
to that link. The route returns `jobStatus`, optional `uploadDeadlineAt`, and
optional `expectedFileCount`; it never returns the secret hash.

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

## Direct Testing

Run unit tests from the project directory:

```bash
cd backend/upload-watcher
uv run pytest --cov=upload_watcher --cov-report=term-missing
```

The tests use mocked S3, DynamoDB, and Step Functions clients and cover
paginated reconciliation, count-short and complete batches, conditional races,
execution retries, expiry, legacy tickets, and status authorization.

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
- Deploy Submit with the deadline attribute first, then watcher and sweeper,
  then wire the protected status route and API-root link. Existing rows without
  the attribute are intentionally not auto-expired.