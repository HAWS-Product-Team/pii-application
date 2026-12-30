"""Invoke the status handler with a JSON API Gateway event."""

import argparse
import json
import sys

from status_handler.lambda_handler import handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True, help="JSON API Gateway event")
    args = parser.parse_args(argv)
    try:
        event = json.loads(args.event)
        if not isinstance(event, dict):
            raise ValueError("Event must be a JSON object")
        result = handler(event)
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())