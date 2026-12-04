"""Portable, offline study for the Prediction market strategies project."""

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .backtest import STRATEGIES

_PACKAGE = Path(__file__).resolve().parent
_PHASES = ("validation", "holdout")

DATA_NOTES = (
    "Public two-sided order-book observations are sampled at the first poll per half-hour. "
    "The universe includes five daily temperature locations and a pre-specified hash sample "
    "of full-game baseball spreads. Membership is independent of prices and outcomes. "
    "Validation entries run August 6–18 UTC with mark and settlement observations through "
    "August 22. Holdout entries run August 24–27, with authoritative settlement releases "
    "through September 13. No holdout contracts or observations enter validation. "
    "Pre-event orders require a later valid poll within one hour. Both legs of a basket must "
    "refresh together. The opposite quote is inferred by binary complement. Fees, adverse "
    "slippage and shallow depth are modeled; fills and leg atomicity cannot be verified. "
    "Cells hold to settlement and count unmatched live inventory. Bids older than a day and "
    "missing books are marked at zero, which can dominate drawdowns and reverse on delayed "
    "settlement. No convergence labels are used. Sample coverage and release delays are "
    "selective, and the final holdout is short. Report every tried variant, unfilled branches, "
    "unsettled inventory and the distinction between modeled and demonstrated executions."
)

METHODOLOGY = {
    "favorite": "Buy the more likely side when its midpoint clears the variant cutoff.",
    "reversion": "Fade a sharp move from the preceding observed midpoint within one hour.",
    "momentum": "Follow a sharp move within a day of the contract's event date.",
    "calibration": "Compare quotes with expanding, outcome-time-aware family and probability-bin base rates.",
    "arbitrage": "Test contemporaneous disjoint temperature bins and nested baseball spreads as two-leg baskets.",
}


def _phase_hash(phase):
    if phase not in _PHASES:
        raise ValueError("Expected validation or holdout")
    return json.loads((_PACKAGE / "data_hashes.json").read_text())[phase]


def _put(work, name, payload):
    target = work / name
    if target.exists():
        if target.is_symlink() or target.read_bytes() != payload:
            raise ValueError(f"Research input conflicts with existing file: {name}")
        return
    with NamedTemporaryFile(dir=work, delete=False) as temp:
        temp.write(payload)
    Path(temp.name).replace(target)


def materialize(work: Path, phase: str) -> str:
    digest = _phase_hash(phase)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    if phase == "validation" and (work / "sift_holdout.json.gz").exists():
        raise ValueError("Validation requires a workspace without holdout data")
    data = (_PACKAGE / f"{phase}.json.gz").read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Research archive failed its checksum")
    code = (_PACKAGE / "backtest.py").read_bytes()
    _put(work, "sift_backtest.py", code)
    _put(work, "sift_backtest_" + hashlib.sha256(code).hexdigest()[:16] + ".py", code)
    _put(work, "sift_market_data_NOTICE.txt", (_PACKAGE / "NOTICE.txt").read_bytes())
    _put(work, f"sift_{phase}.json.gz", data)
    return digest


def cell_source(
    strategy: str, phase: str, seed: int, variant: int, *, stress=False
) -> str:
    data_hash = _phase_hash(phase)
    if (
        strategy not in STRATEGIES
        or type(variant) is not int
        or variant not in (0, 1, 2)
    ):
        raise ValueError("Unknown strategy or variant")
    if type(seed) is not int or type(stress) is not bool:
        raise ValueError("Invalid execution settings")
    code_hash = hashlib.sha256((_PACKAGE / "backtest.py").read_bytes()).hexdigest()
    return f'''# {METHODOLOGY[strategy]}
import gzip
import hashlib
import json
import runpy
from pathlib import Path
from IPython.display import display

archive_name = "sift_{phase}.json.gz"
work = next(folder for folder in (Path("."), Path("files")) if (folder / archive_name).exists())
source = work / "sift_backtest_{code_hash[:16]}.py"
archive = (work / archive_name).read_bytes()
if hashlib.sha256(source.read_bytes()).hexdigest() != "{code_hash}":
    raise ValueError("Simulator checksum mismatch")
if hashlib.sha256(archive).hexdigest() != "{data_hash}":
    raise ValueError("Research data checksum mismatch")
study = json.loads(gzip.decompress(archive))
simulate = runpy.run_path(str(source))["simulate"]
metrics = simulate(study, {strategy!r}, seed={seed}, variant={variant}, stress={stress})
display({{"application/json": metrics}}, raw=True)'''
