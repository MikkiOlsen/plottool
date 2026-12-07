"""Turn figures into bytes (for the web page) or files (for reports)."""

import io
from pathlib import Path

from matplotlib.figure import Figure

PREVIEW_DPI = 100  # PNG on screen
REPORT_DPI = 300   # PNG for Word


def to_bytes(fig: Figure, fmt: str = "svg", dpi: int = REPORT_DPI) -> bytes:
    """Render in memory, without touching the disk."""
    buf = io.BytesIO()
    # No creation date in the file, so the same input gives byte-identical output.
    metadata = {"svg": {"Date": None}, "pdf": {"CreationDate": None}}.get(fmt)
    fig.savefig(buf, format=fmt, dpi=dpi, metadata=metadata)
    return buf.getvalue()


def save(fig: Figure, stem: Path, formats=("svg", "png")) -> list[Path]:
    """Write e.g. out/cpt_CPT001.svg and out/cpt_CPT001.png."""
    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    paths = []
    for fmt in formats:
        path = stem.with_suffix(f".{fmt}")
        path.write_bytes(to_bytes(fig, fmt))
        paths.append(path)
    return paths
