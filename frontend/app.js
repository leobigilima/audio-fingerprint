/*
 * UI wiring: tabs, recording, upload, results, catalogue.
 *
 * No framework and no build step -- three files a browser can open directly.
 * The interactions here are a tab switch and one fetch; a framework would be
 * more machinery than the problem has.
 */

import { recordClip, requestMic, toMono8k, encodeWav, peakLevel, TARGET_FS }
  from './audio.js';

// Same-origin by default so a deployed build needs no edit; falls back to the
// local API when the page is opened from a static dev server on another port.
const API = window.location.port === '8000' || window.location.protocol === 'file:'
  ? 'http://127.0.0.1:8000'
  : (window.API_BASE || 'http://127.0.0.1:8000');

const $ = (id) => document.getElementById(id);
const statusEl = $('status');
const bar = $('bar');
const resultEl = $('result');

// --- tabs -----------------------------------------------------------------
document.querySelectorAll('nav button').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('nav button').forEach((b) =>
      b.setAttribute('aria-selected', String(b === btn)));
    document.querySelectorAll('.tab').forEach((s) =>
      s.hidden = s.id !== `tab-${btn.dataset.tab}`);
    if (btn.dataset.tab === 'catalogue') loadCatalogue();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
});

function setStatus(msg, isError = false) {
  statusEl.textContent = msg;
  statusEl.classList.toggle('err', isError);
}

// --- recording ------------------------------------------------------------
let micStream = null;
let busy = false;

$('record').addEventListener('click', async () => {
  if (busy) return;
  busy = true;
  $('record').disabled = true;
  resultEl.classList.add('hidden');

  try {
    if (!micStream) {
      setStatus('Requesting microphone…');
      micStream = await requestMic();
    }
    const seconds = Number($('duration').value);
    setStatus(`Listening… ${seconds}s`);

    const wav = await recordClip(micStream, seconds, (frac, elapsed) => {
      bar.style.width = `${frac * 100}%`;
      setStatus(`Listening… ${(seconds - elapsed).toFixed(1)}s left`);
    });

    bar.style.width = '100%';
    setStatus('Identifying…');
    await identify(wav);
  } catch (err) {
    // A denied permission is by far the most common failure and deserves a
    // better message than the browser's raw exception text.
    const denied = err?.name === 'NotAllowedError' || err?.name === 'SecurityError';
    setStatus(denied
      ? 'Microphone permission denied. You can upload a clip instead.'
      : `Recording failed: ${err.message}`, true);
  } finally {
    bar.style.width = '0';
    $('record').disabled = false;
    busy = false;
  }
});

// --- upload ---------------------------------------------------------------
$('pick').addEventListener('click', () => $('file').click());

$('file').addEventListener('change', async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  resultEl.classList.add('hidden');
  try {
    setStatus(`Decoding ${file.name}…`);
    // Re-encode rather than uploading the file as-is: the server decodes with
    // libsndfile, which cannot read WebM/Opus, and an arbitrary user file may
    // be anything. Converting here means one supported format reaches the API.
    const samples = await toMono8k(file);
    if (peakLevel(samples) < 1e-4) {
      setStatus('That clip is silent.', true);
      return;
    }
    setStatus('Identifying…');
    await identify(encodeWav(samples));
  } catch (err) {
    setStatus(`Could not read that file: ${err.message}`, true);
  } finally {
    e.target.value = '';
  }
});

// --- identify -------------------------------------------------------------
async function identify(wavBlob) {
  const form = new FormData();
  form.append('file', wavBlob, 'clip.wav');

  let res;
  try {
    res = await fetch(`${API}/identify`, { method: 'POST', body: form });
  } catch {
    setStatus(`Could not reach the API at ${API}. Is the backend running?`, true);
    return;
  }

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    setStatus(data?.detail || `Server error ${res.status}`, true);
    return;
  }
  setStatus('Done.');
  renderResult(data);
}

