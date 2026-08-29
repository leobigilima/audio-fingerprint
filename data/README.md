# `data/` — audio corpora and derived databases

Nothing in the two audio folders is committed. Both are excluded in
`.gitignore`, which was the repository's first commit, before any audio was
copied in — so there is no audio anywhere in this repository's history.

## `audio_original_13/` — validation only, never served

The 13 commercial tracks from the original EE 30025 class project. They exist
here for exactly one purpose: giving the MATLAB↔Python parity harness
(`validation/parity_check.py`) a corpus where MATLAB ground truth already
exists.

- **Not redistributable.** Copyrighted commercial recordings.
- **Never served.** Tagged `corpus='original_13'` in the database; the API only
  ever searches `corpus='expanded'`.
- **Not reproducible from this repo.** If you are not Leonardo, you cannot run
  the parity harness, and that is intended.

## `audio_expanded/` — the live demo corpus

Creative-Commons and public-domain tracks for the deployed demo. Populated by
the ingest pipeline (`backend/ingest/`), never by hand-copying files. The
`manifest.json` beside it records title, artist, source URL, licence,
attribution text, date added and checksum for every track — so the corpus can
be rebuilt from scratch and every track's provenance can be audited.

## Databases

`*.sqlite` files here hold only **derived** data: 30-bit integer hashes and
frame offsets. They contain no audio and cannot be inverted into audio, which
is why shipping them is fine while shipping the folders above is not.

| File | Contents |
|------|----------|
| `validation_13.sqlite` | Fingerprints of the original 13. Local-only. |
| `fingerprints.sqlite` | The demo database, built from `audio_expanded/`. |

## Why identification never returns audio

A successful `POST /identify` returns metadata only — title, artist, matched
offset, confidence. The `tracks.filename` column is deliberately excluded from
`TrackRecord` and `get_tracks()`, the structures that feed API responses; it is
reachable only through `database.get_track_files()`, which is documented as
offline-use-only. Leaking a path would have to be an explicit new call rather
than an accidental extra field.
