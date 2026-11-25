"""
Source adapters for Creative-Commons / public-domain audio.

Each adapter normalises a catalogue's search results into ``TrackCandidate``.
Nothing here downloads audio or decides anything about licences -- adapters
report what the source claimed, and ``licenses.py`` decides what that means.
Keeping those separate is what makes the licence policy auditable in one place
instead of smeared across three API clients.

A DELIBERATE INEFFICIENCY
-------------------------
Both APIs below can filter by licence server-side, and this code mostly does
not use that. Every candidate is re-classified locally from the licence URL the
source returned. The reason: a server-side filter means trusting the catalogue's
own idea of which licences are "open", which is precisely the assumption this
pipeline is built to avoid. Fetching wider and filtering with our own rules
costs a few extra HTTP requests and makes the rejection reason for every single
track reconstructible from the log.
"""

from __future__ import annotations

import os
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass, field

import httpx

# WHY httpx AND NOT urllib
# ------------------------
# Two concrete failures, both hit while building this:
#
#  1. ccMixter's API duplicates its ENTIRE JSON payload into an `X-JSON:`
#     response header -- 90 KB of it for a 25-result query. Python's
#     http.client caps a single header line at 64 KB and raises LineTooLong,
#     so every ccMixter request fails under urllib while curl and httpx handle
#     it fine. This is not something to work around by shrinking the page size;
#     the header scales with the results either way.
#  2. Python installed from python.org does not use the macOS system trust
#     store, so urllib raises CERTIFICATE_VERIFY_FAILED. httpx bundles certifi
#     and verifies correctly out of the box.
#
# Verification stays ON. This pipeline makes licence decisions based on what a
# remote server reports, so an unauthenticated connection would undermine the
# entire point of the licence module.

USER_AGENT = (
    "audio-fingerprint-portfolio/0.1 "
    "(academic portfolio project; contact via repository)"
)
TIMEOUT = 45


@dataclass
class TrackCandidate:
    """One search hit, before any licence decision or download."""
    source: str                       # 'ccmixter' | 'openverse' | 'jamendo'
    source_id: str
    title: str
    artist: str
    download_url: str
    landing_url: str | None = None
    license_url: str | None = None
    license_code: str | None = None
    license_name: str | None = None
    duration_s: float | None = None
    filetype: str | None = None
    # Extra headers this source needs on the AUDIO download (not the search).
    # ccMixter uses hotlink protection and serves 403 without a Referer from
    # its own domain; see the adapter.
    download_headers: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)


def _text(v, default: str = "") -> str:
    """
    Coerce a source-provided field to a stripped string.

    Catalogue APIs are not consistently typed: ccMixter returns a JSON NUMBER
    for a track literally named "2026", which makes the obvious
    ``(x or "").strip()`` raise on the one record that has it. Normalising at
    the boundary keeps that from being every adapter's problem.
    """
    if v is None:
        return default
    s = str(v).strip()
    return s or default


def _get_json(url: str) -> dict | list:
    r = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT,
                  follow_redirects=True)
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------------------
# ccMixter
# ---------------------------------------------------------------------------

# ccMixter mirrors the whole JSON body into an X-JSON response header (see the
# note at the top of this module). The header therefore grows with the page
# size, and at limit=50 it overflows httpx's receive buffer too -- the same
# failure as urllib's, just at a higher ceiling. 20 keeps the header comfortably
# small, and pagination below makes the page size invisible to callers.
CCMIXTER_PAGE = 20


def ccmixter(limit: int = 50, offset: int = 0,
             tags: str | None = None) -> Iterator[TrackCandidate]:
    """
    ccMixter's query API. No key required.

    Returns per-upload ``license_url`` and ``license_name``, which is the good
    case: an authoritative machine-readable licence per track.

    Each upload carries several files (mp3, flac, sometimes stems). The mp3 is
    preferred -- FLAC would be a larger download for audio that is about to be
    resampled to 8 kHz mono anyway, where the extra fidelity cannot survive.

    ``limit`` is the number of candidates wanted in total; the request is split
    into pages internally to stay under the server's header quirk.
    """
    fetched = 0
    page_size = CCMIXTER_PAGE
    while fetched < limit:
        want = min(page_size, limit - fetched)
        data = _ccmixter_fetch_page(offset + fetched, want, tags)
        if data is None:
            # Even a single-record page overflowed. That record is unfetchable
            # through this API; step over it rather than stalling the run.
            fetched += 1
            continue
        if not data:
            return                      # source exhausted
        yield from _ccmixter_page(data)
        fetched += len(data)
        if len(data) < want:
            return


