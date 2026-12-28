"""CLI entrypoint to export the engine OpenAPI schema JSON without running a server."""

import argparse
import json
from pathlib import Path

from engine.config import Settings
from engine.main import create_app


def build_openapi_schema() -> dict:
    app = create_app(Settings(_env_file=None))
    return app.openapi()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Export the Mini Chef Ingestion Engine OpenAPI JSON schema."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional file path to write the OpenAPI JSON schema. Defaults to stdout.",
    )
    args = parser.parse_args(argv)

    payload = json.dumps(build_openapi_schema(), indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
