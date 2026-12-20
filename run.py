"""Application entry point.

Usage:
    python run.py              # start the server
    python run.py --reseed     # wipe and rebuild a complete demo pipeline
    python run.py --sample nilecare_clinics.csv --reseed
    python run.py --port 8080  # custom port

Opens the dashboard at http://127.0.0.1:8000. No login required.
"""
import argparse
import sys
from pathlib import Path

# Ensure the project root is on the path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn


def main():
    parser = argparse.ArgumentParser(
        description="AI Security Policy Generator & Risk Pipeline"
    )
    parser.add_argument("--reseed", action="store_true",
                        help="Wipe and rebuild a complete demo pipeline from a sample")
    parser.add_argument("--sample", default="nilecart_ecommerce.json",
                        help="Sample file to seed with --reseed (default: nilecart_ecommerce.json)")
    parser.add_argument("--port", type=int, default=8000, help="Port (default 8000)")
    parser.add_argument("--host", default="127.0.0.1", help="Host (default 127.0.0.1)")
    parser.add_argument("--reload", action="store_true", help="Auto-reload for development")
    args = parser.parse_args()

    if args.reseed:
        from backend import seed

        seed.reset_and_seed(args.sample)
        print(f"Database reseeded from {args.sample}.")

    print(f"Starting AI Security Policy Generator & Risk Pipeline on "
          f"http://{args.host}:{args.port}")
    print("Open the dashboard in your browser. No login required.")
    uvicorn.run("backend.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
