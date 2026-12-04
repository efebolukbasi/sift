"""Run with the engine development environment in this directory."""

from pathlib import Path

import nbformat
from datetime import datetime, timezone
from ipykernel.inprocess.manager import InProcessKernelManager
from nbformat.v4 import output_from_msg
import os

ROOT = Path(__file__).resolve().parent
METHODS = [
    ("Moving average", "moving_average", "window=7"),
    ("Exponential smoothing", "exponential_smoothing", "alpha=0.32"),
    ("Rolling median", "rolling_median", "window=7"),
]

for title, method, argument in METHODS:
    cells = [
        nbformat.v4.new_markdown_cell(
            f"# {title}\n\nHow well does this filter recover a signal from noise?",
            id="question",
        ),
        nbformat.v4.new_code_cell(
            f"from signal_lab import make_signal, {method}, summary\n\nclean, observed = make_signal(seed=42)\nestimate = {method}(observed, {argument})",
            id="reconstruct",
        ),
        nbformat.v4.new_code_cell(
            'result = summary(clean, observed, estimate)\ndisplay({"application/json": result}, raw=True)',
            id="measure",
        ),
    ]
    book = nbformat.v4.new_notebook(
        cells=cells,
        metadata={
            "kernelspec": {
                "name": "python3",
                "display_name": "Python 3",
                "language": "python",
            }
        },
    )
    os.chdir(ROOT)
    manager = InProcessKernelManager()
    manager.start_kernel()
    client = manager.client()
    client.start_channels()
    try:
        for cell in cells[1:]:
            cell.metadata["execution"] = {
                "started": datetime.now(timezone.utc).isoformat()
            }
            request = client.execute(cell.source)
            while True:
                message = client.get_iopub_msg(timeout=10)
                if message["parent_header"].get("msg_id") != request:
                    continue
                kind, content = message["msg_type"], message["content"]
                if kind == "status" and content["execution_state"] == "idle":
                    break
                if kind == "execute_input":
                    cell.execution_count = content["execution_count"]
                if kind in {"display_data", "execute_result", "stream", "error"}:
                    cell.outputs.append(output_from_msg(message))
                if kind == "error":
                    raise RuntimeError(content["evalue"])
            cell.metadata.execution["finished"] = datetime.now(timezone.utc).isoformat()
    finally:
        client.stop_channels()
        manager.shutdown_kernel()
    nbformat.write(book, ROOT / f"{method}.ipynb")
