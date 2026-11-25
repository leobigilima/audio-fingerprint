"""
Licence identification and ingest policy.

WHY THIS IS A MODULE AND NOT AN `if "cc" in license_string` CHECK
------------------------------------------------------------------
"Creative Commons" is a family of licences with materially different terms, not
a single permission. A live sample from ccMixter and Openverse while building
this pipeline returned, in the first four results: CC BY 4.0, CC BY-NC 4.0,
CC BY-SA 3.0 and CC BY-NC-SA 3.0. Only one of those four is attribution-only.
Treating them as interchangeable is the exact mistake this module exists to
prevent.

POLICY
------
Auto-accept public-domain and attribution-only licences, plus CC BY-NC by
owner decision (2026-11-25, see below):

    CC0-1.0, Public Domain Mark, CC-BY, CC-BY-NC (any version)

Everything else -- NoDerivatives, ShareAlike, NC combined with SA or ND, the
ccMixter sampling licences, anything unrecognised, and anything where the source did not
state a licence at all -- is QUARANTINED for manual review. It is written to
the quarantine file with the reason, and it is not downloaded, not fingerprinted
and not added to the database.

That is deliberately more conservative than it strictly needs to be, and the
reason is worth stating rather than burying:

    This project stores 30-bit hashes derived from audio and never redistributes
    the audio itself. A reasonable argument exists that a non-invertible
    fingerprint is not a "derivative work" or a "distribution" at all, in which
    case ND and NC terms would not be implicated by anything this app does.

    That is a legal judgement, and it is not one this pipeline makes on its
    own. Quarantining routes the decision to a human with the licence, the
    reasoning and the source URL in front of them. If the owner decides ND or
    NC is fine for this use case, moving a track from quarantine to the corpus
    is a one-line policy change -- an informed decision instead of a silent
    default.

    That decision has been made once, for plain CC BY-NC: this is a
    non-commercial portfolio demo that never redistributes audio, and BY-NC
    asks nothing beyond attribution for non-commercial use, which /identify
    already displays. NC-SA and NC-ND stay in review -- they add the
    ShareAlike / NoDerivatives questions on top, which were not part of that
    call. If this project ever becomes commercial, BY-NC tracks must come out:
    they are recorded with their licence in the manifest, so that is a filter,
    not an archaeology project.

Nothing here is legal advice, and the licence facts below are the licences'
own published terms, not an interpretation of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class Policy(StrEnum):
    AUTO_ACCEPT = "auto_accept"   # public domain or attribution-only
    REVIEW = "review"             # needs a human decision
    REJECT = "reject"             # actively disallowed for this project


@dataclass(frozen=True)
class License:
    id: str                       # SPDX-style identifier where one exists
    name: str
    url: str
    requires_attribution: bool
    allows_commercial: bool
    allows_derivatives: bool
    share_alike: bool
    policy: Policy
    note: str = ""


# Canonical licence table. Facts are the licences' own published terms.
# Version-independent entries; the concrete version is carried alongside on the
# candidate, because attribution text should cite the exact version used.
_LICENSES: dict[str, License] = {
    "cc0": License(
        "CC0-1.0", "CC0 1.0 Universal (Public Domain Dedication)",
        "https://creativecommons.org/publicdomain/zero/1.0/",
        requires_attribution=False, allows_commercial=True,
        allows_derivatives=True, share_alike=False, policy=Policy.AUTO_ACCEPT,
        note="Rights waived. Crediting is courtesy, not a requirement -- this "
             "pipeline records and displays credit anyway.",
    ),
    "pdm": License(
        "PDM-1.0", "Public Domain Mark 1.0",
        "https://creativecommons.org/publicdomain/mark/1.0/",
        requires_attribution=False, allows_commercial=True,
        allows_derivatives=True, share_alike=False, policy=Policy.AUTO_ACCEPT,
        note="Marks a work already free of known copyright.",
    ),
    "by": License(
        "CC-BY", "Creative Commons Attribution",
        "https://creativecommons.org/licenses/by/4.0/",
        requires_attribution=True, allows_commercial=True,
        allows_derivatives=True, share_alike=False, policy=Policy.AUTO_ACCEPT,
        note="Attribution-only. The credit must actually be displayed, which "
             "is why /identify returns attribution on every match.",
    ),
    "by-sa": License(
        "CC-BY-SA", "Creative Commons Attribution-ShareAlike",
        "https://creativecommons.org/licenses/by-sa/4.0/",
        requires_attribution=True, allows_commercial=True,
        allows_derivatives=True, share_alike=True, policy=Policy.REVIEW,
        note="ShareAlike: adaptations must carry the same licence. Whether a "
             "hash database is an adaptation is the open question -- see the "
             "module docstring.",
    ),
    "by-nc": License(
        "CC-BY-NC", "Creative Commons Attribution-NonCommercial",
        "https://creativecommons.org/licenses/by-nc/4.0/",
        requires_attribution=True, allows_commercial=False,
        allows_derivatives=True, share_alike=False, policy=Policy.AUTO_ACCEPT,
        note="NonCommercial. Accepted by owner decision for this "
             "non-commercial demo -- see the module docstring. Must be removed "
             "if the project is ever used commercially.",
    ),
    "by-nd": License(
        "CC-BY-ND", "Creative Commons Attribution-NoDerivatives",
        "https://creativecommons.org/licenses/by-nd/4.0/",
        requires_attribution=True, allows_commercial=True,
        allows_derivatives=False, share_alike=False, policy=Policy.REVIEW,
        note="NoDerivatives. Same open question as ShareAlike.",
    ),
    "by-nc-sa": License(
        "CC-BY-NC-SA", "Creative Commons Attribution-NonCommercial-ShareAlike",
        "https://creativecommons.org/licenses/by-nc-sa/4.0/",
        requires_attribution=True, allows_commercial=False,
        allows_derivatives=True, share_alike=True, policy=Policy.REVIEW,
    ),
    "by-nc-nd": License(
        "CC-BY-NC-ND", "Creative Commons Attribution-NonCommercial-NoDerivatives",
        "https://creativecommons.org/licenses/by-nc-nd/4.0/",
        requires_attribution=True, allows_commercial=False,
        allows_derivatives=False, share_alike=False, policy=Policy.REVIEW,
    ),
    "sampling+": License(
        "CC-Sampling-Plus", "Creative Commons Sampling Plus",
        "https://creativecommons.org/licenses/sampling+/1.0/",
        requires_attribution=True, allows_commercial=True,
        allows_derivatives=True, share_alike=False, policy=Policy.REVIEW,
        note="Retired CC licence still present on older ccMixter uploads.",
    ),
    "nc-sampling+": License(
        "CC-NC-Sampling-Plus", "Creative Commons NonCommercial Sampling Plus",
        "https://creativecommons.org/licenses/nc-sampling+/1.0/",
        requires_attribution=True, allows_commercial=False,
        allows_derivatives=True, share_alike=False, policy=Policy.REVIEW,
        note="Retired CC licence still present on older ccMixter uploads.",
    ),
}

UNKNOWN = License(
    "UNKNOWN", "Unrecognised or unstated licence", "",
    requires_attribution=True, allows_commercial=False,
    allows_derivatives=False, share_alike=False, policy=Policy.REVIEW,
    note="The source did not state a licence this pipeline recognises. Never "
         "auto-accepted: an unknown licence is not a permissive one.",
)

# Matches the code segment of a canonical creativecommons.org licence URL, which
# is the authoritative machine-readable form. Preferred over the human-readable
# licence NAME, which varies by source ("Attribution 4.0", "CC BY", "by").
_URL_RE = re.compile(
    r"creativecommons\.org/(?:licenses|publicdomain)/([a-z0-9\-+]+)/?"
    r"(?:(\d+\.\d+)/?)?",
    re.I,
)


def identify(
    license_url: str | None = None,
    license_code: str | None = None,
    license_name: str | None = None,
) -> tuple[License, str | None]:
    """
    Resolve a licence from whatever the source provided.

    Returns (License, version_string_or_None).

    Resolution order is by trustworthiness of the signal:
      1. the canonical CC URL      -- machine-readable, unambiguous
      2. an explicit licence code  -- e.g. Openverse's "by-nc-sa"
      3. the human-readable name   -- last resort, matched conservatively

    Anything that does not resolve returns UNKNOWN, which is REVIEW policy.
    Guessing here would defeat the point of the module.
    """
    version: str | None = None

    if license_url:
        m = _URL_RE.search(license_url)
        if m:
            code, version = m.group(1).lower(), m.group(2)
            if code == "zero":
                return _LICENSES["cc0"], version or "1.0"
            if code == "mark":
                return _LICENSES["pdm"], version or "1.0"
            if code in _LICENSES:
                return _LICENSES[code], version

    if license_code:
        code = license_code.strip().lower().replace("cc-", "").replace("cc ", "")
        if code in ("zero", "cc0"):
            return _LICENSES["cc0"], version
        if code in ("pdm", "mark"):
            return _LICENSES["pdm"], version
        if code in _LICENSES:
            return _LICENSES[code], version

    if license_name:
        n = license_name.strip().lower()
        if "public domain" in n or "cc0" in n:
            return _LICENSES["cc0"], version
        # Build the code from the modifiers actually named, rather than
        # substring-matching "attribution" and hoping.
        if "attribution" in n:
            parts = ["by"]
            if "noncommercial" in n or "non-commercial" in n:
                parts.append("nc")
            if "noderiv" in n or "no deriv" in n:
                parts.append("nd")
            if "sharealike" in n or "share alike" in n:
                parts.append("sa")
            code = "-".join(parts)
            if code in _LICENSES:
                vm = re.search(r"(\d+\.\d+)", license_name)
                return _LICENSES[code], vm.group(1) if vm else None

    return UNKNOWN, None


def url_for_version(lic: License, version: str | None) -> str:
    """
    The deed URL for the SPECIFIC version of a licence.

    ``License.url`` carries the current (4.0) deed as a canonical identifier,
    but a track licensed under CC BY 3.0 is governed by the 3.0 terms, and
    crediting it with a 4.0 link misstates the licence it was released under.
    Since the CC URL scheme is versioned, the correct link is derivable.
    """
    if not lic.url or not version:
        return lic.url
    import re as _re
    return _re.sub(r"/\d+\.\d+/?$", f"/{version}/", lic.url)


def attribution_text(
    title: str, creator: str, lic: License, version: str | None,
    source_url: str | None = None,
) -> str:
    """
    Build a TASL-style credit line (Title, Author, Source, Licence).

    TASL is Creative Commons' own recommended attribution form. Generated once
    at ingest and stored in the manifest so the credit displayed by the app is
    the same string that was reviewed, rather than something reassembled at
    render time.
    """
    label = f"{lic.name}{' ' + version if version else ''}"
    url = url_for_version(lic, version)
    parts = [f'"{title}" by {creator}']
    if source_url:
        parts.append(f"({source_url})")
    parts.append(f"licensed under {label}")
    if url:
        parts.append(f"[{url}]")
    return " ".join(parts)
