import argparse

import uvicorn

from .server import create_app
from .settings import ConfigurationError


def main():
    parser = argparse.ArgumentParser(description="Civilization private Graphiti service")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "0.0.0.0"))
    parser.add_argument("--port", default=8000, type=int)
    args = parser.parse_args()
    try:
        app = create_app()
    except ConfigurationError as exc:
        parser.exit(2, f"Graph configuration error: {exc}\n")
    uvicorn.run(
        app, host=args.host, port=args.port, workers=1, lifespan="on",
        access_log=False, timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
