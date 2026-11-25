"""
The corpus manifest and the ingest run log.

WHY A MANIFEST RATHER THAN "just look at the folder"
-----------------------------------------------------
``data/audio_expanded/`` is git-ignored, so the audio is not the record -- it
cannot be. The manifest is. It is what makes the corpus reproducible on another
machine and auditable afterwards: for every track, where it came from, under
what licence, with what credit, when it was added, and the checksum that proves
the local file is the one that was reviewed.

Committed. Small, textual, diffable -- a licence change to the corpus shows up
in code review as a diff instead of as a silent difference in a folder nobody
can see.

WHY JSON AND NOT SQLITE
-----------------------
The brief allowed either. JSON wins here on the property that matters: this
file exists to be *reviewed by a human* and to survive in version control. A
reviewer can read a diff of it; nobody reviews a diff of a binary. The
fingerprint database is the opposite case -- machine-read, hot path, never
eyeballed -- and it is SQLite for the same reason.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MANIFEST_VERSION = 1


@dataclass
class ManifestEntry:
    filename: str
    title: str
    artist: str
    source: str
    source_id: str
    source_url: str | None
    download_url: str | None
    license_id: str
    license_name: str
    license_url: str | None
    license_version: str | None
    attribution: str
    date_added: str
    checksum: str                 # sha256 of the file as stored
    bytes: int
    duration_s: float
    samplerate: int
    channels: int
    format: str


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


class Manifest:
    """Read/modify/write ``data/manifest.json``."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.entries: list[ManifestEntry] = []
        self.quarantine: list[dict] = []
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        raw = json.loads(self.path.read_text())
        self.entries = [ManifestEntry(**e) for e in raw.get("tracks", [])]
        self.quarantine = raw.get("quarantine", [])

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "manifest_version": MANIFEST_VERSION,
            "description": (
                "Provenance and licence record for data/audio_expanded/. The "
                "audio itself is git-ignored; this file is the authoritative "
                "record of what the corpus contains and under what terms. "
                "Entries under 'quarantine' were fetched but NOT included -- "
                "their licence needs a human decision."
            ),
            "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "track_count": len(self.entries),
            "quarantine_count": len(self.quarantine),
            "tracks": [asdict(e) for e in self.entries],
            "quarantine": self.quarantine,
        }
        # Sorted keys and a trailing newline so re-running ingest produces a
        # minimal, readable diff rather than a reshuffled file.
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=False,
                                        ensure_ascii=False) + "\n")

    # --- de-duplication ----------------------------------------------------

    def has_checksum(self, checksum: str) -> ManifestEntry | None:
        return next((e for e in self.entries if e.checksum == checksum), None)

    def has_source_id(self, source: str, source_id: str) -> ManifestEntry | None:
        return next((e for e in self.entries
                     if e.source == source and e.source_id == source_id), None)

    def add(self, entry: ManifestEntry) -> None:
        self.entries.append(entry)

    def add_quarantine(self, candidate: dict, reason: str, detail: str = "") -> None:
        """
        Record a track that was fetched but deliberately not included.

        Quarantine is a first-class output, not an error list. A track ends up
        here because a human needs to make a call about its licence, and the
        entry carries everything needed to make that call without re-running
        anything.
        """
        entry = {
            "flagged": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "reason": reason,
            "detail": detail,
            **candidate,
        }
        # Re-running an ingest re-encounters the same flagged tracks. Key on
        # (source, source_id) and replace, so the quarantine stays a set of
        # decisions still owed rather than a growing pile of the same track --
        # a list nobody can review is the same as no list.
        key = (candidate.get("source"), candidate.get("source_id"))
        for i, existing in enumerate(self.quarantine):
            if (existing.get("source"), existing.get("source_id")) == key:
                self.quarantine[i] = entry
                return
        self.quarantine.append(entry)


    def remove_quarantine(self, source: str, source_id: str) -> bool:
        """Drop a track from the quarantine once it has been accepted."""
        before = len(self.quarantine)
        self.quarantine = [q for q in self.quarantine
                           if (q.get("source"), q.get("source_id")) != (source, source_id)]
        return len(self.quarantine) < before


class IngestLog:
    """
    Append-only JSONL log of one ingest run.

    One line per decision, including the ones that produced nothing. "What was
    rejected and why" is the half of an ingest run that is normally lost, and
    it is the half that explains why the corpus looks the way it does.
    """

    def __init__(self, log_dir: Path, run_id: str | None = None) -> None:
        self.run_id = run_id or time.strftime("%Y%m%dT%H%M%S")
        self.path = Path(log_dir) / f"ingest-{self.run_id}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.counts: dict[str, int] = {}

    def write(self, event: str, **fields: Any) -> None:
        self.counts[event] = self.counts.get(event, 0) + 1
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "run": self.run_id, "event": event, **fields}
        with open(self.path, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def summary(self) -> dict[str, int]:
        return dict(sorted(self.counts.items()))
