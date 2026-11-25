"""
Ingest CLI: search -> licence-check -> download -> validate -> record.

    python -m backend.ingest.fetch --source ccmixter --limit 40
    python -m backend.ingest.fetch --source openverse --query "instrumental jazz" --limit 40
    python -m backend.ingest.fetch --dry-run --source ccmixter --limit 20
    python -m backend.ingest.fetch --review          # show the quarantine
    python -m backend.ingest.fetch --requeue         # retry quarantine after a policy change

ORDER OF OPERATIONS, AND WHY IT IS THIS ORDER
----------------------------------------------
The licence is checked BEFORE the download, not after. A track whose licence
needs review is never fetched at all -- it is recorded in the quarantine from
its search metadata alone. This means the only audio that ever lands on disk is
audio already cleared for the corpus, so there is no window in which
unreviewed material is sitting in the working directory waiting to be cleaned
up, and no temptation to "just use it since it's already downloaded".

Every decision, including every rejection, is written to
``data/logs/ingest-<timestamp>.jsonl``. An ingest run's value is as much in
what it refused as in what it kept.

IDEMPOTENCE
-----------
Re-running is safe and cheap. A track already in the manifest is skipped on its
source ID before any network call for the audio, so a second run over the same
search costs one search request and nothing else.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
from pathlib import Path

# `backend/` is the import root for this project's own packages, so `ingest`
# and `fingerprint` are importable the same way from the CLI, the API and the
# tests. Mixing `backend.ingest.x` and `ingest.x` in different modules breaks
# relative imports depending on which entry point was used.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fingerprint import database as db  # noqa: E402
from ingest import sources  # noqa: E402
from ingest.licenses import (  # noqa: E402
    Policy,
    attribution_text,
    identify,
    url_for_version,
)
from ingest.manifest import (  # noqa: E402
    IngestLog,
    Manifest,
    ManifestEntry,
    sha256_file,
)
from ingest.validate import validate_file  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
AUDIO_DIR = ROOT / "data" / "audio_expanded"
MANIFEST = ROOT / "data" / "manifest.json"
LOG_DIR = ROOT / "data" / "logs"
TMP_DIR = ROOT / "data" / "ingest_tmp"
DB_PATH = ROOT / "data" / "fingerprints.sqlite"


def safe_filename(artist: str, title: str, source_id: str, ext: str) -> str:
    """
    Build a stable, filesystem-safe name.

    The source ID is included so two tracks that normalise to the same
    artist/title string cannot collide and silently overwrite each other --
    which is a real failure mode on catalogues with many "Untitled" uploads.
    """
    def slug(s: str) -> str:
        s = unicodedata.normalize("NFKD", s)
        s = "".join(c for c in s if not unicodedata.combining(c))
        s = re.sub(r"[^\w\s-]", "", s).strip()
        s = re.sub(r"[-\s]+", "_", s)
        return s[:60] or "untitled"
    return f"{slug(artist)}--{slug(title)}--{source_id}.{ext.lstrip('.')}"


def run(args: argparse.Namespace) -> int:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    manifest = Manifest(MANIFEST)
    log = IngestLog(LOG_DIR)
    conn = db.connect(DB_PATH) if DB_PATH.exists() else None

    source_label = "quarantine (requeue)" if args.requeue else args.source
    log.write("run_start", source=source_label, query=args.query,
              limit=args.limit, dry_run=args.dry_run,
              existing_tracks=len(manifest.entries))

    print(f"=== Ingest run {log.run_id} ===")
    print(f"  source     : {source_label}" +
          (f'  query="{args.query}"' if args.query else ""))
    print(f"  manifest   : {len(manifest.entries)} tracks, "
          f"{len(manifest.quarantine)} quarantined")
    print(f"  mode       : {'DRY RUN (nothing downloaded)' if args.dry_run else 'live'}")
    print(f"  log        : {log.path.relative_to(ROOT)}\n")

    # --- search ------------------------------------------------------------
    try:
        if args.requeue:
            candidates = requeue_candidates(manifest)
        elif args.source == "ccmixter":
            candidates = list(sources.ccmixter(limit=args.limit, offset=args.offset,
                                               tags=args.query))
        elif args.source == "openverse":
            if not args.query:
                print("ERROR: --query is required for the openverse source.",
                      file=sys.stderr)
                return 2
            candidates = list(sources.openverse(args.query, page_size=args.limit,
                                                page=args.page))
        elif args.source == "jamendo":
            candidates = list(sources.jamendo(limit=args.limit, offset=args.offset,
                                              tags=args.query))
        else:
            print(f"ERROR: unknown source {args.source}", file=sys.stderr)
            return 2
    except Exception as exc:
        log.write("search_failed", error=str(exc))
        print(f"ERROR: search failed: {exc}", file=sys.stderr)
        return 1

    log.write("search_complete", n_candidates=len(candidates))
    print(f"Found {len(candidates)} candidates.\n")

    added = 0
    for cand in candidates:
        label = f"{cand.artist} - {cand.title}"[:58]

        # --- already held? -------------------------------------------------
        if manifest.has_source_id(cand.source, cand.source_id):
            log.write("skip_known", source=cand.source, source_id=cand.source_id,
                      title=cand.title)
            print(f"  [skip ] {label:<58} already in manifest")
            continue

        # --- LICENCE GATE, before any audio is fetched ---------------------
        lic, version = identify(cand.license_url, cand.license_code,
                                cand.license_name)
        if lic.policy is not Policy.AUTO_ACCEPT:
            manifest.add_quarantine(
                {
                    "source": cand.source, "source_id": cand.source_id,
                    "title": cand.title, "artist": cand.artist,
                    "source_url": cand.landing_url,
                    "license_reported": cand.license_name or cand.license_code,
                    "license_url": cand.license_url,
                    "license_resolved": lic.id,
                },
                reason=f"license_{lic.policy.value}",
                detail=(lic.note or
                        "Not clearly attribution-only or public domain."),
            )
            log.write("quarantine", source=cand.source, source_id=cand.source_id,
                      title=cand.title, license_id=lic.id,
                      license_url=cand.license_url, reason=lic.policy.value)
            print(f"  [FLAG ] {label:<58} {lic.id} -> review")
            continue

        if args.dry_run:
            log.write("dry_run_accept", source=cand.source,
                      source_id=cand.source_id, title=cand.title,
                      license_id=lic.id)
            print(f"  [would] {label:<58} {lic.id}")
            added += 1
            continue

        # --- download ------------------------------------------------------
        ext = (cand.filetype or "mp3").replace("mp32", "mp3")
        fname = safe_filename(cand.artist, cand.title, cand.source_id, ext)
        tmp = TMP_DIR / fname
        try:
            n_bytes = sources.download(cand.download_url, tmp,
                                       headers=cand.download_headers)
        except Exception as exc:
            log.write("download_failed", source=cand.source,
                      source_id=cand.source_id, title=cand.title, error=str(exc))
            print(f"  [fail ] {label:<58} download: {str(exc)[:40]}")
            tmp.unlink(missing_ok=True)
            continue

        # --- validate ------------------------------------------------------
        vr = validate_file(tmp, conn=conn)
        if not vr.ok:
            log.write("rejected", source=cand.source, source_id=cand.source_id,
                      title=cand.title, reason=vr.reason, detail=vr.detail,
                      duplicate_of=vr.duplicate_of, duration_s=vr.duration_s)
            print(f"  [rej  ] {label:<58} {vr.reason}: {vr.detail[:34]}")
            tmp.unlink(missing_ok=True)
            continue

        checksum = sha256_file(tmp)
        if (existing := manifest.has_checksum(checksum)):
            log.write("rejected", source=cand.source, source_id=cand.source_id,
                      title=cand.title, reason="duplicate_checksum",
                      detail=existing.filename)
            print(f"  [rej  ] {label:<58} byte-identical to {existing.filename[:22]}")
            tmp.unlink(missing_ok=True)
            continue

        # --- accept --------------------------------------------------------
        dest = AUDIO_DIR / fname
        tmp.replace(dest)
        entry = ManifestEntry(
            filename=fname, title=cand.title, artist=cand.artist,
            source=cand.source, source_id=cand.source_id,
            source_url=cand.landing_url, download_url=cand.download_url,
            license_id=lic.id, license_name=lic.name,
            # Version-specific deed, not the generic 4.0 one.
            license_url=url_for_version(lic, version),
            license_version=version,
            attribution=attribution_text(cand.title, cand.artist, lic, version,
                                         cand.landing_url),
            date_added=time.strftime("%Y-%m-%dT%H:%M:%S"),
            checksum=checksum, bytes=n_bytes, duration_s=vr.duration_s,
            samplerate=vr.samplerate, channels=vr.channels, format=vr.format,
        )
        manifest.add(entry)
        manifest.remove_quarantine(cand.source, cand.source_id)
        manifest.save()          # save incrementally: an interrupted run keeps
                                 # what it already earned
        log.write("accepted", source=cand.source, source_id=cand.source_id,
                  title=cand.title, artist=cand.artist, license_id=lic.id,
                  filename=fname, duration_s=vr.duration_s,
                  n_peaks=vr.n_peaks, n_hashes=vr.n_hashes, bytes=n_bytes)
        added += 1
        print(f"  [ADD  ] {label:<58} {lic.id:<10} {vr.duration_s:5.0f}s "
              f"{vr.n_hashes:6d} hashes")

    manifest.save()
    if conn:
        conn.close()

    log.write("run_end", added=added, manifest_total=len(manifest.entries))
    print("\n=== Summary ===")
    for event, n in log.summary().items():
        print(f"  {event:<20} {n}")
    print(f"\n  corpus now: {len(manifest.entries)} tracks")
    print(f"  quarantined: {len(manifest.quarantine)} (run --review to inspect)")
    print(f"  log: {log.path.relative_to(ROOT)}")
    if added and not args.dry_run:
        print("\nNext: python -m backend.build_db --audio data/audio_expanded "
              "--db data/fingerprints.sqlite")
    return 0


def requeue_candidates(manifest: Manifest) -> list:
    """
    Quarantined tracks whose recorded licence the CURRENT policy accepts.

    Pre-filtering on the recorded licence just avoids pointless lookups for
    tracks that would be quarantined again. It is not the decision: every
    candidate returned here still goes through the normal licence gate in
    ``run`` on the licence the source reports today.
    """
    by_source: dict[str, list[str]] = {}
    for q in manifest.quarantine:
        lic, _v = identify(q.get("license_url"), None, q.get("license_reported"))
        if lic.policy is Policy.AUTO_ACCEPT:
            by_source.setdefault(q["source"], []).append(q["source_id"])
    out = []
    for source, ids in by_source.items():
        print(f"  re-querying {len(ids)} {source} track(s) by ID...")
        out.extend(sources.lookup(source, ids))
    return out


def review(args: argparse.Namespace) -> int:
    """Print the quarantine so a human can make the licence calls."""
    manifest = Manifest(MANIFEST)
    if not manifest.quarantine:
        print("Quarantine is empty.")
        return 0
    by_license: dict[str, list[dict]] = {}
    for q in manifest.quarantine:
        by_license.setdefault(q.get("license_resolved", "UNKNOWN"), []).append(q)

    print(f"=== Quarantine: {len(manifest.quarantine)} tracks awaiting review ===\n")
    print("These were found by an ingest run and deliberately NOT included.")
    print("Each needs a human decision about whether its licence permits this use.\n")
    for lic_id, items in sorted(by_license.items(),
                                key=lambda kv: -len(kv[1])):
        print(f"--- {lic_id}  ({len(items)} tracks) ---")
        print(f"    {items[0].get('detail', '')}")
        for q in items[:8]:
            print(f"      {q.get('artist','?')} - {q.get('title','?')}")
            print(f"        {q.get('source_url') or q.get('license_url') or ''}")
        if len(items) > 8:
            print(f"      ... and {len(items)-8} more")
        print()
    print("To include a licence class, change its policy in "
          "backend/ingest/licenses.py and re-run the ingest.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="ccmixter",
                    choices=["ccmixter", "openverse", "jamendo"])
    ap.add_argument("--query", default=None,
                    help="Search terms (required for openverse; tags elsewhere).")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--page", type=int, default=1, help="Openverse page number.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Search and licence-check only; download nothing.")
    ap.add_argument("--review", action="store_true",
                    help="Print the quarantine and exit.")
    ap.add_argument("--requeue", action="store_true",
                    help="Retry quarantined tracks the current licence policy "
                         "now accepts (re-checked against the source).")
    args = ap.parse_args()
    return review(args) if args.review else run(args)


if __name__ == "__main__":
    raise SystemExit(main())
