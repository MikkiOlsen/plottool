"""Turn figures into bytes."""

import io

from matplotlib.figure import Figure

REPORT_DPI = 300   # PNG for Word


def to_bytes(fig: Figure, fmt: str = "svg", dpi: int = REPORT_DPI) -> bytes:
    """Render in memory, without touching the disk."""
    buf = io.BytesIO()
    # No creation date in the file, so the same input gives byte-identical output.
    metadata = {"svg": {"Date": None}, "pdf": {"CreationDate": None}}.get(fmt)
    fig.savefig(buf, format=fmt, dpi=dpi, metadata=metadata)
    return buf.getvalue()
