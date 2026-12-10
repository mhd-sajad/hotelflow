"""`uv run python -m hotelflow.db.seed [--reset]` (CLAUDE.md §8)."""

import argparse

from hotelflow.db.seed import seed

parser = argparse.ArgumentParser(description="Seed the two demo hotels (SPEC §15).")
parser.add_argument("--reset", action="store_true", help="delete and recreate the demo hotels")
seed(reset=parser.parse_args().reset)
