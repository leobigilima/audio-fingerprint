"""
Query matching: hashes -> identified track.

Port of ``matlab_reference/search_database.m``, implementing Wang (2003)
section 2.3, "Searching and Scoring".

WHY THE HISTOGRAM WORKS
-----------------------
If a query really is an excerpt of a database track, then every genuinely
matching feature sits at the same *relative* position in both. So for each
matching hash, t_database - t_query is the same constant: the offset of the
excerpt within the track. Histogram those differences and a true match shows up
as a sharp spike; a non-matching track contributes only coincidental hash
collisions, whose differences are scattered uniformly with no spike.

That is the whole trick, and it is why the score is `max(histogram)` rather
than `number of matching hashes`. Raw collision count grows with database size
and with how generic a track is. The aligned count does not.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from . import database as db
from .params import DEFAULT, Params
from .hashes import generate_fingerprints
from .peaks import find_peaks_constellation
from .spectrogram import compute_spectrogram
from .audio_io import to_mono, resample_to


@dataclass
class TrackScore:
    track_id: int
    title: str
    artist: str
    score: int            # tallest delta-t histogram bin
    offset_frames: int    # the delta-t at that bin
    offset_s: float       # same, in seconds into the track
    raw_matches: int      # total hash collisions, aligned or not


@dataclass
class MatchResult:
    matched: bool
    query_hashes: int
    best: Optional[TrackScore] = None
    ranked: list[TrackScore] = field(default_factory=list)
    threshold: int = 0

    @property
    def margin(self) -> Optional[float]:
        """
        Ratio of the best score to the runner-up.

        Not part of the MATLAB reference. Added because with a growing database
        the absolute threshold alone becomes a poor discriminator, and the
        gap to the next-best track is the more stable signal. Reported so the
        Phase 4 threshold retuning has something to work from; it does NOT
        currently gate the match decision, which stays faithful to MATLAB.
        """
        if len(self.ranked) < 2 or self.ranked[1].score == 0:
            return None
        return self.ranked[0].score / self.ranked[1].score


def score_alignments(
    pairs: np.ndarray, query_times: np.ndarray, params: Params
) -> dict[int, tuple[int, int, int]]:
    """
    Group hash collisions by track and find each track's best time alignment.

    ``pairs`` is the (M,3) [query_index, track_id, offset_frame] array from
    ``database.lookup``.

    Returns {track_id: (score, best_delta_frames, raw_matches)}.

    MATLAB built a per-track list and called histcounts with unit-width bins.
    Since delta is an integer number of frames, "unit-width histogram" is just
    a count of identical integers, which np.bincount does in one pass -- same
    result, no binning edge cases, and no O(tracks x pairs) rescanning.
    """
    out: dict[int, tuple[int, int, int]] = {}
    if pairs.shape[0] == 0:
        return out

    qi = pairs[:, 0]
    track_ids = pairs[:, 1]
    t_db = pairs[:, 2]
    delta = t_db - query_times[qi]          # t_database - t_sample

    order = np.argsort(track_ids, kind="stable")
    track_ids, delta = track_ids[order], delta[order]
    bounds = np.flatnonzero(np.diff(track_ids)) + 1
    for grp_d, grp_t in zip(
        np.split(delta, bounds), np.split(track_ids, bounds)
    ):
        if grp_d.size == 0:
            continue
        shift = grp_d.min()
        counts = np.bincount(grp_d - shift)
        peak = int(counts.argmax())
        out[int(grp_t[0])] = (int(counts[peak]), int(peak + shift), int(grp_d.size))
    return out


def identify(
    conn: sqlite3.Connection,
    audio: np.ndarray,
    fs: int,
    params: Params = DEFAULT,
    corpus: str | None = None,
) -> MatchResult:
    """
    Identify an audio snippet against the database.

    ``corpus`` restricts matching to one corpus. The API passes
    ``corpus='expanded'`` so that the non-redistributable original 13 can never
    be returned to a client even if they share a database file.
    """
    audio = to_mono(audio)
    if fs != params.target_fs:
        audio = resample_to(audio, fs, params.target_fs)

    S, _f, _t = compute_spectrogram(audio, params.target_fs, params)
    pf, pt = find_peaks_constellation(S, params)
    q_hashes, q_times = generate_fingerprints(pf, pt, params)

    if len(q_hashes) == 0:
        return MatchResult(matched=False, query_hashes=0,
                           threshold=params.match_threshold)

    pairs = db.lookup(conn, q_hashes)
    scored = score_alignments(pairs, q_times, params)

    meta = {
        t.id: t for t in db.get_tracks(conn, corpus=corpus)
    }
    ranked = [
        TrackScore(
            track_id=tid,
            title=meta[tid].title,
            artist=meta[tid].artist,
            score=sc,
            offset_frames=off,
            offset_s=off * params.frame_duration_s,
            raw_matches=raw,
        )
        for tid, (sc, off, raw) in scored.items()
        if tid in meta
    ]
    # Sort by score desc; ties broken by ascending track_id, which is what
    # MATLAB's max() does (it returns the first index attaining the maximum).
    ranked.sort(key=lambda r: (-r.score, r.track_id))

    if not ranked:
        return MatchResult(matched=False, query_hashes=len(q_hashes),
                           threshold=params.match_threshold)

    best = ranked[0]
    matched = best.score >= params.match_threshold
    return MatchResult(
        matched=matched,
        query_hashes=len(q_hashes),
        best=best if matched else None,
        ranked=ranked,
        threshold=params.match_threshold,
    )
