"""Name intelligence: popularity, typo-squat similarity and import-name confusion."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources

# Python import names that differ from the package that provides them. Asking
# to install the import name is a classic hallucination, and several of these
# import names are registered on PyPI by unrelated (sometimes malicious) parties.
PY_IMPORT_ALIASES = {
    "sklearn": "scikit-learn",
    "cv2": "opencv-python",
    "pil": "pillow",
    "yaml": "pyyaml",
    "bs4": "beautifulsoup4",
    "dotenv": "python-dotenv",
    "jwt": "pyjwt",
    "crypto": "pycryptodome",
    "dateutil": "python-dateutil",
    "magic": "python-magic",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "serial": "pyserial",
    "usb": "pyusb",
    "openssl": "pyopenssl",
    "attr": "attrs",
    "skimage": "scikit-image",
    "fitz": "pymupdf",
    "telegram": "python-telegram-bot",
    "mysqldb": "mysqlclient",
    "googleapiclient": "google-api-python-client",
    "win32api": "pywin32",
    "win32com": "pywin32",
    "dns": "dnspython",
    "ldap": "python-ldap",
    "levenshtein": "python-levenshtein",
    "multipart": "python-multipart",
    "jose": "python-jose",
    "slugify": "python-slugify",
    "socketio": "python-socketio",
    "engineio": "python-engineio",
    "gi": "pygobject",
    "zmq": "pyzmq",
    "faiss": "faiss-cpu",
    "tensorflow_hub": "tensorflow-hub",
    "pydantic_settings": "pydantic-settings",
    "google.generativeai": "google-generativeai",
    "sentence_transformers": "sentence-transformers",
}


def normalize(ecosystem: str, name: str) -> str:
    n = name.lower()
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", n)
    if ecosystem == "crates":
        return n.replace("_", "-")
    return n


@lru_cache(maxsize=1)
def _data() -> dict:
    with resources.files("realdep.data").joinpath("popular.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=8)
def popular(ecosystem: str) -> tuple[list[str], frozenset[str]]:
    names = _data().get(ecosystem, [])
    return names, frozenset(normalize(ecosystem, n) for n in names)


def popularity_rank(ecosystem: str, name: str) -> int | None:
    names, norm = popular(ecosystem)
    n = normalize(ecosystem, name)
    if n not in norm:
        return None
    for i, cand in enumerate(names):
        if normalize(ecosystem, cand) == n:
            return i + 1
    return None  # pragma: no cover


def _distance(a: str, b: str, limit: int) -> int:
    """Optimal-string-alignment distance with an early exit above ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] | None = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _strip_scope(name: str) -> str:
    return name.split("/", 1)[1] if name.startswith("@") and "/" in name else name


def similar_popular(ecosystem: str, name: str, max_results: int = 3) -> list[str]:
    """Popular names this one is suspiciously close to (it is not itself popular)."""
    names, norm = popular(ecosystem)
    target = normalize(ecosystem, name)
    if target in norm or len(_strip_scope(target)) < 4:
        return []
    limit = 1 if len(_strip_scope(target)) <= 6 else 2
    squashed = re.sub(r"[-_.]", "", target)
    hits: list[tuple[int, int, str]] = []
    for rank, cand in enumerate(names):
        c = normalize(ecosystem, cand)
        if c == target:
            continue
        d = _distance(target, c, limit)
        if d > limit and re.sub(r"[-_.]", "", c) == squashed:
            d = 1  # same letters, different separators: requests_oauth vs requests-oauth
        if d <= limit:
            hits.append((d, rank, cand))
    hits.sort()
    return [h[2] for h in hits[:max_results]]


def import_alias(ecosystem: str, name: str) -> str | None:
    if ecosystem != "pypi":
        return None
    return PY_IMPORT_ALIASES.get(name.lower())
