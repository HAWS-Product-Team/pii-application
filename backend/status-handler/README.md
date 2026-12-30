# Status handler

The status handler serves authenticated upload and processing status. Deploy
`status_handler.lambda_handler.handler` using `status-handler.zip`; it requires
`TICKETS_TABLE_NAME` and DynamoDB `GetItem` permission. See the
[deployment guide](../upload-watcher/upload_watcher_deployment.md) for API Gateway wiring.

Run `uv sync` and `uv run pytest --cov=status_handler --cov-report=term-missing`.
Build the Linux arm64 deployment archive with `./build_n_package_lambda.sh`
after locking dependencies with `uv lock`; Docker is required.

## Testing locally

From this directory, the CLI passes the JSON object in `--event` directly to
the Lambda handler and prints its response as JSON. It does not run API Gateway
or its authorizer. Inspect `statusCode` in the response: an HTTP error response
does not make the CLI exit with an error.

Test a CORS preflight request (no DynamoDB access):

```bash
uv run status-handler --event '{"httpMethod":"OPTIONS"}'
```

This returns `200` with CORS headers. A GET without authorizer context returns
`401`:

```bash
uv run status-handler --event '{"httpMethod":"GET"}'
```

A bearer header alone also returns `401` locally, because the handler does not
validate it; API Gateway normally supplies the trusted authorizer context:

```bash
uv run status-handler --event '{"httpMethod":"GET","headers":{"Authorization":"Bearer example-ticket.example-secret"}}'
```

To test a DynamoDB lookup, use a real test ticket ID in the simulated context.
Set the table name, AWS region, and AWS credentials with `GetItem` permission for
the test table:

```bash
TICKETS_TABLE_NAME=my-test-table uv run status-handler --event '{"httpMethod":"GET","requestContext":{"authorizer":{"ticketId":"test-ticket-id"}}}'
```

Replace `my-test-table` and `test-ticket-id` with your test values. The handler
also accepts the ID at `requestContext.authorizer.lambda.ticketId`. An existing
ticket returns `200`; an absent ticket returns `404`; a missing table name or
DynamoDB read error returns `500`. The optional `uploadDeadlineAt` response field
is a Unix timestamp in seconds. This test simulates authorization and does not
verify the ticket secret.

## Testing the deployed API

To test the authorizer as well as the status lookup, call the deployed
`GET /pii-report-status` endpoint with a real test ticket and its matching
secret in the `Authorization: Bearer <ticket>.<secret>` header. Replace the URL
below with the HTTPS URL for your deployed API. The secret is entered silently
and passed to curl through standard input rather than on the command line:

```bash
read -r -p 'Test ticket ID: ' ticket
read -r -s -p 'Test ticket secret: ' secret; printf '\n'
printf 'header = "Authorization: Bearer %s.%s"\n' "$ticket" "$secret" | \
  curl --config - --include 'https://example.com/pii-report-status'
unset ticket secret
```

Use test credentials, keep them out of shell history and logs, and avoid verbose
HTTP tracing. A valid credential for an existing ticket should return `200` and
the status; missing or invalid credentials should be rejected by the deployed
authorizer. The exact rejection response depends on the API Gateway setup.