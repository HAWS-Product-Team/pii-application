# Story 3 — Align PDF and Merge Ticket Contracts

## User Story

As a user submitting documents, I want the PDF and Merge Lambdas to process the same alphanumeric ticket and upload 
location as Submit and the watcher, so that a pipeline job can process my uploaded files.

## Context

Submit generates an alphanumeric ticket, for example `01MAJMY94FN2ZAE814HVKTQZ7V`, and the watcher starts the 
pipeline with an upload URI such as `s3://<input-bucket>/uploads/<ticket>/`. 
The observed dev execution failed in `pdf2csv` because it interpreted `uploads` as a numeric ticket. 
The reviewed Merge source has the same numeric-first-segment assumption.

## Scope and Contract

- Update `pdf2csv` and Merge in the application repository to use the explicit `ticket` event field rather than 
derive a numeric ticket from the first S3 key segment. Story 14 supplies this field to Normalize; 
the state machine already supplies it to Merge.
- Require an explicit `ticket` containing a 26-character ULID and an input URI exactly of the form
`s3://<bucket>/uploads/<ticket>/`, including the trailing slash. The URI ticket must match the event ticket.
Reject missing, malformed, or inconsistent fields with actionable errors; avoid logging sensitive contents.
- Except for the changes specified here, preserve existing pipeline behavior and output locations: `pdf2csv` produces per-document CSVs alongside 
PDFs for Merge, and Merge writes to its supplied `output-s3-uri`. Preserve the downstream CSV and report paths; 
do not change Submit, the watcher, or ticket generation as part of this story.
- Do not support the old numeric-path contract or events without an explicit ticket; leave legacy callers
unchanged. Identify affected callers and coordinate the breaking change and deployment with the owner.
- Process PDFs independently: if a PDF is invalid, empty, blank, or produces no recognizable records,
do not produce a CSV for it. Log the error and the PDF's S3 key, without logging document contents, and
continue processing other PDFs. A header-only or empty CSV is not a valid conversion. Do not report
individual PDF conversion errors to the client.
- If Merge finds no CSV inputs, mark the job's `jobStatus` as `FAILED_NO_VALID_INPUTS`. Determine and
document the existing job-status integration and any required cross-repository coordination before
implementation; do not assume that raising a Lambda exception alone sets this status.

## Acceptance Criteria

- Unit tests written before implementation cover an alphanumeric ticket and matching `uploads/<ticket>/` URI for 
both handlers, including the actual event fields supplied by Step Functions.
- Tests cover missing or malformed ULIDs and URIs, mismatched ticket and prefix, missing trailing slash,
and rejection of legacy numeric-path events without an explicit ticket.
- Tests cover a mixture of valid and invalid PDFs, all-invalid inputs, empty and blank PDFs, and
empty or header-only conversion results. Verify that only valid conversions produce CSVs, failures are
logged with the PDF S3 key without document contents, and individual conversion errors are not sent to
the client. Verify that no CSV inputs cause `jobStatus` to become `FAILED_NO_VALID_INPUTS`.
- With compatible ZIPs and infrastructure [Story 12.5](https://github.com/HAWS-Product-Team/pii-infrastructure/blob/main/prompts/Story%2012.5%20Pipeline%20ticket%20infrastructure.md) deployed in dev, a synthetic valid PDF submitted through the normal 
ticket/upload flow reaches Normalize and Merge without a ticket-format error. Verify their inputs, per-document CSVs, 
merged CSV, execution history, and final status; inspect downstream outputs if the execution succeeds.
- Record any later-stage contract failure separately rather than assuming those stages work. Verify application 
test coverage meets the project's agreed threshold and document build, deployment, compatibility, 
and rollback steps for both ZIPs.

## Coordination

The developer will manually deploy the application and infrastructure changes and perform dev verification.
Review the dev plan, coordinate the breaking contract change with affected callers, and use non-sensitive test data.
Automatic notifications and the sweeper may start jobs during deployment. Do not change production without authorization.

## Integration and deployment notes

- The ticket table stores `job_status` under `ticket_id`; the status API exposes it as `jobStatus`.
  The watcher sets `STARTING_PIPELINE` before starting the execution and then conditionally sets
  `PROCESSING`. The current pipeline definition has no failure catch or status update. An execution
  failure alone does not set `FAILED_NO_VALID_INPUTS`. The status writer must handle both watcher
  states without overwriting an unrelated terminal state, and surface write failures.
- The infrastructure owner must coordinate the status writer, its DynamoDB permission and configuration,
  and the Normalize `ticket` mapping. Story 12.5 adds that mapping but does not implement this status.
  Direct Lambda callers and the numeric examples in the existing deployment guides use the old contract;
  migrate callers together rather than deploying a compatibility path.
- Merge requires `TICKET_TABLE_NAME` and `dynamodb:UpdateItem` permission on that table. With no CSVs it
  conditionally writes `FAILED_NO_VALID_INPUTS` for an existing ticket in `STARTING_PIPELINE`, `PROCESSING`,
  or that same failure state, then raises `NoValidInputsError` to stop the pipeline. Configuration and write
  errors fail the invocation without claiming the status was saved. Infrastructure must configure and verify
  the permission and environment variable before enabling the new ZIP.
- Build the Python 3.12 arm64 ZIPs with `backend/pdf2csv/build_n_package_lambda.sh` and
  `backend/merge/build_n_package_lambda.sh`; record their digests and retain the prior artifacts and
  state-machine definition. The build scripts use Docker and replace their local build directories and ZIPs.
- For dev, coordinate a controlled window with the owner: stop or safely drain new starts from both S3
  notifications and the sweeper, account for running executions and direct callers, deploy both ZIPs and
  compatible infrastructure/status integration, then resume starts. Verify with synthetic valid and invalid
  PDFs, checking Lambda inputs, CSV artifacts, execution history, persisted status and the status API; record
  downstream failures separately. Roll back both ZIPs and the state-machine/status changes together under
  the same safeguards. Production deployment requires separate authorization.