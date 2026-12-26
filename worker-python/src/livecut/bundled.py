"""Resolve read-only CLI resources from the wheel or the matching source tree."""

from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_BUNDLED = _PACKAGE / "_bundled"

# Editable installs (also the Workbench image) use the originals. An installed
# wheel never searches its ancestors or the user's current directory for schemas.
if _PACKAGE.parts[-3:] == ("worker-python", "src", "livecut") and not _BUNDLED.exists():
    _ROOT = _PACKAGE.parents[2]
    CONTRACTS = _ROOT / "contracts"
    SAMPLE = _ROOT / "frontend/preview/public/sample"
else:
    CONTRACTS = _BUNDLED / "contracts"
    SAMPLE = _BUNDLED / "sample"
