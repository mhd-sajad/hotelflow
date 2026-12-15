"""Run the review notebooks end to end with no real LLM and no model download (CI smoke test).

The LLM is :class:`tests.fakes.OfflineLLM` and the embedder is :class:`tests.fakes.HashEmbedder`,
patched in by a setup cell before the notebook's own cells. ``GROQ_API_KEY`` is set empty in the
kernel's environment (so the notebooks' ``.env`` loading can't refill it) and Hugging Face is set
offline, so a real call fails instead of running. Outputs are not saved. This only proves the
notebooks still run against the package code; their answers are meaningless. Quality is measured
by the real-LLM evals job (SPEC §9.4).

Notebook 01 re-ingests the Lakeview PDF with hash vectors, which would replace a developer's real
e5 embeddings, so it runs only in CI unless ``--force`` is given (then re-run
``python -m hotelflow.rag.ingest --demo``).

    uv run --group notebooks python notebooks/smoke.py [--force]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import nbformat
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS = [
    "01_rag.ipynb",
    "02_concierge.ipynb",
    "03_rag_upgrade.ipynb",
    "04_extras_contracts.ipynb",
    "05_reservation.ipynb",
    "06_api.ipynb",
    "07_manager_api.ipynb",
    "08_coordinator.ipynb",
    "09_summary_job.ipynb",
    "10_manager_agent.ipynb",
    "11_injection_guard.ipynb",
]

SETUP = """\
import hotelflow.llm.gateway as _gateway
import hotelflow.rag.embed as _embed
from tests.fakes import HashEmbedder, OfflineLLM


class _OfflineGateway(_gateway.LLMGateway):
    def __init__(self, **kwargs):
        kwargs.setdefault("client", OfflineLLM())
        super().__init__(**kwargs)


_gateway.LLMGateway = _OfflineGateway
_embed.default_embedder = HashEmbedder
print("smoke run: OfflineLLM + HashEmbedder (no real model calls)")
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="run outside CI (see docstring)")
    parser.add_argument("notebooks", nargs="*", help="only these (default: all)")
    args = parser.parse_args()
    if not os.environ.get("CI") and not args.force:
        print("Refusing outside CI: notebook 01 re-ingests Lakeview with hash vectors (--force).")
        return 2

    os.environ.update(
        # Empty, not removed: the notebooks' load_dotenv(override=False) must not refill them.
        GROQ_API_KEY="",
        AZURE_OPENAI_API_KEY="",
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
        LLM_PROVIDER="groq",
        LLM_MODEL="offline-mock",
        HF_HUB_OFFLINE="1",
        INJECTION_CLASSIFIER="off",
        LANGFUSE_TRACING_ENABLED="false",
        PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])),
    )
    for name in args.notebooks or NOTEBOOKS:
        nb = nbformat.read(ROOT / "notebooks" / name, as_version=4)
        nb.cells.insert(0, nbformat.v4.new_code_cell(SETUP))
        NotebookClient(
            nb, timeout=600, kernel_name="python3", resources={"metadata": {"path": str(ROOT)}}
        ).execute()
        print(f"{name}: ran {sum(c.cell_type == 'code' for c in nb.cells) - 1} code cells")
    return 0


if __name__ == "__main__":
    sys.exit(main())
