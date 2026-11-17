"""python -m eval <subcommand>"""
import argparse
import sys


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m eval",
        description="Mithril evaluation harness CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- schema ---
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

    # --- translate ---
    translate_p = subparsers.add_parser(
        "translate",
        help="Translate source_text_ko to source_text_en for all episodes (Gate 0 precondition)",
    )
    translate_p.add_argument(
        "--dataset-dir",
        default="data/episodes",
        help="Path to directory of episode JSON files (default: data/episodes)",
    )
    translate_p.add_argument(
        "--api-key",
        default=None,
        help="Gemini API key (default: $GEMINI_API_KEY env var)",
    )
    translate_p.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-translate scenes that already have source_text_en",
    )
    translate_p.add_argument(
        "--sleep",
        type=float,
        default=0.3,
        metavar="SECONDS",
        help="Seconds to sleep between API calls to avoid rate limits (default: 0.3)",
    )

    # --- spotcheck ---
    spotcheck_p = subparsers.add_parser(
        "spotcheck",
        help="Generate a bilingual KO/EN spot-check report for human review (Gate 0)",
    )
    spotcheck_p.add_argument(
        "--dataset-dir",
        default="data/episodes",
        help="Path to directory of episode JSON files (default: data/episodes)",
    )
    spotcheck_p.add_argument(
        "--results-dir",
        default="results",
        help="Path to write spot-check report (default: results)",
    )
    spotcheck_p.add_argument(
        "--n",
        type=int,
        default=20,
        help="Number of KO/EN pairs to sample (default: 20)",
    )
    spotcheck_p.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducible sampling (default: 42)",
    )

    # --- faithfulness ---
    faith_p = subparsers.add_parser(
        "faithfulness",
        help="Run AlignScore + SummaC faithfulness metrics on EN pairs (Gate 0)",
    )
    faith_p.add_argument(
        "--dataset-dir",
        default="data/episodes",
        help="Path to directory of episode JSON files (default: data/episodes)",
    )
    faith_p.add_argument(
        "--results-dir",
        default="results",
        help="Path to write faithfulness report (default: results)",
    )
    faith_p.add_argument(
        "--alignscore-ckpt",
        default=None,
        metavar="PATH",
        help="Path to AlignScore checkpoint file (.ckpt). Skipped if not provided.",
    )
    faith_p.add_argument(
        "--device",
        default="cpu",
        choices=["cpu", "cuda", "mps"],
        help="Inference device (default: cpu)",
    )
    faith_p.add_argument(
        "--align-threshold",
        type=float,
        default=0.80,
        metavar="FLOAT",
        help="AlignScore below this -> flagged (default: 0.80, provisional)",
    )
    faith_p.add_argument(
        "--summac-threshold",
        type=float,
        default=0.50,
        metavar="FLOAT",
        help="SummaC below this -> flagged (default: 0.50, provisional)",
    )
    faith_p.add_argument(
        "--batch-size",
        type=int,
        default=8,
        help="Batch size for AlignScore inference (default: 8)",
    )

    # --- coverage ---
    cov_p = subparsers.add_parser(
        "coverage",
        help="Run sentence-level NLI recall (omission check) on EN pairs (Gate 0)",
    )
    cov_p.add_argument(
        "--dataset-dir",
        default="data/episodes",
        help="Path to directory of episode JSON files (default: data/episodes)",
    )
    cov_p.add_argument(
        "--results-dir",
        default="results",
        help="Path to write coverage report (default: results)",
    )
    cov_p.add_argument(
        "--device",
        default="cpu",
        choices=["cpu", "cuda", "mps"],
        help="Inference device (default: cpu)",
    )
    cov_p.add_argument(
        "--threshold",
        type=float,
        default=0.50,
        metavar="FLOAT",
        help="NLI score below this -> beat flagged as likely omitted (default: 0.50, provisional)",
    )

    # --- review-queue ---
    rq_p = subparsers.add_parser(
        "review-queue",
        help=(
            "Combine faithfulness + coverage flags into a prioritised human-review "
            "queue (Gate 0, issue #311)"
        ),
    )
    rq_p.add_argument(
        "--results-dir",
        default="results",
        help=(
            "Directory that contains faithfulness-*.json and coverage-*.json reports. "
            "The most recent of each is auto-discovered. (default: results)"
        ),
    )
    rq_p.add_argument(
        "--faithfulness-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a faithfulness report JSON (overrides auto-discovery).",
    )
    rq_p.add_argument(
        "--coverage-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a coverage report JSON (overrides auto-discovery).",
    )
    rq_p.add_argument(
        "--no-csv",
        action="store_true",
        help="Skip writing the CSV output (JSON only).",
    )

    # --- dashboard ---
    dash_p = subparsers.add_parser(
        "dashboard",
        help=(
            "Aggregate all Gate 0 metric outputs into a per-episode dashboard "
            "(JSON + CSV + HTML static page). Issue #315."
        ),
    )
    dash_p.add_argument(
        "--dataset-dir",
        default="data/episodes",
        help="Path to directory of episode JSON files (default: data/episodes)",
    )
    dash_p.add_argument(
        "--results-dir",
        default="results",
        help=(
            "Directory containing metric reports and where dashboard files are written. "
            "Latest schema-*, faithfulness-*, coverage-*, review-queue-* are auto-discovered. "
            "(default: results)"
        ),
    )
    dash_p.add_argument(
        "--schema-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a schema report JSON (overrides auto-discovery).",
    )
    dash_p.add_argument(
        "--faithfulness-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a faithfulness report JSON (overrides auto-discovery).",
    )
    dash_p.add_argument(
        "--coverage-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a coverage report JSON (overrides auto-discovery).",
    )
    dash_p.add_argument(
        "--review-queue-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a review-queue report JSON (overrides auto-discovery).",
    )
    dash_p.add_argument(
        "--no-csv",
        action="store_true",
        help="Skip writing CSV output.",
    )
    dash_p.add_argument(
        "--no-html",
        action="store_true",
        help="Skip writing HTML output.",
    )

    # --- gate1-generate ---
    g1_p = subparsers.add_parser(
        "gate1-generate",
        help="Run Gate 1 generation harness (StoryAdaptation A/B)",
    )
    g1_p.add_argument(
        "--config",
        required=True,
        choices=["rag_on", "control"],
        help="A/B config: rag_on (RAG enabled) or control (RAG disabled)",
    )
    g1_p.add_argument(
        "--backend-url",
        default=None,
        help="Backend URL (default: $MITHRIL_BACKEND_URL or http://localhost:8000)",
    )
    g1_p.add_argument(
        "--secret",
        default=None,
        help="Internal service secret (default: $INTERNAL_SERVICE_SECRET)",
    )
    g1_p.add_argument(
        "--model",
        default="gemini-3.8-flash",
        help="Model label string (default: gemini-3.8-flash)",
    )
    g1_p.add_argument(
        "--git-sha",
        default=None,
        help="Git SHA for provenance (default: auto from git rev-parse HEAD)",
    )
    g1_p.add_argument(
        "--runs-dir",
        default="data/runs",
        help="Output directory (default: data/runs)",
    )
    g1_p.add_argument(
        "--episodes-dir",
        default="data/episodes",
        help="Episodes directory (default: data/episodes)",
    )
    g1_p.add_argument(
        "--poll-interval",
        type=float,
        default=2.0,
        metavar="SECONDS",
        help="Seconds between status polls (default: 2.0)",
    )
    g1_p.add_argument(
        "--timeout",
        type=float,
        default=300.0,
        metavar="SECONDS",
        help="Seconds before a job is declared timed-out (default: 300.0)",
    )

    # --- gate1-faithfulness ---
    g1f_p = subparsers.add_parser(
        "gate1-faithfulness",
        help="Run AlignScore + SummaC on Gate 1 model output",
    )
    g1f_p.add_argument(
        "--runs-dir",
        default="data/runs",
        help="Path to data/runs/ (default: data/runs)",
    )
    g1f_p.add_argument(
        "--episodes-dir",
        default="data/episodes",
        help="Path to data/episodes/ (default: data/episodes)",
    )
    g1f_p.add_argument(
        "--results-dir",
        default="results",
        help="Path to write report (default: results)",
    )
    g1f_p.add_argument(
        "--run-id",
        default=None,
        metavar="RUN_ID",
        help="Only process this run_id (optional)",
    )
    g1f_p.add_argument(
        "--alignscore-ckpt",
        default=None,
        metavar="PATH",
        help="Path to AlignScore checkpoint file (.ckpt). Skipped if not provided.",
    )
    g1f_p.add_argument(
        "--device",
        default="cpu",
        choices=["cpu", "cuda", "mps"],
        help="Inference device (default: cpu)",
    )
    g1f_p.add_argument(
        "--align-threshold",
        type=float,
        default=0.80,
        metavar="FLOAT",
        help="AlignScore below this -> flagged (default: 0.80, provisional)",
    )
    g1f_p.add_argument(
        "--summac-threshold",
        type=float,
        default=0.50,
        metavar="FLOAT",
        help="SummaC below this -> flagged (default: 0.50, provisional)",
    )
    g1f_p.add_argument(
        "--batch-size",
        type=int,
        default=8,
        help="Batch size for AlignScore inference (default: 8)",
    )

    # --- gate1-coverage ---
    g1c_p = subparsers.add_parser(
        "gate1-coverage",
        help="Run coverage / omission check on Gate 1 model output (primary metric)",
    )
    g1c_p.add_argument(
        "--runs-dir",
        default="data/runs",
        help="Path to data/runs/ (default: data/runs)",
    )
    g1c_p.add_argument(
        "--episodes-dir",
        default="data/episodes",
        help="Path to data/episodes/ (default: data/episodes)",
    )
    g1c_p.add_argument(
        "--results-dir",
        default="results",
        help="Path to write report (default: results)",
    )
    g1c_p.add_argument(
        "--run-id",
        default=None,
        metavar="RUN_ID",
        help="Only process this run_id (optional)",
    )
    g1c_p.add_argument(
        "--device",
        default="cpu",
        choices=["cpu", "cuda", "mps"],
        help="Inference device (default: cpu)",
    )
    g1c_p.add_argument(
        "--threshold",
        type=float,
        default=0.50,
        metavar="FLOAT",
        help="NLI score below this -> beat flagged as likely omitted (default: 0.50, provisional)",
    )

    # --- gate1-bertscore ---
    g1b_p = subparsers.add_parser(
        "gate1-bertscore",
        help="Run BERTScore (P/R/F1) on Gate 1 model output vs gold adapted text (directional only, no threshold)",
    )
    g1b_p.add_argument("--runs-dir", default="data/runs", help="Path to data/runs/ (default: data/runs)")
    g1b_p.add_argument("--episodes-dir", default="data/episodes", help="Path to data/episodes/ (default: data/episodes)")
    g1b_p.add_argument("--results-dir", default="results", help="Path to write report (default: results)")
    g1b_p.add_argument("--run-id", default=None, metavar="RUN_ID", help="Only process this run_id (optional)")
    g1b_p.add_argument("--bertscore-model", default="roberta-large", help="HuggingFace model for BERTScore (default: roberta-large)")
    g1b_p.add_argument("--device", default="cpu", choices=["cpu", "cuda", "mps"], help="Inference device (default: cpu)")

    # --- gate1-schema ---
    g1s_p = subparsers.add_parser(
        "gate1-schema",
        help="Validate captured Gate 1 model runs against the ModelRun schema (percent parsing cleanly)",
    )
    g1s_p.add_argument(
        "--runs-dir",
        default="data/runs",
        help="Path to data/runs/ (default: data/runs)",
    )
    g1s_p.add_argument(
        "--results-dir",
        default="results",
        help="Path to write report (default: results)",
    )
    g1s_p.add_argument(
        "--run-id",
        default=None,
        metavar="RUN_ID",
        help="Only process this run_id (optional)",
    )

    # --- gate1-label-agreement ---
    g1la_p = subparsers.add_parser(
        "gate1-label-agreement",
        help="Score categorical label agreement (hook_type / adaptation_action / scene_purpose) on aligned Gate 1 scenes (directional only, no threshold)",
    )
    g1la_p.add_argument("--runs-dir", default="data/runs", help="Path to data/runs/ (default: data/runs)")
    g1la_p.add_argument("--episodes-dir", default="data/episodes", help="Path to data/episodes/ (default: data/episodes)")
    g1la_p.add_argument("--results-dir", default="results", help="Path to write report (default: results)")
    g1la_p.add_argument("--run-id", default=None, metavar="RUN_ID", help="Only process this run_id (optional)")

    # --- gate1-judge ---
    g1j_p = subparsers.add_parser(
        "gate1-judge",
        help="Run LLM-as-judge A/B screening of rag_on vs control (win-rate, 5 bias controls; screening-only until #312 calibration)",
    )
    g1j_p.add_argument("--runs-dir", default="data/runs", help="Path to data/runs/ (default: data/runs)")
    g1j_p.add_argument("--episodes-dir", default="data/episodes", help="Path to data/episodes/ (default: data/episodes)")
    g1j_p.add_argument("--results-dir", default="results", help="Path to write report (default: results)")
    g1j_p.add_argument(
        "--model",
        default="gpt-4o",
        help="OpenAI judge model (default: gpt-4o; must NOT be a Gemini model)",
    )
    g1j_p.add_argument(
        "--tolerance",
        type=float,
        default=0.15,
        metavar="FLOAT",
        help="Verbosity length-match tolerance (default: 0.15)",
    )
    g1j_p.add_argument(
        "--run-id",
        default=None,
        metavar="RUN_ID",
        help="Restrict run-dir discovery to this run_id directory name (optional)",
    )

    # --- gate1-dashboard ---
    g1d_p = subparsers.add_parser(
        "gate1-dashboard",
        help=(
            "Aggregate all Gate 1 metric outputs into a per-title rag_on-vs-control "
            "delta dashboard (JSON + CSV + HTML). Issue #339."
        ),
    )
    g1d_p.add_argument(
        "--results-dir",
        default="results",
        help=(
            "Directory containing gate1-* metric reports and where dashboard files "
            "are written. Latest of each metric is auto-discovered. (default: results)"
        ),
    )
    g1d_p.add_argument(
        "--runs-dir",
        default="data/runs",
        help="Path to data/runs/ (for run_id-to-config mapping). (default: data/runs)",
    )
    g1d_p.add_argument(
        "--episodes-dir",
        default="data/episodes",
        help="Path to data/episodes/ (for human titles). (default: data/episodes)",
    )
    g1d_p.add_argument(
        "--faithfulness-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a gate1-faithfulness report JSON (overrides auto-discovery).",
    )
    g1d_p.add_argument(
        "--coverage-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a gate1-coverage report JSON (overrides auto-discovery).",
    )
    g1d_p.add_argument(
        "--bertscore-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a gate1-bertscore report JSON (overrides auto-discovery).",
    )
    g1d_p.add_argument(
        "--label-agreement-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a gate1-label-agreement report JSON (overrides auto-discovery).",
    )
    g1d_p.add_argument(
        "--schema-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a gate1-schema report JSON (overrides auto-discovery).",
    )
    g1d_p.add_argument(
        "--judge-report",
        default=None,
        metavar="PATH",
        help="Explicit path to a gate1-judge report JSON (overrides auto-discovery).",
    )
    g1d_p.add_argument(
        "--no-csv",
        action="store_true",
        help="Skip writing CSV output.",
    )
    g1d_p.add_argument(
        "--no-html",
        action="store_true",
        help="Skip writing HTML output.",
    )

    args = parser.parse_args()

    if args.command == "schema":
        from eval.gates.gate0.schema_validator import run_schema_validation

        run_schema_validation(
            dataset_dir=args.dataset_dir,
            results_dir=args.results_dir,
        )

    elif args.command == "translate":
        import json
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.translation import resolve_api_key, translate_dataset

        api_key = resolve_api_key(args.api_key)
        summary = translate_dataset(
            dataset_dir=args.dataset_dir,
            api_key=api_key,
            overwrite=args.overwrite,
        )
        print(json.dumps(summary, indent=2))
        if summary["errors"]:
            sys.exit(1)

    elif args.command == "spotcheck":
        from eval.gates.gate0.spot_check import run_spot_check

        out_path = run_spot_check(
            dataset_dir=args.dataset_dir,
            results_dir=args.results_dir,
            n=args.n,
            seed=args.seed,
        )
        if out_path.stat().st_size > 0:
            import json

            data = json.loads(out_path.read_text(encoding="utf-8"))
            n_sampled = data["n_sampled"]
            print(f"Spot-check report written: {out_path}")
            print(f"Sampled {n_sampled} KO/EN pair(s).")
            if n_sampled == 0:
                print(
                    "WARNING: No translated pairs found. "
                    "Run 'python -m eval translate' first."
                )
        else:
            print(f"Report written: {out_path}")

    elif args.command == "faithfulness":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate0.faithfulness import run_faithfulness

        run_faithfulness(
            dataset_dir=args.dataset_dir,
            results_dir=args.results_dir,
            alignscore_ckpt=args.alignscore_ckpt,
            device=args.device,
            align_threshold=args.align_threshold,
            summac_threshold=args.summac_threshold,
            batch_size=args.batch_size,
        )

    elif args.command == "coverage":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate0.coverage import run_coverage

        run_coverage(
            dataset_dir=args.dataset_dir,
            results_dir=args.results_dir,
            device=args.device,
            threshold=args.threshold,
        )

    elif args.command == "review-queue":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate0.review_queue import run_review_queue

        run_review_queue(
            results_dir=args.results_dir,
            faithfulness_report=args.faithfulness_report,
            coverage_report=args.coverage_report,
            output_csv=not args.no_csv,
        )

    elif args.command == "dashboard":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate0.dashboard import run_dashboard

        run_dashboard(
            dataset_dir=args.dataset_dir,
            results_dir=args.results_dir,
            schema_report=args.schema_report,
            faithfulness_report=args.faithfulness_report,
            coverage_report=args.coverage_report,
            review_queue_report=args.review_queue_report,
            output_csv=not args.no_csv,
            output_html=not args.no_html,
        )

    elif args.command == "gate1-generate":
        import logging
        import os
        import subprocess as _sp

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.generate import run_generation

        backend_url: str = (
            args.backend_url
            or os.environ.get("MITHRIL_BACKEND_URL", "http://localhost:8000")
        )
        secret: str = args.secret or os.environ.get("INTERNAL_SERVICE_SECRET", "")
        if not secret:
            print("ERROR: --secret or $INTERNAL_SERVICE_SECRET is required.")
            sys.exit(1)

        git_sha: str = args.git_sha or ""
        if not git_sha:
            try:
                git_sha = _sp.check_output(
                    ["git", "rev-parse", "HEAD"], text=True
                ).strip()
            except Exception:
                git_sha = "unknown"

        manifest = run_generation(
            config=args.config,
            backend_url=backend_url,
            internal_secret=secret,
            model=args.model,
            git_sha=git_sha,
            runs_dir=args.runs_dir,
            episodes_dir=args.episodes_dir,
            poll_interval=args.poll_interval,
            timeout_seconds=args.timeout,
        )
        import json as _json

        print(_json.dumps(manifest, indent=2))
        if manifest.get("fail_count", 0) > 0:
            sys.exit(1)

    elif args.command == "gate1-faithfulness":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.faithfulness import run_faithfulness_gate1

        run_faithfulness_gate1(
            runs_dir=args.runs_dir,
            episodes_dir=args.episodes_dir,
            results_dir=args.results_dir,
            alignscore_ckpt=args.alignscore_ckpt,
            device=args.device,
            align_threshold=args.align_threshold,
            summac_threshold=args.summac_threshold,
            batch_size=args.batch_size,
            run_id_filter=args.run_id,
        )

    elif args.command == "gate1-coverage":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.coverage import run_coverage_gate1

        run_coverage_gate1(
            runs_dir=args.runs_dir,
            episodes_dir=args.episodes_dir,
            results_dir=args.results_dir,
            device=args.device,
            threshold=args.threshold,
            run_id_filter=args.run_id,
        )

    elif args.command == "gate1-bertscore":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.bertscore import run_bertscore_gate1

        run_bertscore_gate1(
            runs_dir=args.runs_dir,
            episodes_dir=args.episodes_dir,
            results_dir=args.results_dir,
            bertscore_model=args.bertscore_model,
            device=args.device,
            run_id_filter=args.run_id,
        )

    elif args.command == "gate1-schema":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.schema_validator import run_schema_validation_gate1

        run_schema_validation_gate1(
            runs_dir=args.runs_dir,
            results_dir=args.results_dir,
            run_id_filter=args.run_id,
        )

    elif args.command == "gate1-label-agreement":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.label_agreement import run_label_agreement_gate1

        run_label_agreement_gate1(
            runs_dir=args.runs_dir,
            episodes_dir=args.episodes_dir,
            results_dir=args.results_dir,
            run_id_filter=args.run_id,
        )

    elif args.command == "gate1-judge":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.judge import run_judge_gate1

        run_judge_gate1(
            runs_dir=args.runs_dir,
            episodes_dir=args.episodes_dir,
            results_dir=args.results_dir,
            model=args.model,
            tolerance=args.tolerance,
            run_id_filter=args.run_id,
        )

    elif args.command == "gate1-dashboard":
        import logging

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

        from eval.gates.gate1.dashboard import run_gate1_dashboard

        run_gate1_dashboard(
            results_dir=args.results_dir,
            runs_dir=args.runs_dir,
            episodes_dir=args.episodes_dir,
            faithfulness_report=args.faithfulness_report,
            coverage_report=args.coverage_report,
            bertscore_report=args.bertscore_report,
            label_agreement_report=args.label_agreement_report,
            schema_report=args.schema_report,
            judge_report=args.judge_report,
            output_csv=not args.no_csv,
            output_html=not args.no_html,
        )


if __name__ == "__main__":
    main()
