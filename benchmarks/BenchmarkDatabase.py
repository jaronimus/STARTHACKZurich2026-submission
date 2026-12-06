"""Measure how fast Core/QueryDatabase.py and Core/VaccineTree.py answer.

Usage: python benchmarks/BenchmarkDatabase.py [--repeats N]

Every timing includes opening and closing the connection, as in real use.
The database is only read, never changed.
"""
import argparse
import statistics
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Core"))
sys.dont_write_bytecode = True  # no __pycache__ in Core

from QueryDatabase import (  # noqa: E402
    DB_PATH,
    conditions_for_canton,
    query,
    rules_for_canton,
    rules_for_vaccine,
    vaccine_in_canton,
)
from VaccineTree import check_coverage  # noqa: E402


def measure(function, inputs, repeats):
    """Call function once per input, repeats times. Return all times in ms."""
    # An empty answer would look very fast, so check every input first
    for args in inputs:
        if not function(*args):
            raise ValueError(f"{function.__name__}{args} returned nothing")

    times = []
    for _ in range(repeats):
        for args in inputs:
            start = perf_counter()
            function(*args)
            times.append((perf_counter() - start) * 1000)
    return times


def positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def main():
    parser = argparse.ArgumentParser(description="Benchmark the vaccine database.")
    parser.add_argument("--repeats", type=positive_int, default=20,
                        help="runs per input (default: 20)")
    repeats = parser.parse_args().repeats

    cantons = [(row["code"],) for row in query("SELECT code FROM cantons ORDER BY code")]
    vaccines = [(row["name"],) for row in query("SELECT name FROM vaccines ORDER BY name")]
    # Only pairs that have a rule
    pairs = [tuple(row) for row in query(
        """SELECT c.code, v.name
           FROM cantonal_permissions r
           JOIN cantons  c ON c.id = r.canton_id
           JOIN vaccines v ON v.id = r.vaccine_id
           ORDER BY c.code, v.name"""
    )]
    if not (cantons and vaccines and pairs):
        sys.exit("The database is empty. Run Core/FillDatabase.py first.")

    print(f"Database: {DB_PATH} ({DB_PATH.stat().st_size / 1024:.0f} KiB)")
    print(f"{len(cantons)} cantons, {len(vaccines)} vaccines, "
          f"{len(pairs)} rules, {repeats} repeats\n")

    # Same pairs as vaccine_in_canton, so the difference is the cost of the tree
    people = [(code, vaccine, 30) for code, vaccine in pairs]

    print(f"{'function':<24}{'calls':>8}{'median':>10}{'p95':>10}{'max':>10}   (ms)")
    for function, inputs in (
        (rules_for_canton, cantons),
        (rules_for_vaccine, vaccines),
        (conditions_for_canton, cantons),
        (vaccine_in_canton, pairs),
        (check_coverage, people),
    ):
        times = measure(function, inputs, repeats)
        p95 = statistics.quantiles(times, n=20, method="inclusive")[-1] \
            if len(times) > 1 else times[0]
        print(f"{function.__name__:<24}{len(times):>8}"
              f"{statistics.median(times):>10.3f}{p95:>10.3f}{max(times):>10.3f}")


if __name__ == "__main__":
    main()
