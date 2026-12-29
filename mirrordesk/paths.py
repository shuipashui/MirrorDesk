"""Assets live beside the package in both source and PyInstaller builds."""
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parents[1] / "tools"
