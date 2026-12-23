"""Client-side script for the self-contained HTML report.

Kept separate from ``html.py`` so the renderer stays below the pylint
module-length limit.
"""

from __future__ import annotations

from crc_checker.report.i18n import json_for_script, report_js_strings
from crc_checker.report.trends import RC_X0, RC_X1, RC_Y0, RC_Y1

_SCRIPT = r"""
var REPORT_I18N = __REPORT_I18N__;
function reportText(key, values) {
  let text = REPORT_I18N[key] || '';
  if (values) {
    Object.keys(values).forEach(function (name) {
      text = text.split('{' + name + '}').join(String(values[name]));
    });
  }
  return text;
}
var reportState = {
  page: 1,
  mode: 'all',
  channel: null,
  query: '',
  renderToken: 0,
  pageCache: new Map(),
};
function clearSearch() {
  const input = document.getElementById('searchInput');
  if (input) input.value = '';
  reportState.query = '';
}
function showAll() {
  clearSearch();
  reportState.mode = 'all';
  reportState.channel = null;
  applyFilters();
}
function showErrors() {
  clearSearch();
  reportState.mode = 'errors';
  reportState.channel = null;
  applyFilters();
}
function showChannel(ch) {
  clearSearch();
  reportState.mode = 'channel';
  reportState.channel = ch;
  applyFilters();
}
async function getReportPage(index) {
  if (reportState.pageCache.has(index)) {
    return reportState.pageCache.get(index);
  }
  if (typeof DecompressionStream === 'undefined') {
    throw new Error(reportText('js_decompress_unsupported'));
  }
  const b64 = window.REPORT_PAGES[index];
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  const stream = new Blob([bytes]).stream()
    .pipeThrough(new DecompressionStream('gzip'));
  const buf = await new Response(stream).arrayBuffer();
  const html = new TextDecoder('utf-8').decode(buf);
  reportState.pageCache.set(index, html);
  while (reportState.pageCache.size > 4) {
    const oldest = reportState.pageCache.keys().next().value;
    reportState.pageCache.delete(oldest);
  }
  return html;
}
function updatePageNav(page, total) {
  const cur = document.getElementById('pageCurrent');
  if (cur) cur.textContent = String(page);
  const totalEl = document.getElementById('pageTotal');
  if (totalEl) totalEl.textContent = String(total);
  const jump = document.getElementById('pageJump');
  if (jump) { jump.max = String(total); jump.value = String(page); }
  const first = document.getElementById('pageFirst');
  const prev = document.getElementById('pagePrev');
  const next = document.getElementById('pageNext');
  const last = document.getElementById('pageLast');
  if (first) first.disabled = page <= 1;
  if (prev) prev.disabled = page <= 1;
  if (next) next.disabled = page >= total;
  if (last) last.disabled = page >= total;
}
async function showReportPage(page, opts) {
  opts = opts || {};
  const meta = window.REPORT_META || {};
  const total = +meta.total || 1;
  let target = parseInt(page, 10);
  if (!Number.isFinite(target)) target = 1;
  target = Math.max(1, Math.min(total, target));
  const container = document.getElementById('frameContainer');
  const loading = document.getElementById('frameLoading');
  if (!container) return;
  const token = ++reportState.renderToken;
  reportState.page = target;
  updatePageNav(target, total);
  if (loading) {
    loading.style.display = '';
    loading.textContent = reportText('js_loading_page', { page: target });
  }
  try {
    let html = '';
    if (Array.isArray(window.REPORT_PAGES) && window.REPORT_PAGES.length) {
      html = await getReportPage(target - 1);
    }
    if (token !== reportState.renderToken) return;
    container.innerHTML = html;
    applyFilters();
    if (!opts.initial) {
      const anchor = document.getElementById('framesStart');
      if (anchor) anchor.scrollIntoView({ block: 'start' });
    }
  } catch (err) {
    if (token === reportState.renderToken) {
      container.innerHTML = '';
      const msg = document.createElement('div');
      msg.className = 'report-note';
      msg.textContent = reportText('js_decompress_failed') +
        (err && err.message ? err.message : err);
      container.appendChild(msg);
    }
  } finally {
    if (token === reportState.renderToken && loading) {
      loading.style.display = 'none';
    }
  }
}
function jumpReportPage() {
  const input = document.getElementById('pageJump');
  if (!input) return;
  const page = parseInt(input.value, 10);
  if (Number.isFinite(page)) showReportPage(page);
}
function renderCrossSearch(raw, q, shown) {
  const box = document.getElementById('searchSummary');
  if (!box) return;
  if (!q) {
    box.style.display = 'none';
    box.textContent = '';
    return;
  }
  box.style.display = '';
  box.textContent = '';
  const index = window.REPORT_INDEX || [];
  const hits = index.filter(m => {
    const hay = [m.id, m.name, m.dbc, m.signals || ''].join(' ').toLowerCase();
    return hay.includes(q);
  });
  const totalHits = hits.reduce((n, m) => n + (m.count || 0), 0);
  const pageCount = (window.REPORT_META && window.REPORT_META.total) || 1;
  const head = document.createElement('div');
  head.className = 'search-summary-head';
  head.textContent = hits.length
    ? reportText('js_search_head_match', {
        query: raw, shown: shown, pages: pageCount,
        messages: hits.length, frames: totalHits,
      })
    : reportText('js_search_head_none', { query: raw, shown: shown });
  box.appendChild(head);
  const maxRows = 60;
  hits.slice(0, maxRows).forEach(m => {
    const row = document.createElement('div');
    row.className = 'search-hit';
    const label = document.createElement('span');
    label.className = 'search-hit-label';
    label.textContent = 'CH' + m.channel + ' ' + m.id +
      (m.name ? ' (' + m.name + ')' : '') +
      reportText('js_search_hit_count', { count: m.count });
    row.appendChild(label);
    const pages = m.pages || [];
    if (pageCount > 1 && pages.length) {
      const limit = hits.length <= 4 ? pages.length : 6;
      const pagesWrap = document.createElement('span');
      pagesWrap.className = 'search-hit-pages';
      pages.slice(0, limit).forEach(n => {
        const a = document.createElement('a');
        a.href = '#';
        a.className = 'search-page-link' +
          ((reportState.page === n) ? ' cur' : '');
        a.textContent = String(n);
        a.title = reportText('js_page_link_title', { page: n });
        a.addEventListener('click', evt => {
          evt.preventDefault();
          showReportPage(n);
        });
        pagesWrap.appendChild(a);
      });
      if (pages.length > limit) {
        const more = document.createElement('span');
        more.className = 'search-page-more';
        more.textContent = reportText('js_more_pages', { pages: pages.length });
        pagesWrap.appendChild(more);
      }
      row.appendChild(pagesWrap);
    }
    box.appendChild(row);
  });
  if (hits.length > maxRows) {
    const more = document.createElement('div');
    more.className = 'search-more';
    more.textContent = reportText('js_more_hits', { count: hits.length - maxRows });
    box.appendChild(more);
  }
}
function applyFilters() {
  const query = reportState.query.trim();
  const q = query.toLowerCase();
  let shown = 0;
  document.querySelectorAll('#frameContainer .frame-section').forEach(el => {
    let show = true;
    if (reportState.mode === 'errors') {
      show = el.dataset.fail === '1';
    } else if (reportState.mode === 'channel') {
      show = el.dataset.channel == reportState.channel;
    } else if (reportState.mode === 'search' && q) {
      show = (el.dataset.search || '').includes(q);
    }
    el.style.display = show ? '' : 'none';
    if (show) shown += 1;
  });
  renderCrossSearch(query, q, shown);
  const active = reportState.mode === 'channel'
    ? 'ch' + reportState.channel : reportState.mode;
  updateBtns(active);
}
function searchFrames() {
  const input = document.getElementById('searchInput');
  reportState.query = input ? input.value : '';
  reportState.mode = reportState.query.trim() ? 'search' : 'all';
  applyFilters();
}
function loadFrameBody(section) {
  if (section._bodyLoaded) return;
  const src = section.querySelector('.frame-body-src');
  const body = section.querySelector('.frame-body');
  if (src && body) {
    body.innerHTML = src.textContent;
    src.remove();
  }
  section._bodyLoaded = true;
}
function expandAll() {
  const sections = Array.from(document.querySelectorAll('#frameContainer .frame-section'));
  // Lazy pages keep bodies inert until expanded; mount at most a screenful.
  const lazy = !!document.querySelector('.frame-body-src');
  const limit = lazy ? 50 : sections.length;
  sections.slice(0, limit).forEach(el => {
    loadFrameBody(el);
    el.classList.remove('collapsed');
    const header = el.querySelector('.frame-header');
    if (header) header.setAttribute('aria-expanded', 'true');
  });
}
function collapseAll() {
  document.querySelectorAll('#frameContainer .frame-section').forEach(el => {
    el.classList.add('collapsed');
    const header = el.querySelector('.frame-header');
    if (header) header.setAttribute('aria-expanded', 'false');
  });
}
function toggleFrame(header) {
  const section = header.parentElement;
  const expanding = section.classList.contains('collapsed');
  if (expanding) loadFrameBody(section);
  section.classList.toggle('collapsed');
  header.setAttribute('aria-expanded', String(!section.classList.contains('collapsed')));
}
function activateOnKey(evt) {
  if (evt.key === 'Enter' || evt.key === ' ') {
    evt.preventDefault();
    evt.currentTarget.click();
  }
}
function toggleRcCharts() {
  const body = document.getElementById('rcChartsBody');
  const btn = document.getElementById('rcChartsToggle');
  if (!body || !btn) return;
  const hidden = body.style.display === 'none';
  body.style.display = hidden ? '' : 'none';
  btn.textContent = reportText(hidden ? 'js_hide_trends' : 'js_show_trends');
  btn.setAttribute('aria-pressed', String(!hidden));
}
function toggleCleanRcCharts() {
  const body = document.getElementById('rcChartsBody');
  const btn = document.getElementById('rcCleanToggle');
  if (!body || !btn) return;
  const hidden = body.classList.toggle('hide-clean');
  const count = btn.dataset.cleanCount || '';
  btn.textContent = reportText(hidden ? 'js_show_clean' : 'js_hide_clean') +
    (count ? ' (' + count + ')' : '');
  btn.setAttribute('aria-pressed', String(!hidden));
}
function syncReportThemeButton() {
  const dark = document.documentElement.dataset.theme !== 'light';
  const btn = document.getElementById('reportThemeToggle');
  if (!btn) return;
  const label = reportText(dark ? 'js_theme_to_light' : 'js_theme_to_dark');
  btn.setAttribute('aria-label', label);
  btn.title = label;
  const text = document.getElementById('reportThemeLabel');
  if (text) text.textContent = reportText(dark ? 'js_theme_light' : 'js_theme_dark');
  const icon = document.getElementById('reportThemeIcon');
  if (icon) icon.textContent = dark ? '☀' : '☾';
}
function toggleReportTheme() {
  const root = document.documentElement;
  const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
  root.dataset.theme = next;
  try { localStorage.setItem('canvouch-theme', next); } catch (err) {}
  syncReportThemeButton();
}
function updateBtns(activeId) {
  document.querySelectorAll('.filter-bar button').forEach(b => {
    if (!b.dataset.filter) return;
    const active = b.dataset.filter === activeId;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });
}
const RC_X0 = __RC_X0__, RC_X1 = __RC_X1__, RC_Y0 = __RC_Y0__, RC_Y1 = __RC_Y1__;
function rcData(svg) {
  // Build once per chart on first hover — iterating SVGPointList and
  // querying dots on every pointermove is what makes hovering janky.
  if (svg._rcData) return svg._rcData;
  const poly = svg.querySelector('.rc-data');
  const pts = [];
  if (poly) {
    for (let i = 0; i < poly.points.length; i++) {
      pts.push(poly.points[i].x, poly.points[i].y);
    }
  }
  const dots = [];
  svg.querySelectorAll('.rc-err-dot').forEach(c => {
    dots.push({ x: +c.getAttribute('cx'), y: +c.getAttribute('cy'),
                cat: c.dataset.cat || '' });
  });
  svg._rcData = { pts, dots, out: svg.parentElement.querySelector('.rc-readout'),
                  cross: svg.querySelector('.rc-crosshair'),
                  t0: +svg.dataset.t0, span: +svg.dataset.tspan,
                  vmax: +svg.dataset.vmax, sig: svg.dataset.sig || '' };
  return svg._rcData;
}
function rcSampleIdx(pts, x) {
  // Step semantics: value at x is the latest sample at or before x.
  // Points are x-sorted: binary search over the flat [x0,y0,x1,y1,...] array
  let lo = 0, hi = pts.length / 2 - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (pts[mid * 2] <= x) lo = mid; else hi = mid - 1;
  }
  return lo;
}
function rcChartHover(svg, evt) {
  const d = rcData(svg);
  if (!d.pts.length) return;
  const rect = svg.getBoundingClientRect();
  if (!rect.width) return;
  const vx = (evt.clientX - rect.left) * (1000 / rect.width);
  const p = rcSampleIdx(d.pts, vx);
  const px = d.pts[p * 2], py = d.pts[p * 2 + 1];
  const t = d.t0 + (px - RC_X0) / (RC_X1 - RC_X0) * d.span;
  const v = Math.round(d.vmax * (RC_Y0 - py) / (RC_Y0 - RC_Y1));
  let cat = '', ed = 8;
  for (const c of d.dots) {
    const dist = Math.hypot(c.x - px, c.y - py);
    if (dist < ed) { ed = dist; cat = c.cat; }
  }
  if (d.out) {
    d.out.textContent = d.sig + ' · t=' + t.toFixed(4) + 's · value=' + v +
                        (cat ? ' · ' + cat : '');
    d.out.style.visibility = 'visible';
  }
  if (d.cross) {
    d.cross.setAttribute('x1', px);
    d.cross.setAttribute('x2', px);
    d.cross.style.visibility = 'visible';
  }
}
function rcChartLeave(svg) {
  const d = svg._rcData;
  if (d) {
    if (d.out) d.out.style.visibility = 'hidden';
    if (d.cross) d.cross.style.visibility = 'hidden';
  }
}
document.querySelectorAll('.rc-svg').forEach(svg => {
  let raf = 0;
  svg.addEventListener('pointermove', evt => {
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; rcChartHover(svg, evt); });
  });
  svg.addEventListener('pointerleave', () => {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    rcChartLeave(svg);
  });
});
(async function initReportPage() {
  syncReportThemeButton();
  const input = document.getElementById('searchInput');
  const q = new URLSearchParams(window.location.search).get('q');
  if (q && q.trim() && input) {
    input.value = q;
    reportState.query = q;
    reportState.mode = 'search';
  }
  if (Array.isArray(window.REPORT_PAGES) && window.REPORT_PAGES.length) {
    await showReportPage(1, { initial: true });
  } else {
    applyFilters();
  }
})();
"""


def report_script(language: str = "zh") -> str:
    """Return the localized report JavaScript with chart bounds substituted."""
    return (
        _SCRIPT
        .replace("__REPORT_I18N__", json_for_script(report_js_strings(language)))
        .replace("__RC_X0__", repr(RC_X0))
        .replace("__RC_X1__", repr(RC_X1))
        .replace("__RC_Y0__", repr(RC_Y0))
        .replace("__RC_Y1__", repr(RC_Y1))
    )
