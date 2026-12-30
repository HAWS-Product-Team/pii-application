# Deployed pipeline outcome tests

These tests require Part A and the separately owned Part B deployed to an isolated dev environment. They do not create or alter tickets, trigger failures, or verify infrastructure transitions themselves. Never use real purchase information.

Prepare five distinct tickets through the normal upload API using synthetic PDFs that satisfy the upload size limits:

1. A valid set with at least four contiguous months of purchases; wait for `COMPLETED`.
2. A set with fewer than four contiguous months; wait for `FAILED` / `INSUFFICIENT_DATA`.
3. PDFs with no recognizable purchases; wait for `FAILED_NO_VALID_INPUTS`.
4. A valid set with a catchable stage failure induced through an operator-controlled, temporary dev-only fault (for example a disposable classifier job definition that exits nonzero); restore the configuration immediately afterwards and wait for `FAILED` / `PROCESSING_FAILED`. Do not modify a ticket directly to simulate the outcome.
5. Create an upload session and leave at least one file unuploaded until the deadline and sweeper have passed; wait for `UPLOAD_EXPIRED`.

Use the execution history and ticket row to verify the intended outcome for each case; the status tests alone cannot establish that the pipeline produced it. Restrict access to execution history and logs, which may contain sensitive payloads. Supply the five corresponding `<ticket>:<secret>` credentials in `OUTCOMES_COMPLETED_TOKEN`, `OUTCOMES_INSUFFICIENT_TOKEN`, `OUTCOMES_NO_INPUTS_TOKEN`, `OUTCOMES_GENERIC_TOKEN`, and `OUTCOMES_EXPIRED_TOKEN`; set `OUTCOMES_BASE_URL` to the dev API base URL. Never commit credentials or paste them into logs. The default Karate reporting may capture request headers and responses: run only with synthetic data, restrict access to reports, and remove reports using your organization's retention procedures.

From `backend/tests/API Tests`, run:

```bash
java -jar karate-2.1.0.jar run OutcomeTests/pipeline-outcomes.feature
```

Afterwards restore any modified dev configuration, remove the synthetic test objects and tickets according to the environment's approved cleanup procedure, and clear credentials from the environment. Separately verify status-write failure alerts and safe manual repair as described in the story; these tests do not cover them.