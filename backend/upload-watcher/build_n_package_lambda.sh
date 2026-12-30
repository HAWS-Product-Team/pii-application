#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

BUILD_DIR="$SCRIPT_DIR/build_lambda"
PACKAGE_NAME="upload-watcher.zip"
HANDLER="upload_watcher.lambda_handler.handler"
RUNTIME="python3.12"
TARGET_ARCH="arm64"

echo "=== Building UploadWatcher Lambda Package ==="
rm -rf "$BUILD_DIR" "$PACKAGE_NAME"
mkdir -p "$BUILD_DIR"

echo "Exporting locked production dependencies..."
uv export --locked --no-dev --no-emit-project --no-emit-package failure-catalog --format requirements-txt \
  --output-file "$BUILD_DIR/requirements.txt" >/dev/null

echo "Installing dependencies inside Docker (Python 3.12, Linux arm64)..."
cp -R "$SCRIPT_DIR/../failure-catalog/src/failure_catalog" "$BUILD_DIR/failure_catalog"
docker run --rm \
  -v "$SCRIPT_DIR":/var/task \
  --platform linux/arm64 \
  --entrypoint /bin/bash \
  -w /var/task \
  public.ecr.aws/lambda/python:3.12 \
  -c 'set -euo pipefail
    dnf install -y tar gzip
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
    uv pip install --system --target /var/task/build_lambda \
      -r /var/task/build_lambda/requirements.txt
    cp -R /var/task/src/upload_watcher /var/task/build_lambda/upload_watcher
    rm /var/task/build_lambda/requirements.txt'

echo "Cleaning build artifacts..."
rm -f "$BUILD_DIR/.lock"
find "$BUILD_DIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$BUILD_DIR" -type d -name "tests" -exec rm -rf {} + 2>/dev/null || true
find "$BUILD_DIR" -type f -name "*.pyc" -delete 2>/dev/null || true
find "$BUILD_DIR" -type f -name "*.pyo" -delete 2>/dev/null || true
find "$BUILD_DIR" -type d -name "*.dist-info" -exec rm -rf {} + 2>/dev/null || true

if command -v strip >/dev/null 2>&1; then
  find "$BUILD_DIR" -type f -name "*.so" -exec strip {} + 2>/dev/null || true
fi

echo "Creating deployment ZIP..."
(cd "$BUILD_DIR" && zip -q -r "$SCRIPT_DIR/$PACKAGE_NAME" .)

if command -v shasum >/dev/null 2>&1; then
  SHA256=$(shasum -a 256 "$PACKAGE_NAME" | awk '{print $1}')
elif command -v sha256sum >/dev/null 2>&1; then
  SHA256=$(sha256sum "$PACKAGE_NAME" | awk '{print $1}')
else
  SHA256="unknown"
fi

echo "=== Build Complete ==="
echo "Package:  $PACKAGE_NAME"
echo "SHA-256:  $SHA256"
echo "Handler:  $HANDLER"
echo "Runtime:  $RUNTIME"
echo "Target:   $TARGET_ARCH"