# Story: Report Pipeline Outcomes to the User

## User Story

As a user who has uploaded purchase PDFs, I want the status page to tell me when my job has finished or failed, and
what I can do about a failure, so that I am not left looking at "Processing" for a job that has already stopped.

## Context

`GET /pii-report-status` returns `job_status` from the DynamoDB tickets table. That design is correct and stays: **the
ticket row is the single source of truth for status**. The problem is that the pipeline almost never writes an outcome
to it.

Findings from `pii-application` at `ec5edd6` and `pii-infrastructure` at `3418084`:

- The last status written on the normal path is `PROCESSING`, set by the upload watcher. The state machine ends after
  `CalculatePII` and nothing writes `COMPLETED`.
- No state has a `Catch`. If a stage fails, the execution stops and the row stays on `PROCESSING`. This was seen in dev
  with a PDF that had too little data: the reason was visible only in CloudWatch.
- The one exception is Merge, which writes `FAILED_NO_VALID_INPUTS` itself when it finds no CSVs, then raises
  `NoValidInputsError`.
- The sweeper writes `UPLOAD_EXPIRED` when uploads do not all arrive in time.
- The calculator raises the same `PIICalculatorError` for too little data as for internal faults, so the state machine
  cannot tell them apart.

Part A in `pii-application` is the implementation scope of this story. Part B in `pii-infrastructure` is a separately
owned dependency, included here to define the integration contract. End-to-end user-visible acceptance requires both
parts and the deployed verification described below; the application agent must not claim that Part B or deployed
behavior has been verified locally.

## Design

1. **Stages raise; the state machine records.** A stage signals a user-fixable problem by raising a specifically named
   exception. The state machine catches it and writes the outcome to the ticket row. This also covers failures a stage
   cannot report itself, such as a Lambda timeout, an out-of-memory crash or a failed Batch job. Do not add DynamoDB
   access to Normalize, Classify or CalculatePII.
2. **Preserve Merge's outcome.** Merge currently writes `FAILED_NO_VALID_INPUTS`; the state machine must not overwrite it.
3. **Two kinds of failure.** Problems the user can fix get a specific message and a next step. Everything else gets one
   generic message. Technical detail stays in the logs.
4. **The status API owns the wording.** It maps the stored status and code to a message, and the frontend displays it.
5. **Status-write failures need operator attention.** Retry transient failures, then fail visibly and alert an operator
   for manual investigation and repair. Automatic recovery and a five-minute recovery target are not required.

### Data contract: tickets table

| Outcome | `job_status` | `error_code` (new, String) | Written by |
|---|---|---|---|
| Report calculated | `COMPLETED` | absent | State machine |
| Too little data | `FAILED` | `INSUFFICIENT_DATA` | State machine |
| Any other stage failure | `FAILED` | `PROCESSING_FAILED` | State machine |
| No usable PDFs | `FAILED_NO_VALID_INPUTS` | absent | Merge (unchanged) |
| Uploads incomplete at deadline | `UPLOAD_EXPIRED` | absent | Sweeper (unchanged) |

Use `COMPLETED`, not `COMPLETE`. Never store exception text, stack traces or purchase data in the row.

### Error catalog: status API

| `failure.code` | Derived from | `userActionable` | `failure.message` |
|---|---|---|---|
| `UPLOAD_EXPIRED` | `job_status = UPLOAD_EXPIRED` | `true` | Your upload expired before all the files arrived. Please start a new upload with all of your PDFs. |
| `NO_VALID_INPUTS` | `job_status = FAILED_NO_VALID_INPUTS` | `true` | We couldn't find any purchases in the files you uploaded. Please upload Amazon order history pages saved as PDFs. |
| `INSUFFICIENT_DATA` | `FAILED` + `INSUFFICIENT_DATA` | `true` | There isn't enough purchase history to calculate your inflation. Please upload at least four months in a row, with a purchase in each month. |
| `PROCESSING_FAILED` | `FAILED` + `PROCESSING_FAILED`, or a missing or unknown code | `false` | Something went wrong on our end. Please start a new upload to try again. |