def _ccmixter_fetch_page(offset: int, page: int,
                         tags: str | None) -> list | None:
    """
    Fetch one page, halving the page size on a header overflow.

    The X-JSON header scales with the *content* of the results, not just their
    count -- uploads with long tag lists and descriptions produce much bigger
    headers than sparse ones. So a page size that works at offset 0 can still
    overflow at offset 80, which is exactly what happens on this API. A fixed
    page size cannot be chosen safely in advance; backing off on the actual
    failure can.

    Returns the records, [] if the source is exhausted, or None if even a
    single record could not be fetched.
    """
    while page >= 1:
        params = {"f": "json", "limit": str(page), "offset": str(offset)}
        if tags:
            params["tags"] = tags
        try:
            data = _get_json("https://ccmixter.org/api/query?"
                             + urllib.parse.urlencode(params))
            return data if isinstance(data, list) else []
        except httpx.RemoteProtocolError:
            page //= 2                  # oversized X-JSON header; take less
        except httpx.HTTPError:
            return []
    return None


def _ccmixter_page(data: list) -> Iterator[TrackCandidate]:
    for up in data:
        files = up.get("files") or []
        chosen = None
        for want in ("mp3", "flac", "ogg", "wav"):
            for f in files:
                info = f.get("file_format_info") or {}
                if info.get("default-ext") == want and f.get("download_url"):
                    chosen = f
                    break
            if chosen:
                break
        if not chosen:
            continue

        info = chosen.get("file_format_info") or {}
        # ccMixter reports playing time as "M:SS"; convert where parseable.
        dur = None
        ps = info.get("ps")
        if isinstance(ps, str) and ":" in ps:
            try:
                mm, ss = ps.split(":")[:2]
                dur = int(mm) * 60 + int(ss)
            except ValueError:
                dur = None

        yield TrackCandidate(
            source="ccmixter",
            source_id=str(up.get("upload_id")),
            title=_text(up.get("upload_name"), "Untitled"),
            artist=_text(up.get("user_name"), "Unknown"),
            download_url=chosen["download_url"],
            landing_url=f"https://ccmixter.org/files/{up.get('user_name')}/{up.get('upload_id')}",
            license_url=up.get("license_url"),
            license_name=up.get("license_name"),
            duration_s=dur,
            filetype=info.get("default-ext"),
            # ccMixter serves 403 on direct content links without a Referer
            # from its own domain -- ordinary hotlink protection. These files
            # are openly published under CC licences and the site links them
            # from each track's page; sending the track's own page as the
            # Referer is precisely what a browser does when a visitor clicks
            # the download link.
            download_headers={
                "Referer":
                    f"https://ccmixter.org/files/{up.get('user_name')}/{up.get('upload_id')}"
            },
        )


# ---------------------------------------------------------------------------
# Openverse
# ---------------------------------------------------------------------------

def openverse(query: str, page_size: int = 50, page: int = 1,
              license_filter: str | None = None) -> Iterator[TrackCandidate]:
    """
    Openverse audio search. No key required for modest rates.

    Openverse aggregates Jamendo, Wikimedia Commons and Freesound behind one
    schema (as of 2026-11 its /v1/audio/stats/ lists only those three -- Free
    Music Archive is no longer among them), and returns a separate ``license`` code and
    ``license_version`` -- which is why ``licenses.identify`` accepts a code as
    well as a URL.

    ``license_filter`` is passed through when supplied (it narrows the result
    set usefully), but the result is still re-classified locally. See the module
    docstring.
    """
    fetched = 0
    cur_page = page
    while fetched < page_size:
        want = min(OPENVERSE_MAX_PAGE_SIZE, page_size - fetched)
        params = {"q": query, "page_size": str(want), "page": str(cur_page)}
        if license_filter:
            params["license"] = license_filter
        try:
            data = _get_json("https://api.openverse.org/v1/audio/?" +
                             urllib.parse.urlencode(params))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 429):
                # Anonymous quota reached. Stop cleanly with what we have
                # rather than failing the whole run -- partial ingest is a
                # normal outcome and the manifest already has the rest.
                return
            raise
        if not isinstance(data, dict):
            return
        results = data.get("results", [])
        if not results:
            return
        yield from _openverse_page(results)
        fetched += len(results)
        cur_page += 1


# Openverse rejects an anonymous request with page_size > 20 -- and reports it
# as 401 Unauthorized rather than 400, which reads like an auth problem and is
# not one. Capping here and paginating keeps the caller's --limit meaningful.
OPENVERSE_MAX_PAGE_SIZE = 20


def _openverse_page(results: list) -> Iterator[TrackCandidate]:
    for r in results:
        dl = r.get("url")
        if not dl:
            continue
        dur_ms = r.get("duration")
        version = r.get("license_version")
        code = r.get("license")
        yield TrackCandidate(
            source="openverse",
            source_id=str(r.get("id")),
            title=_text(r.get("title"), "Untitled"),
            artist=_text(r.get("creator"), "Unknown"),
            download_url=dl,
            landing_url=r.get("foreign_landing_url"),
            license_url=r.get("license_url"),
            license_code=f"{code}" if code else None,
            license_name=f"{code} {version}".strip() if code else None,
            duration_s=(dur_ms / 1000.0) if isinstance(dur_ms, (int, float)) else None,
            filetype=r.get("filetype"),
            extra={"upstream_source": r.get("source")},
        )