function renderResult(d) {
  resultEl.classList.remove('hidden');
  const stats = (extra = []) => `
    <div class="stats">
      ${extra.map(([k, v]) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('')}
      <div class="stat"><div class="k">Query hashes</div><div class="v">${d.query_hashes}</div></div>
      <div class="stat"><div class="k">Search time</div><div class="v">${d.elapsed_ms} ms</div></div>
    </div>`;

  if (!d.matched) {
    resultEl.innerHTML = `
      <div class="nomatch">
        <span class="hds-icon hds-icon--cross-circle-fill hds-icon--size-xs" style="color:var(--color-error);vertical-align:-4px;margin-right:6px" aria-hidden="true"></span>
        No match
      </div>
      <p class="muted small">
        Nothing scored above the threshold of ${d.threshold}.
        ${d.query_hashes < 50
          ? 'The clip produced very few fingerprints — it may be too quiet or too short.'
          : 'The track may not be in the catalogue, or the recording was too noisy.'}
      </p>
      ${stats()}
      ${d.runners_up?.length ? `
        <p class="small muted">Closest, still below threshold:</p>
        <div class="hds-table-container"><table class="hds-table hds-table--light">
        <thead><tr class="hds-table__header-row"><th>Track</th><th class="num">Score</th></tr></thead>
        <tbody class="hds-table__content">
        ${d.runners_up.map((r) => `<tr><td>${esc(r.title)} — <span class="muted">${esc(r.artist)}</span></td><td class="num">${r.score}</td></tr>`).join('')}
        </tbody></table></div>` : ''}`;
    return;
  }

  const a = d.attribution || {};
  resultEl.innerHTML = `
    <div class="title-line">
      <span class="hds-icon hds-icon--check-circle-fill hds-icon--size-xs" style="color:var(--color-success);vertical-align:-3px;margin-right:6px" aria-hidden="true"></span>
      ${esc(d.title)}
    </div>
    <div class="artist-line">${esc(d.artist)}</div>
    ${stats([
      ['Match at', `${fmtTime(d.offset_s)}`],
      ['Score', d.score],
      ['Confidence', `${Math.round(d.confidence * 100)}%`],
    ])}
    ${a.attribution ? `<div class="attrib">${esc(a.attribution)}${
      a.license_url ? ` <a class="hds-link hds-link--small" href="${esc(a.license_url)}" target="_blank" rel="noopener">licence</a>` : ''}</div>` : ''}
    <p class="small">
      ${a.source_url ? `<a class="hds-link hds-link--small hds-icon--link-external hds-icon-end--link-external" href="${esc(a.source_url)}" target="_blank" rel="noopener">Original source</a> · ` : ''}
      ${d.search_url ? `<a class="hds-link hds-link--small hds-icon--link-external hds-icon-end--link-external" href="${esc(d.search_url)}" target="_blank" rel="noopener">Search the web for this track</a>` : ''}
    </p>
    <p class="small muted">
      Matched ${fmtTime(d.offset_s)} into the track. This app returns metadata
      only and never serves audio.
    </p>`;
}

// --- catalogue ------------------------------------------------------------
let catalogueLoaded = false;
async function loadCatalogue() {
  if (catalogueLoaded) return;
  const el = $('catalogue');
  try {
    const res = await fetch(`${API}/tracks`);
    const tracks = await res.json();
    catalogueLoaded = true;
    el.innerHTML = `
      <p class="small muted">${tracks.length} tracks · all Creative Commons Attribution</p>
      <div class="hds-table-container">
      <table class="hds-table hds-table--light">
        <thead><tr class="hds-table__header-row"><th>Title</th><th>Artist</th><th class="num">Length</th><th>Licence</th><th class="num">Hashes</th></tr></thead>
        <tbody class="hds-table__content">${tracks.map((t) => `
          <tr>
            <td>${t.source_url ? `<a class="hds-link hds-link--small hds-icon--link-external hds-icon-end--link-external" href="${esc(t.source_url)}" target="_blank" rel="noopener">${esc(t.title)}</a>` : esc(t.title)}</td>
            <td class="muted">${esc(t.artist)}</td>
            <td class="num">${fmtTime(t.duration_s)}</td>
            <td class="small">${t.license_url ? `<a class="hds-link hds-link--small" href="${esc(t.license_url)}" target="_blank" rel="noopener">${esc(t.license || '')}</a>` : esc(t.license || '—')}</td>
            <td class="num">${(t.n_hashes || 0).toLocaleString()}</td>
          </tr>`).join('')}
        </tbody>
      </table>
      </div>`;
  } catch {
    el.innerHTML = `<p class="muted">Could not reach the API at ${esc(API)}.</p>`;
  }
}

// --- helpers --------------------------------------------------------------
function fmtTime(s) {
  if (s == null) return '—';
  // Round, not floor. The matched offset is accurate to well under a second,
  // so flooring 49.9 to 0:49 understates a result that is actually correct.
  const total = Math.round(s);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

/* Track titles and artist names come from third-party catalogues -- they are
   untrusted strings and go into innerHTML, so they are escaped here rather
   than trusted to be well-behaved. */
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
