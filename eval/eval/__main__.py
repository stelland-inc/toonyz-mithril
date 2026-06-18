"""python -m eval <subcommand>"""
import argparse
import sys


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m eval",
        description="Mithril evaluation harness CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    schema_p = subparsers.add_parser("schema", help="Validate episode label schema (Gate 0)")
    schema_p.add_argument(
        "--dataset-dir",
        default="data/episodes",
        help="Path to directory of episode JSON files (default: data/episodes)",
    )
    schema_p.add_argument(
        "--results-dir",
        default="results",
        help="Path to write per-run result files (default: results)",
    )

    args = parser.parse_args()

    if args.command == "schema":
        from eval.gates.gate0.schema_validator import run_schema_validation

        run_schema_validation(
            dataset_dir=args.dataset_dir,
            results_dir=args.results_dir,
        )


if __name__ == "__main__":
    main()
