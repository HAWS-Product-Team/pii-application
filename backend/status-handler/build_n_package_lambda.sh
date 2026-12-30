#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
BUILD_DIR="$SCRIPT_DIR/build_lambda"
PACKAGE_NAME="status-handler.zip"

rm -rf "$BUILD_DIR" "$PACKAGE_NAME"
mkdir -p "$BUILD_DIR"
uv export --locked --no-dev --no-emit-local --format requirements-txt \
  --output-file "$BUILD_DIR/requirements.txt" >/dev/null

docker run --rm \
  -v "$SCRIPT_DIR/..":/var/backend \
  --platform linux/arm64 \
  --entrypoint /bin/bash \
  -w /var/backend/status-handler \
  public.ecr.aws/lambda/python:3.12 \
  -c 'set -euo pipefail
    dnf install -y tar gzip
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
    uv pip install --system --target build_lambda -r build_lambda/requirements.txt
    cp -R src/status_handler build_lambda/status_handler
    cp -R ../failure-catalog/src/failure_catalog build_lambda/failure_catalog
    rm build_lambda/requirements.txt'

find "$BUILD_DIR" -type d -name "__pycache__" -exec rm -rf {} +
find "$BUILD_DIR" -type d -name "tests" -exec rm -rf {} +
find "$BUILD_DIR" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
(cd "$BUILD_DIR" && zip -q -r "$SCRIPT_DIR/$PACKAGE_NAME" .)

echo "Package:  $PACKAGE_NAME"
echo "Handler:  status_handler.lambda_handler.handler"
echo "Runtime:  python3.12"
echo "Target:   arm64"