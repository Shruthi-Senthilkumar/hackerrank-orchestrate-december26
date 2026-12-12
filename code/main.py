"""CLI entry point: reads requests, runs the agent per case, writes output.csv."""
import argparse
import sys

from agent import config


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Campaign budget allocation agent")
    p.add_argument("--input", default=str(config.DEFAULT_INPUT), help="requests CSV")
    p.add_argument("--output", default=str(config.DEFAULT_OUTPUT), help="output CSV")
    p.add_argument("--cases", help="comma-separated case ids to run")
    p.add_argument("--limit", type=int, help="run only the first N cases")
    p.add_argument("--resume", action="store_true", help="skip cases already in the cache")
    p.add_argument("--dry-run", action="store_true", help="validate inputs, make no model calls")
    return p.parse_args(argv)


def main(argv=None):
    parse_args(argv)
    print("Phase 0 stub: pipeline not implemented yet.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
