# UploadWatcher

The UploadWatcher processes S3 `ObjectCreated` events, starts the pipeline after
all expected PDFs are present, and retries incomplete pipeline starts from a
scheduled reconciliation. The `sweeper.handler` also expires batches that remain
in `AWAITING_UPLOAD` beyond their upload deadline.