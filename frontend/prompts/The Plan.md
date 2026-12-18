**User Stories**

**Current state**

The three existing files in `frontend/prompts/` are empty. The stories below are the missing agent-ready deliverables; status and report integration must not invent unverified contracts.

**Story 1 — Discover the welcome actions**

**As a visitor**, I want to see the service welcome and available actions so I can start a submission.

**Acceptance criteria**
- Fetch the configured stage root; render every server message as text and retain the prototype’s appearance.
- Offer upload only when a valid `upload` link is discovered. Handle loading, missing links and network errors with accessible feedback and retry.
- Explain that an existing ticket cannot be recovered after reload or departure. Do not promise a status action absent from the root.
- Resolve API links within the trusted origin and stage; reject unsafe destinations and redirects on credential-bearing requests.

**Story 2 — Submit and upload PDFs**

**As a visitor**, I want to review PDFs and upload them as a batch so I can submit spending history.

**Acceptance criteria**
- Select, review and remove files; enforce confirmed limits and provide accessible validation.
- POST the verified manifest to the discovered upload action. The local handler expects `files` entries containing `filename` and `fileSizeBytes`, and returns `ticketId`, `secret`, `uploads` and `expiresInSeconds`; confirm the deployed contract before integration.
- Match each returned upload to one selected file and PUT it directly with `Content-Type: application/pdf`; show per-file progress and errors. Do not proceed when any upload fails.
- Keep ticket and links in shared memory only. Never send ticket credentials to S3 or expose secrets or presigned URLs in browser URLs, logs or errors. Provide safe retry or fresh-submission recovery based on confirmed expiry semantics.

**Story 3 — Monitor submission status**

**As a visitor**, I want to see processing progress so I know when my submission is ready or needs recovery.

**Acceptance criteria**
- Follow a discovered, validated status action and send `Authorization: Ticket <ticket_id>:<secret>` only to a trusted API destination.
- Display verified statuses, poll according to the agreed policy, and stop on terminal state, navigation or teardown. Provide retry for transient errors and an understandable expiration/failure state.
- If the link or in-memory ticket is missing, explain the limitation and offer a new submission; never guess an endpoint or status.
- **Blocker:** authenticated status schema, status relation, terminal values, polling cadence and expiry behavior must be confirmed. The observed root advertised only `upload`.

**Story 4 — View and print the report**

**As a visitor**, I want to view and print the linked report so I can retain the result.

**Acceptance criteria**
- Follow the verified report relation returned by the API; validate the destination before any authenticated request.
- Render response content as text, provide print/save via the browser, and clearly label the configured example “Your personal inflation is 14.” as mock data, not a real calculation.
- Provide accessible loading, error, retry and missing-link states; never invent a report path.
- **Blocker:** confirm the deployed report relation, payload, authorization and transition from status. The checked-in report feature describes `{links, message}` but does not establish deployment.

**Implementation and Validation**

**Conventions and dependencies**

- Extend `frontend/src/api.ts`, `frontend/src/App.tsx`, `frontend/src/pages/HomePage.tsx`, `frontend/src/pages/UploadPage.tsx` and `frontend/src/components/UploadFile.tsx`; add focused shared-flow, status and report modules under `frontend/src/`.
- Preserve the existing React styling and use shared in-memory state, as agreed. No account system, credential persistence or recovery after reload.
- Confirm deployed contracts, privacy wording, limits and API Gateway/S3 CORS before dependent integration. The local submit handler’s limits and `expiresInSeconds` describe implementation, not proof of deployed settings or ticket lifetime.
- Use TDD: write a failing Vitest/Testing Library test before each change, implement the minimum and refactor. Cover errors and credential protection; aim for at least 80% frontend coverage, and run tests, build and lint. Existing homepage test failures need investigation rather than assuming regressions are unrelated.
- Mock network and upload transports for automated tests; live integration and CORS verification require an authorized environment and may create remote resources.

**Architecture**

```mermaid
graph LR
Root --> FlowState
FlowState --> Upload
Upload --> S3
FlowState --> Status
Status --> Report
```

**Delivery Steps**

**Step 1: Deliver welcome discovery story**

The welcome story is documented and implemented against discovered, trusted API actions.
- Populate `frontend/prompts/Story 1 Show Welcome.md` with Story 1 and its acceptance criteria.
- Add failing discovery and destination-security tests before updating `HomePage.tsx` and `api.ts`.
- Preserve existing security work and investigate the failing homepage expectations.

**Step 2: Deliver PDF submission story**

The submission story supports reviewing and uploading a complete batch with safe in-memory ticket handling.
- Populate `frontend/prompts/Story 2 Spending History.md` and `frontend/prompts/Story 3 Upload PDFs.md` with the manifest and upload portions of Story 2.
- Confirm the deployed submit contract, limits, CORS and expiry behavior before integration.
- Test first, then implement shared flow state, per-file progress, safe upload transport and partial-failure recovery.

**Step 3: Deliver status monitoring story**

The status story monitors a submission only when the required deployed contract is confirmed.
- Add a status story document under `frontend/prompts/` with Story 3 and its blockers.
- Confirm the status link, payload, terminal states and polling policy before implementing.
- Test first, then add authenticated status navigation, polling cleanup and recovery.

**Step 4: Deliver report story**

The report story displays and prints the discovered report without implying mock data is real.
- Add a report story document under `frontend/prompts/` with Story 4 and its blockers.
- Confirm report relation, payload and authorization before implementing the report page.
- Test first, then verify report rendering, print, missing-link recovery and secret protection; run frontend coverage, build and lint.