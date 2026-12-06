"""python -m bag_prices run [--if-due] [--force] [--accept-price-changes] [--file F --release D]
python -m bag_prices due

Exit codes: 0 published / already up to date / not a run day, 1 download or source failed,
2 safety check failed, 3 price changes need human review. Not 0 = the old file stays.
"""

import argparse
import sys

from .job import is_due, load_config, run, _now, working_day


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bag_prices", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", help="other config file (default: bag_prices/config.json)")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="fetch, check and publish the current release (\"run now\")")
    r.add_argument("--if-due", action="store_true", help="only on the scheduled run days (for the scheduler)")
    r.add_argument("--force", action="store_true", help="also when this release is already published")
    r.add_argument("--accept-price-changes", action="store_true",
                   help="publish although prices changed by more than the limit (after you checked them)")
    r.add_argument("--file", help="use a downloaded SL FHIR file (.ndjson) instead of downloading")
    r.add_argument("--release", help="release date YYYY-MM-DD for --file, if its name has none")
    sub.add_parser("due", help="is today a run day?")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    if args.command == "due":
        today = _now(cfg).date()
        first = working_day(today.year, today.month, cfg["schedule"]["workingDayOfMonth"])
        print(f"Run day this month: {first:%d.%m.%Y} (retries until day {cfg['schedule']['retryUntilDay']}). "
              f"Today {'is' if is_due(today, cfg) else 'is not'} a run day.")
        return 0
    if args.release and not args.file:
        parser.error("--release only goes with --file")
    return run(cfg, file=args.file, release=args.release, force=args.force,
               accept_price_changes=args.accept_price_changes, if_due=args.if_due).code


if __name__ == "__main__":
    sys.exit(main())
