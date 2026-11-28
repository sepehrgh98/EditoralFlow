"""Run EditoralFlow's offline evaluation tools."""

import argparse
from collections import Counter

from evals.datasets import DEV_PATH, load_scifact_dev, select_dev100


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("datasets", help="show SciFact dev and dev-100 label counts")
    parser.parse_args(argv)

    try:
        dev = load_scifact_dev()
        dev100 = select_dev100(dev)
    except FileNotFoundError as exc:
        hint = " Run `make data` to install SciFact." if exc.filename == str(DEV_PATH) else ""
        parser.error(f"{exc}.{hint}")
    except ValueError as exc:
        parser.error(str(exc))

    print(
        f"{'Dataset':<12} {'Total':>5} {'supported':>10} "
        f"{'contradicted':>13} {'not_enough_info':>16}"
    )
    for name, claims in (("dev", dev), ("dev-100", dev100)):
        counts = Counter(claim.label for claim in claims)
        print(
            f"{name:<12} {len(claims):>5} {counts['supported']:>10} "
            f"{counts['contradicted']:>13} {counts['not_enough_info']:>16}"
        )


if __name__ == "__main__":
    main()
