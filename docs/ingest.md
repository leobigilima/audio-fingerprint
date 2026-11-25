# Dataset ingest pipeline

How `data/audio_expanded/` gets built, and why it is a pipeline rather than a
folder someone dragged files into.

```
search  ──▶  LICENCE GATE  ──▶  download  ──▶  validate  ──▶  record
             │                                 │
             ├─▶ quarantine                    ├─▶ rejected (logged)
             │   (human decision owed)         │
             ▼                                 ▼
        manifest.json                    ingest-<ts>.jsonl
```

Every stage writes to the run log, including the stages that refuse things. An
ingest run's output is as much *what it declined and why* as what it kept.

## Results of the runs that built the current corpus

| | |
|---|---|
| | First runs (2026-08-29) | After BY-NC requeue (2026-11-25) |
|---|---|---|
| Tracks in corpus | **113** (104 ccMixter, 9 Openverse) | **393** (383 ccMixter, 10 Openverse) |
| Total audio | 7.76 h, mean 4.1 min/track | 25.6 h, mean 3.9 min/track |
| Fingerprints | 1,217,436 hashes (788,020 unique) | 3,999,308 hashes (1,917,095 unique) |
| Licences in corpus | CC-BY only — 85 × 4.0, 22 × 3.0, 6 × 2.5 | + CC-BY-NC — 228 × 4.0, 48 × 3.0, 4 × 2.5 |
| **Quarantined for review** | **343** | **63** (see below) |
| Rejected by validation | 11 | 28 |

The requeue looked up 302 BY-NC tracks: 280 were accepted and 17 rejected by
validation (15 too short, 1 too long, 1 duplicate). The other 5 did not come
back from the source and remain quarantined. The 17 validation rejects also
stay in the quarantine, so a later `--requeue` will look them up again and
reject them again. The other 41 are NC-SA, NC-ND, the sampling licences and one
BY-SA, all still awaiting a decision.

The headline number of the first runs is the quarantine. **343 of the 456 licence-checked
candidates — 75% — were not attribution-only**, and would have been silently
swept into the corpus by any check of the form `if "creative commons" in
license`. The breakdown:

| Licence | Count | Why it is not auto-accepted |
|---------|------:|------------------------------|
| CC BY-NC | 302 | NonCommercial |
| CC BY-NC-SA | 27 | NonCommercial + ShareAlike |
| CC NC-Sampling+ | 8 | Retired CC licence, NonCommercial |
| CC BY-NC-ND | 4 | NonCommercial + NoDerivatives |
| CC BY-SA | 1 | ShareAlike |
| CC Sampling+ | 1 | Retired CC licence |

Even *within* the accepted CC-BY tracks, three different licence versions
appear (4.0, 3.0, 2.5). Attribution links the version-specific deed, because a
track released under 3.0 is governed by 3.0 terms and crediting it with a 4.0
link misstates its licence.

## Design decisions

### The licence gate runs before the download

A track whose licence needs review is never fetched. It is quarantined from its
search metadata alone.

This ordering is the whole safety property. If the download came first, there
would be a window in which unreviewed audio sat in a working directory waiting
to be cleaned up — and a standing temptation to use it because it is already
there. Ordering the stages this way means the only audio that ever reaches disk
is audio already cleared for the corpus.

### Quarantine is an output, not an error list

`--review` prints the quarantine grouped by licence, with the source URL for
each track. These are decisions the pipeline is *not authorised to make*, not
failures.

The honest position, stated in `backend/ingest/licenses.py`: this project stores
non-invertible 30-bit hashes and never redistributes audio, so there is a real
argument that NC and ND terms are not implicated by anything it does. That is a
legal judgement. The pipeline routes it to a human with the licence, the
reasoning and the link in front of them instead of deciding quietly. Changing
the policy for a whole licence class is a one-line edit — an informed decision
rather than a silent default.

### The first policy decision: plain CC BY-NC is accepted (2026-11-25)

The quarantine did its job: it put 343 decisions in front of a human, and the
human made one. Plain **CC BY-NC** is now auto-accepted. This is a
non-commercial portfolio demo that stores non-invertible hashes and never
serves audio, and BY-NC asks nothing beyond attribution for non-commercial use,
which every match already displays.

