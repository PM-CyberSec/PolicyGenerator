"""Application entry point.

Usage:
    python run.py              # start the server (seeds demo data on first run)
    python run.py --reseed     # wipe and rebuild the demo dataset
    python run.py --port 8080  # custom port

Opens on the dashboard at http://127.0.0.1:8000. No login required.
"""
import argparse
import sys
from pathlib import Path

# Ensure the project root is on the path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="AI GRC & Compliance Platform")
    parser.add_argument("--reseed", action="store_true", help="Wipe and rebuild demo data")
    parser.add_argument("--port", type=int, default=8000, help="Port (default 8000)")
    parser.add_argument("--reload", action="store_true", help="Auto-reload for development")
    args = parser.parse_args()

    if args.reseed:
        from backend import seed
        seed.reset_and_seed()
        print("Database reseeded with demonstration data.")

    print(f"Starting AI GRC & Compliance Platform on http://127.0.0.1:{args.port}")
    print("Open the dashboard in your browser. No login required.")
    uvicorn.run("backend.main:app", host="127.0.0.1", port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()