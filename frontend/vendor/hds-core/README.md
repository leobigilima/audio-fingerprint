# Vendored: hds-core

Source: [`hds-core`](https://www.npmjs.com/package/hds-core) v6.0.5 on npm,
part of the [Helsinki Design System](https://hds.hel.fi) (City of Helsinki).
License: MIT (see `LICENSE`, copied unmodified from the package).

Vendored rather than loaded from a CDN so the frontend keeps working offline
and the exact version in use is pinned and auditable, consistent with how
`matlab_reference/` is handled elsewhere in this project.

## What's here

| File | From the package | Contents |
|---|---|---|
| `base.css` | `lib/base.css` | Design tokens (`:root` custom properties): colors, spacing, typography scale, breakpoints. Unmodified. |
| `components.css` | `lib/components/all.css` | All core components (button, card, table, tag, koros, link, etc.). Unmodified. |
| `fonts.css` | `lib/fonts/fonts.css` | The `@font-face` for HelsinkiGroteskPro. References Helsinki's own CDN for the font binary (not redistributed in the npm package); falls back to Arial if that CDN is unreachable. |
| `icons.css` | `lib/icons/*.css`, concatenated | Only the icons this project actually uses: `microphone`, `upload-cloud`, `link-external`, `check-circle-fill`, `cross-circle-fill`, `angle-down`. The full icon set is ~400 files; pulling only what's referenced keeps this vendor directory small and its contents traceable to actual usage in `index.html`/`app.js`. |

## Not vendored

- The React component package (`hds-react`) — this frontend is deliberately
  framework-free, so only the CSS layer applies.
- The rest of the icon set — add more the same way if a new one is used:
  `cp lib/icons/<name>.css` from a fresh `hds-core` tarball and append.

## Attribution note

This project uses the Helsinki Design System's open-source styling under its
MIT license. It is an independent portfolio project and is **not** affiliated
with, endorsed by, or produced by the City of Helsinki.