The decision was deliberately narrow. NC-SA, NC-ND, SA, ND and the sampling
licences stay in review: they add ShareAlike or NoDerivatives questions that
were not part of the call.

Applying it used `--requeue`, which takes every quarantined track the new
policy would accept and **looks it up again by source ID** instead of trusting
the months-old record. The track then goes through the normal licence gate,
download and validation path on the licence the source reports today. Accepted
tracks leave the quarantine. If the project ever becomes commercial, the BY-NC
tracks must come out; each one's licence is recorded in the manifest, so that
is a filter.

```bash
python -m backend.ingest.fetch --requeue
```

### Duplicate detection uses the fingerprinter itself

Two checks, because they catch different things:

1. **Checksum** — catches a byte-identical re-download. Cheap, and nearly
   useless on its own.
2. **Fingerprint overlap** — catches the *same recording* arriving as a
   different file: different bitrate, different catalogue's copy, a remaster, a
   mirror under a new title. All have different checksums and identical music.

Check 2 reuses `matcher.score_alignments`, so a duplicate must share hashes **at
one consistent time offset**, not merely share hashes. That distinction is what
keeps two different tracks that happen to use the same drum loop from being
called duplicates — the shared loop produces collisions scattered across many
offsets, not a spike at one.

Letting a duplicate in is not cosmetic: two entries then compete for every
query, splitting the alignment score between them and making both look
uncertain.

### The manifest is JSON; the fingerprint database is SQLite

Different jobs. `manifest.json` exists to be **read by a human and reviewed in
version control** — a licence change to the corpus shows up as a diff. Nobody
reviews a diff of a binary. The fingerprint database is machine-read on the hot
path and never eyeballed, so it is SQLite.

The audio is git-ignored, so the manifest is not a description of the corpus —
it *is* the corpus record, and the only thing that makes it reproducible on
another machine.

### Validation order is cheapest-first

`decodable → duration → decode fully → not silent → fingerprint → duplicate`.
An obviously bad file is rejected before anything expensive touches it. The
fingerprint computed for the duplicate check is handed back to the caller so
the audio is never processed twice.

All 11 rejections in the runs so far were `too_short` — ccMixter radio idents
and loop fragments of 2–26 s, below the 30 s floor.

## Two API quirks worth recording

Both cost real debugging time and are documented in the source at the point
they matter.

**ccMixter mirrors its entire JSON response into an `X-JSON:` HTTP header.** For
a 25-result query that is a 90 KB header line. Python's `http.client` caps a
header line at 64 KB and raises `LineTooLong`, so *every* ccMixter request fails
under `urllib` while `curl` succeeds — which is why the HTTP layer is `httpx`.
The header scales with result *content*, not just count, so a page size that
works at offset 0 still overflows at offset 80. The adapter therefore halves its
page size on overflow and retries, rather than using a fixed size that cannot be
chosen safely in advance.

**ccMixter also serves 403 on direct content links without a `Referer`.** This
is ordinary hotlink protection, not a block on non-browser clients: the honest
`audio-fingerprint-portfolio/0.1` User-Agent works fine once a Referer is
present. The adapter sends the track's own ccMixter page — exactly what a
browser sends when a visitor clicks the download link. No User-Agent spoofing is
involved, and none is needed.

**Openverse rejects anonymous requests with `page_size > 20`, reporting it as
`401 Unauthorized`** rather than a 400. That reads like an auth problem and is
not one. The adapter caps and paginates.

## Running it

```bash
python -m backend.ingest.fetch --dry-run --source ccmixter --limit 40
```

```bash
python -m backend.ingest.fetch --source ccmixter --limit 200 --offset 0
```

```bash
python -m backend.ingest.fetch --source openverse --query "instrumental" --limit 40
```

```bash
python -m backend.ingest.fetch --review
```

Re-running is safe and cheap: a track already in the manifest is skipped on its
source ID before any network call for its audio.

Jamendo has an adapter but is not in the default set — it needs a registered
`JAMENDO_CLIENT_ID`, and without one it returns HTTP 200 with an error in the
body, which is exactly the kind of soft failure that silently yields an empty
corpus. The adapter raises instead. Most Jamendo content is reachable through
Openverse anyway, keylessly.

After ingest, rebuild:

```bash
python -m backend.build_db --audio data/audio_expanded --db data/fingerprints.sqlite
```