Submit already rejects files without a `.pdf` extension, and files of the wrong size, with a 400 before a ticket exists.
A file that has a `.pdf` name but isn't a readable PDF ends up as `NO_VALID_INPUTS` if no other file is usable.

### API contract: `GET /pii-report-status`

The change is additive. Existing fields and `jobStatus` values keep their meaning. `failure` and the `upload` link appear
only for the failures in the catalog. The link is an API field only; this story does not add a frontend link or control.

```json
{
  "jobStatus": "FAILED",
  "uploadDeadlineAt": 1798412400,
  "expectedFileCount": 3,
  "failure": {
    "code": "INSUFFICIENT_DATA",
    "message": "There isn't enough purchase history to calculate your inflation. Please upload at least four months in a row, with a purchase in each month.",
    "userActionable": true
  },
  "links": [{ "rel": "upload", "href": "/spending-history" }]
}
```

A failed job still returns HTTP 200, because the status request itself succeeded. The object is named `failure` because
non-200 responses already use `error` as a string.

## Part A: `pii-application`

**Calculator** (`backend/PIICalculator`)

- Add `InsufficientDataError`, a subclass of `PIICalculatorError`, in `errors.py`.
- Raise it from both existing too-little-data checks in `calculator.py`: fewer than four months, and fewer than four
  contiguous months. Leave every other error as it is.
- The Lambda handler must re-raise it with its type intact, because the state machine matches on the class name.

**Status Lambda** (`backend/upload-watcher/src/upload_watcher/status_handler.py`)

- Read `error_code` along with the existing attributes.
- Put the error catalog in its own small module and add `failure` and `links` to the response as described above.
- Log a warning with the ticket ID when a `FAILED` row has a missing or unknown code.

**Frontend** (`frontend/src/api.ts`, `frontend/src/components/UploadFile.tsx`)

- Add the optional `failure` and `links` fields to `UploadStatus`.
- When `failure` is present, show `failure.message` in the existing `role="alert"` element. Do not add a second code to
  message mapping in the frontend.
- When `jobStatus` is `COMPLETED`, show that processing is complete.
- Keep the current `UPLOAD_EXPIRED` text as a fallback for when `failure` is absent.
- Do not add a control for the API-provided upload link.

**Docs**

- Update the status values in `team docs/Architecture.md`, which currently lists `PENDING` and `IN_PROGRESS`, and in
  `backend/upload-watcher/upload_watcher_deployment.md`.
- Add Karate end-to-end tests for the outcomes in the acceptance criteria. The developer runs them after both parts
  have been deployed; deployed verification is not part of the application agent's local work.

## Part B: `pii-infrastructure`
This part is out of scope for the application agent. It describes the separately owned infrastructure dependency;
coordinate its delivery in the `pii-infrastructure` repository.

All changes are in `Infrastructure/modules/datapipeline`, mainly `step_functions.tf`.

**New states.** Use the `arn:aws:states:::dynamodb:updateItem` integration.

| State | Writes | Then |
|---|---|---|
| `MarkCompleted` | `COMPLETED` | Succeeds |
| `MarkInsufficientData` | `FAILED`, `INSUFFICIENT_DATA` | `PipelineFailed` |
| `MarkProcessingFailed` | `FAILED`, `PROCESSING_FAILED` | `PipelineFailed` |
| `PipelineFailed` | nothing (`Fail` state) | Ends |

**Transitions.** Catchers are evaluated in order, so put the specific one first.

| Stage | Catch | Goes to |
|---|---|---|
| `Normalize` | `States.ALL` | `MarkProcessingFailed` |
| `Merge` | `NoValidInputsError` | Preserve `FAILED_NO_VALID_INPUTS`, then `PipelineFailed` |
| `Merge` | `States.ALL` | `MarkProcessingFailed` |
| `Classify` | `States.ALL` | `MarkProcessingFailed` |
| `CalculatePII` | `InsufficientDataError` | `MarkInsufficientData` |
| `CalculatePII` | `States.ALL` | `MarkProcessingFailed` |

