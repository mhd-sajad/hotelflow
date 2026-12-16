"""Load the final eval runs into your MLflow (AC-09, Day 6 QA, owner 16 Dec).

The final regression run (16 Dec, NIM Nemotron 3.5 Super) was made in a cloud sandbox, so its
MLflow runs are not in the laptop's MLflow. They are kept in git as plain JSON
(``docs/mlflow/final-runs.json``: experiment, run name, status, times, params, tags and every
metric value with its step) and this script copies them into any MLflow server:

    docker compose up -d mlflow    # or scripts/demo.sh start
    uv run --group evals python scripts/mlflow_runs.py import        # runs tagged final=true
    uv run --group evals python scripts/mlflow_runs.py import --all  # + older runs the report cites

Target: ``--tracking-uri``, else ``MLFLOW_TRACKING_URI``, else http://localhost:5000. Each copied
run gets the tag ``imported_from_run_id`` (the original id); a second import skips runs that are
already there, so it is safe to run again. Artifact files are not copied (metrics, params and tags
are). ``export`` rebuilds the JSON from an MLflow store (how the file was made):

    uv run --group evals python scripts/mlflow_runs.py export /path/to/mlflow.db
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILE = ROOT / "docs" / "mlflow" / "final-runs.json"
SOURCE_TAG = "imported_from_run_id"


def export(store: str, out: Path) -> int:
    from mlflow.tracking import MlflowClient

    uri = store if "://" in store else f"sqlite:///{Path(store).resolve()}"
    client = MlflowClient(tracking_uri=uri)
    runs: list[dict[str, Any]] = []
    for exp in client.search_experiments():
        for run in client.search_runs([exp.experiment_id], max_results=10_000):
            metrics = {
                key: [
                    {"value": m.value, "step": m.step, "timestamp": m.timestamp}
                    for m in client.get_metric_history(run.info.run_id, key)
                ]
                for key in sorted(run.data.metrics)
            }
            runs.append(
                {
                    "experiment": exp.name,
                    "run_id": run.info.run_id,
                    "run_name": run.info.run_name,
                    "status": run.info.status,
                    "start_time": run.info.start_time,
                    "end_time": run.info.end_time,
                    "params": dict(sorted(run.data.params.items())),
                    "tags": {
                        k: v
                        for k, v in sorted(run.data.tags.items())
                        if k != "mlflow.user"  # sandbox user name, not useful
                    },
                    "metrics": metrics,
                }
            )
    runs.sort(key=lambda r: (r["experiment"], r["start_time"] or 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"runs": runs}, indent=1, ensure_ascii=False) + "\n")
    final = sum(r["tags"].get("final") == "true" for r in runs)
    print(f"wrote {len(runs)} runs ({final} tagged final=true) to {out}")
    return 0


def import_runs(path: Path, tracking_uri: str, *, include_all: bool) -> int:
    from mlflow.entities import Metric, Param, RunTag
    from mlflow.tracking import MlflowClient

    data = json.loads(path.read_text())
    client = MlflowClient(tracking_uri=tracking_uri)
    copied = skipped = 0
    for run in data["runs"]:
        if not include_all and run["tags"].get("final") != "true":
            continue
        exp = client.get_experiment_by_name(run["experiment"])
        exp_id = exp.experiment_id if exp else client.create_experiment(run["experiment"])
        already = client.search_runs(
            [exp_id], filter_string=f"tags.{SOURCE_TAG} = '{run['run_id']}'", max_results=1
        )
        if already:
            skipped += 1
            continue
        tags = {**run["tags"], SOURCE_TAG: run["run_id"]}
        new = client.create_run(
            exp_id, start_time=run["start_time"], tags=tags, run_name=run["run_name"]
        )
        rid = new.info.run_id
        metrics = [
            Metric(key, m["value"], m["timestamp"], m["step"])
            for key, history in run["metrics"].items()
            for m in history
        ]
        params = [Param(k, str(v)) for k, v in run["params"].items()]
        for i in range(0, len(params), 100):  # MLflow batch limits: 100 params, 1000 metrics
            client.log_batch(rid, params=params[i : i + 100])
        for i in range(0, len(metrics), 1000):
            client.log_batch(rid, metrics=metrics[i : i + 1000])
        client.log_batch(rid, tags=[RunTag(k, v) for k, v in tags.items()])
        client.set_terminated(rid, status=run["status"], end_time=run["end_time"])
        copied += 1
        print(f"{run['experiment']}: {run['run_name']} ({run['run_id'][:8]}) -> {rid[:8]}")
    print(f"copied {copied} runs, {skipped} already there, into {tracking_uri}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import", help="copy the runs from the JSON file into an MLflow server")
    imp.add_argument("--file", type=Path, default=DEFAULT_FILE)
    imp.add_argument("--tracking-uri", default=None)
    imp.add_argument("--all", action="store_true", help="also the runs tagged final=false")
    exp = sub.add_parser("export", help="write the JSON file from an MLflow store")
    exp.add_argument("store", help="mlflow.db path or tracking URI")
    exp.add_argument("--out", type=Path, default=DEFAULT_FILE)
    args = parser.parse_args(argv)
    if args.cmd == "export":
        return export(args.store, args.out)
    uri = args.tracking_uri or os.environ.get("MLFLOW_TRACKING_URI") or "http://localhost:5000"
    return import_runs(args.file, uri, include_all=args.all)


if __name__ == "__main__":
    sys.exit(main())
