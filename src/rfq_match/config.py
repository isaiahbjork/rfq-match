"""Settings: paths and models, from the environment (or a .env file in the working directory)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: Path = Path(".env")) -> None:
    """KEY=value lines; values already in the environment win. No interpolation, no export syntax."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    sample: Path  # catalog.csv, labels.json, rfqs/, ocr/
    recordings: Path  # Claude tapes, one file per document and step
    calibration: Path  # fitted confidence models, one per extractor and picker
    workspace: Path  # runs and review decisions (not committed)
    extract_model: str
    pick_model: str
    max_usd: float

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv()
        env = os.environ.get
        return cls(
            sample=Path(env("RFQ_MATCH_SAMPLE", "data/sample")),
            recordings=Path(env("RFQ_MATCH_RECORDINGS", "recordings")),
            calibration=Path(env("RFQ_MATCH_CALIBRATION", "calibration")),
            workspace=Path(env("RFQ_MATCH_WORKSPACE", ".rfq-match")),
            extract_model=env("RFQ_MATCH_EXTRACT_MODEL", "claude-haiku-5-5") or "claude-haiku-5-5",
            pick_model=env("RFQ_MATCH_PICK_MODEL", "claude-sonnet-5-5") or "claude-sonnet-5-5",
            max_usd=float(env("RFQ_MATCH_MAX_USD", "10") or 10),
        )

    def run_path(self, name: str) -> Path:
        return self.workspace / "runs" / f"{name}.json"
