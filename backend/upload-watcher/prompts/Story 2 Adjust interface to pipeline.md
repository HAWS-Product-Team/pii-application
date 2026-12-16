## New Requirements: Pipeline Start Input

These supersede the single `input-s3-uri` input. The watcher and sweeper must both start the existing state machine with the same five-field JSON input:

```json
{
  "uploads": "s3://<input-bucket>/uploads/<ticket-number>/",
  "ticket": "<ticket-number>",
  "inputCsv": "s3://<input-bucket>/<ticket-number>/purchase_data.csv",
  "classifiedCsv": "s3://<input-bucket>/<ticket-number>/classified.csv",
  "piiReportJson": "s3://<output-bucket>/<ticket-number>/pii-report.json"
}
```

### Infrastructure changes

- Pass `module.datapipeline.output_bucket_name` to the upload-watcher module through a new `output_bucket_name` input. Expose it as `OUTPUT_BUCKET_NAME` in both the watcher and sweeper Lambda environments; retain `UPLOADS_BUCKET_NAME` for the input bucket.
- Deploy a compatible application artifact for both handlers. Keep the existing S3 notification Terraform precondition in place until the start contract and downstream paths are reconciled and verified end to end.

### Application changes

- For an S3 object-created event, decode and validate the object key under `uploads/<ticket-number>/`, extract the ticket number, and use the input bucket and configured output bucket to construct the five fields above. The event names an object, not just the ticket prefix. Preserve the trailing slash on `uploads`.
- Have the sweeper construct the identical input from the ticket being reconciled and the configured bucket names, including on retries. Both handlers must use the ticket number as the execution name; the execution name does not populate the `ticket` input field.
- Keep the input and execution name stable across retries and preserve the existing conditional transitions and handling of `ExecutionAlreadyExists`. Start only when the required uploads are complete; expire incomplete uploads at the deadline instead.
- Add tests for both handlers' exact inputs, encoded and invalid S3 keys, retries, and missing bucket configuration. Verify with the deployed pipeline artifacts that the upload prefix and derived CSV/report paths are accepted and produced as intended; configuring a bucket does not itself create these objects.

### Review findings and acceptance details

- The start call lives in the shared `src/upload_watcher/workflow.py`, not in either handler. Pass the output bucket through both handlers into that shared path so event-driven starts and sweeper retries cannot diverge. Continue ignoring records from unexpected buckets and malformed or non-matching keys.
- Preserve the existing deadline semantics: count PDFs using paginated S3 listings, excluding objects modified after the deadline; at or after the deadline, start a complete batch before considering expiry. Legacy awaiting rows without a deadline are not automatically expired by the sweeper.
- A `STARTING_PIPELINE` row may have been created before deployment, including after an ambiguous start response. Changing the payload or bucket configuration across a retry can break the stable-input assumption. Drain pending starts with the old contract before switching; prevent new old-contract starts during cutover and verify the drain. Do not assume `ExecutionAlreadyExists` proves that an existing execution used the new payload.
- The repository's merge Lambda expects `input-s3-uri` and `output-s3-uri`, extracts a numeric ticket from the first input-key segment, and reads CSVs, not PDFs. It cannot consume the proposed `uploads/<ticket-number>/` PDF prefix directly. Verify the deployed state machine's parameter mappings and intermediate PDF-to-CSV paths, as well as classifier and report destinations, rather than treating the five-field start input as the individual Lambda contract.
- Infrastructure is managed in the [separate infrastructure repository](https://github.com/HAWS-Product-Team/pii-infrastructure/tree/main/Infrastructure/modules/datapipeline); the pipeline definition is in its `step_functions.tf`. Check the actual deployed definitions and artifact versions as well as repository source. Coordinate deployment so incompatible watcher and state-machine versions are not active together, and retain the notification precondition until the end-to-end check succeeds.
- Update `upload_watcher_deployment.md` with the new environment variable, input contract, rollout and recovery instructions. Cover both handlers, unexpected event buckets, complete and incomplete deadline cases, and starts retried across deployment in addition to the tests above.

### Verification and rollout decision

- Drain in-flight `STARTING_PIPELINE` tickets under the old contract before the switch.
- The owner will deploy to a dev environment and manually verify the end-to-end flow. Record the deployed artifact versions, execution input, intermediate outputs, and final report location as evidence; this verification remains pending until deployment.