# ---------------------------------------------------------------------------
# Jamendo (optional -- requires registration)
# ---------------------------------------------------------------------------

def jamendo(limit: int = 50, offset: int = 0,
            tags: str | None = None) -> Iterator[TrackCandidate]:
    """
    Jamendo's API. Requires a client ID in ``JAMENDO_CLIENT_ID``.

    Included because the brief named it, but it is NOT part of the default
    source set: it needs a registered application, and without a key it returns
    a 200 response with an authorisation error in the body -- which is exactly
    the kind of soft failure that silently produces an empty corpus. So the
    absence of a key raises here rather than yielding nothing.

    Most Jamendo content is reachable through the Openverse adapter anyway,
    keylessly.
    """
    client_id = os.environ.get("JAMENDO_CLIENT_ID")
    if not client_id:
        raise RuntimeError(
            "JAMENDO_CLIENT_ID is not set. Register at "
            "https://devportal.jamendo.com/ or use the ccmixter/openverse "
            "sources, which need no key."
        )
    params = {
        "client_id": client_id, "format": "json", "limit": str(limit),
        "offset": str(offset), "include": "licenses", "audioformat": "mp32",
    }
    if tags:
        params["tags"] = tags
    data = _get_json("https://api.jamendo.com/v3.0/tracks/?" +
                     urllib.parse.urlencode(params))
    if not isinstance(data, dict):
        return
    if (data.get("headers") or {}).get("status") != "success":
        raise RuntimeError(
            f"Jamendo API error: {(data.get('headers') or {}).get('error_message')}"
        )

    for t in data.get("results", []):
        if not t.get("audiodownload"):
            continue
        yield TrackCandidate(
            source="jamendo",
            source_id=str(t.get("id")),
            title=_text(t.get("name"), "Untitled"),
            artist=_text(t.get("artist_name"), "Unknown"),
            download_url=t["audiodownload"],
            landing_url=t.get("shareurl"),
            license_url=t.get("license_ccurl"),
            duration_s=t.get("duration"),
            filetype="mp3",
        )


SOURCES = {"ccmixter": ccmixter, "openverse": openverse, "jamendo": jamendo}


# ---------------------------------------------------------------------------
# Lookup by ID -- for re-queuing quarantined tracks after a policy change
# ---------------------------------------------------------------------------

def lookup(source: str, source_ids: list[str]) -> Iterator[TrackCandidate]:
    """
    Fresh candidates for tracks already seen, fetched by their source IDs.

    The quarantine deliberately stores no download URL -- nothing in it was
    ever meant to be fetched -- so after a policy change the track has to be
    looked up again. That is also the right behaviour on its own terms: the
    licence is re-read from the source as it is NOW, not trusted from what was
    recorded months ago, in case the artist has since changed it.
    """
    if source == "ccmixter":
        for i in range(0, len(source_ids), CCMIXTER_PAGE):
            chunk = source_ids[i:i + CCMIXTER_PAGE]
            params = {"f": "json", "ids": ",".join(chunk)}
            try:
                data = _get_json("https://ccmixter.org/api/query?"
                                 + urllib.parse.urlencode(params))
            except httpx.HTTPError:
                continue
            if isinstance(data, list):
                yield from _ccmixter_page(data)
    elif source == "openverse":
        for sid in source_ids:
            try:
                r = _get_json(f"https://api.openverse.org/v1/audio/{sid}/")
            except httpx.HTTPError:
                continue
            if isinstance(r, dict):
                yield from _openverse_page([r])
    else:
        raise ValueError(f"No ID lookup for source {source!r}")


def download(url: str, dest, max_bytes: int = 60 * 1024 * 1024,
             headers: dict | None = None) -> int:
    """
    Stream a file to disk with a hard size cap.

    The cap is enforced while streaming, not by trusting Content-Length, so a
    server that under-reports its size cannot fill the disk.

    ``headers`` carries per-source requirements -- in practice ccMixter's
    Referer. Note this keeps our own honest User-Agent: the 403 is hotlink
    protection keyed on Referer, not a block on non-browser clients, so there
    is no need to impersonate a browser and this code does not.
    """
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    total = 0
    with httpx.stream("GET", url, headers=hdrs,
                      timeout=TIMEOUT, follow_redirects=True) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as out:
            for chunk in resp.iter_bytes(1 << 16):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"Download exceeded {max_bytes} bytes; aborted at {total}."
                    )
                out.write(chunk)
    return total