`CalculatePII` goes to `MarkCompleted` on success instead of ending.

**Rules**

- Every catcher sets `ResultPath = "$.failure"`, so `$.ticket` is still available to the next state.
- Every status write is conditional: the row must exist and `job_status` must be `STARTING_PIPELINE` or `PROCESSING`.
  `STARTING_PIPELINE` is needed because a fast failure can happen before the watcher writes `PROCESSING`.
- Retry transient DynamoDB errors on all three writes. Do not retry a conditional check failure.
- After a failure write is rejected by its condition or exhausts retries, go to `PipelineFailed`. If `MarkCompleted`
  fails, the execution must fail visibly. A conditional failure must not create or overwrite a row or be retried
  indefinitely; distinguish it from transient failures that exhaust retries.
- A failed job must still show as a failed execution in Step Functions, so monitoring keeps working.
- Grant the Step Functions role `dynamodb:UpdateItem` on `var.tickets_table_arn` only.
- Preserve the existing payload mappings, `Retry` blocks, `ResultPath` values and `include_execution_data = false`.

**Manual recovery.** Provide an actionable operational alert for failed executions and document an investigation and
repair procedure in `docs/`. Include exhausted terminal-write retries, including `MarkCompleted`, and failures of
Merge's own status write. Operators must verify the ticket and intended outcome from available execution history and
logs before conditionally repairing an existing active row; never overwrite a terminal status or recreate a deleted row.
Execution history may contain sensitive payloads even when execution-data logging is disabled, so restrict access and
avoid copying sensitive data into alerts. An alert does not itself repair the ticket: it may remain non-terminal until
an operator acts, with no five-minute guarantee. Verify Merge's error contract; do not assume `NoValidInputsError`
proves its write succeeded.

Example of one write state:

```hcl
MarkInsufficientData = {
  Type     = "Task"
  Resource = "arn:aws:states:::dynamodb:updateItem"
  Parameters = {
    TableName           = var.tickets_table_name
    Key                 = { ticket_id = { "S.$" = "$.ticket" } }
    UpdateExpression    = "SET #status = :failed, #code = :code"
    ConditionExpression = "attribute_exists(#ticket) AND #status IN (:starting, :processing)"
    ExpressionAttributeNames = {
      "#ticket" = "ticket_id"
      "#status" = "job_status"
      "#code"   = "error_code"
    }
    ExpressionAttributeValues = {
      ":failed"     = { S = "FAILED" }
      ":code"       = { S = "INSUFFICIENT_DATA" }
      ":starting"   = { S = "STARTING_PIPELINE" }
      ":processing" = { S = "PROCESSING" }
    }
  }
  ResultPath = "$.statusWrite"
  # Add Retry for transient errors and Catch handling as specified above.
  Next = "PipelineFailed"
}
```

## Acceptance Criteria

Criteria 1–4 assume the relevant terminal-status write succeeds; otherwise the ticket may require manual repair.

1. A successful pipeline run leaves the row on `COMPLETED`, and the status API returns `jobStatus: "COMPLETED"` with no
   `failure`.
2. Data with fewer than four contiguous months leaves the row on `FAILED` with `INSUFFICIENT_DATA`, and the user sees
   that message on the status page.
3. If no uploaded PDF yields any purchases, the row stays on `FAILED_NO_VALID_INPUTS`, and the user sees the
   `NO_VALID_INPUTS` message.
4. Any other catchable failure in any of the four stages, including a Lambda timeout or a failed Batch job, leaves the
   row on `FAILED` with `PROCESSING_FAILED`, and the user sees only the generic message, subject to status-write failures below.
