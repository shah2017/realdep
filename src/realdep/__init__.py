"""Realdep: stop AI agents from installing hallucinated or squatted packages."""

from ._version import __version__
from .checker import check
from .config import Config
from .parse import Request, from_command, from_manifest
from .policy import Verdict, evaluate

__all__ = ["__version__", "Config", "Request", "Verdict", "check", "evaluate", "from_command", "from_manifest"]