5. An expired upload returns `failure.code: "UPLOAD_EXPIRED"`.
6. No status write overwrites `COMPLETED`, `FAILED`, `FAILED_NO_VALID_INPUTS` or `UPLOAD_EXPIRED`, or creates a row.
7. No API response or ticket row contains exception text, S3 paths or purchase data.
8. Failed jobs appear as failed executions in Step Functions.
9. The status API still uses only the ticket ID supplied by the authorizer.
10. Exhausted terminal-status writes fail visibly and trigger an actionable operational alert; the documented manual
    procedure covers investigation and safe repair. No automatic recovery or recovery deadline is promised.

Criteria 1–5, 7 and 9 include application behavior and require Part A and deployed verification. Criteria 6, 8 and 10
also require behavioral verification of the deployed infrastructure; Terraform definition assertions alone do not
prove runtime error matching or alert delivery. Jobs excluded in Out of Scope are not covered by criterion 10.
Locally, the application agent verifies the calculator, status API and frontend against representative inputs and
records deployed and infrastructure criteria as pending rather than claiming end-to-end acceptance.

## Testing

Follow each repository's `.junie/guidelines.md`: write a failing test first, and keep coverage at 80% or higher.
Functionality that impacts APIs are tested with Karate tests located in the pii-application repository.

- **Calculator:** both too-little-data cases raise `InsufficientDataError` through the Lambda handler; other faults, such
  as a missing column, do not.
- **Status Lambda:** one test per catalog row, plus `COMPLETED`, `PROCESSING`, and `FAILED` with a missing and an unknown
  code. Existing tests still pass.
- **Frontend:** a user-fixable failure, the generic failure, `COMPLETED`, and the `UPLOAD_EXPIRED` fallback.
- **Terraform:** extend `modules/datapipeline/tests/ticket.tftest.hcl`, or add a test file beside it, to check every
  catcher and its order, `ResultPath`, the condition on each write, the values written, the `MarkCompleted` transition
  and the IAM scope. Run `scripts/run_infrastructure_unit_tests.sh`.
- **Status-write failures:** cover transient retries, exhausted retries for success and both failure outcomes, conditional
  failures for missing or terminal rows, failed execution transitions and alert configuration. Validate deployed alert
  delivery and the manual procedure rather than inferring runtime behavior from HCL.
- **Karate (Part A):** create end-to-end tests for success, insufficient data, no valid inputs, generic failure and
  upload expiry, including response shape and privacy assertions. Use synthetic data and a controlled way to induce
  failures; document prerequisites and cleanup. The developer runs them after deployment.

## Out of Scope

- Replacing the `/pii-report` mock with the real report. When that is built, it must check for `COMPLETED` first: the
  calculator writes an error file to the report's S3 location when it fails, so the file existing does not mean success.
- Automatic polling. The user still selects "Check upload status".
- Inference progress or place in the Batch queue.
- Telling the user which PDFs were skipped when others in the batch worked. The follow-up story "Tell the User Which
  PDFs Were Skipped" covers this.
- Bulk repair of rows already stuck on `PROCESSING` before this story is deployed.
- Automatic recovery of failed terminal-status writes and a guaranteed recovery deadline.
- Jobs that stop without reaching a catcher, such as a manually aborted execution. `States.ALL` also does not catch
  `States.Runtime` or `States.DataLimitExceeded`. These rows would stay on `PROCESSING`; a follow-up could have the
  sweeper check for them.

## Developer Handoff

The agent implements and tests locally. The developer deploys and verifies in dev.

1. Deploy Part A first: the calculator, the shared upload-watcher ZIP and the frontend. It works with the current state
   machine.
2. Deploy Part B. If Part B goes out first, too little data shows the generic message until the calculator is updated.
3. Run the Part A Karate tests in dev after both deployments. Also verify the page and execution with synthetic PDFs:
   one valid set, one set with too few months, and one file with no recognizable purchases; force one stage to fail.
   Check the ticket row, API response, page and execution for each case.
4. Exercise a controlled terminal-status write failure in dev, including a successful pipeline outcome; verify the
   failed execution, alert delivery and safe manual investigation and repair without exposing sensitive data.
5. To roll back, restore Part B first, then Part A.
