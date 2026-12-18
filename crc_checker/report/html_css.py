"""Stylesheet for the self-contained HTML report.

Kept separate from ``html.py`` so the renderer stays below the pylint
module-length limit. The palette matches the web UI: deep navy surfaces,
blue accent, green/red verdict accents.
"""

from __future__ import annotations


CSS = """
  :root { color-scheme: dark;
          --bg: #0b0e15; --surface: #121824; --surface-2: #171f2e;
          --surface-3: #1d2739; --border: #24304a; --border-soft: #1c2639;
          --text: #e6ebf5; --text-soft: #c3cde0; --muted: #8b98ad;
          --accent: #4f8ff7; --accent-soft: rgba(79, 143, 247, 0.14);
          --success: #34d399; --danger: #f87171; --warning: #fbbf24;
          --radius: 12px;
          --mono: 'SF Mono', 'Consolas', 'Courier New', 'Microsoft YaHei', monospace; }
  * { box-sizing: border-box; margin: 0; padding: 0;
      scrollbar-color: #33415e transparent; scrollbar-width: thin; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI',
           'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif;
         line-height: 1.5; -webkit-font-smoothing: antialiased;
         margin: 20px; background: var(--bg); color: var(--text); }
  ::selection { background: rgba(79, 143, 247, 0.32); }
  .container { max-width: 1600px; margin: 0 auto; }
  h1 { color: var(--text); margin-bottom: 16px; font-size: 22px;
       letter-spacing: 0.01em; }
  .info-bar { background: var(--surface); border: 1px solid var(--border);
              border-radius: var(--radius); padding: 10px 20px;
              margin-bottom: 16px; font-size: 12px; color: var(--muted);
              overflow-wrap: anywhere; }
  .summary-cards { display: flex; gap: 12px; margin-bottom: 20px; flex-wrap: wrap; }
  .coverage { background: var(--surface); border: 1px solid var(--border);
              border-radius: var(--radius); padding: 14px 18px;
              margin-bottom: 20px; }
  .coverage h2 { font-size: 15px; margin: 0 0 10px; color: var(--text); }
  .coverage-table-wrap { overflow-x: auto; }
  .coverage table { border-collapse: collapse; width: 100%; min-width: 640px;
                    font-size: 13px; }
  .coverage th, .coverage td { text-align: left; padding: 8px 10px;
                               border-bottom: 1px solid var(--border-soft);
                               white-space: nowrap; vertical-align: top; }
  .coverage th { color: var(--muted); font-weight: 600; font-size: 12px;
                 letter-spacing: 0.03em; background: rgba(255, 255, 255, 0.03); }
  .coverage td { font-variant-numeric: tabular-nums; color: var(--text-soft); }
  .coverage td.col-unverified { white-space: normal; overflow-wrap: anywhere;
                                min-width: 180px; color: var(--muted);
                                font-size: 12px; line-height: 1.65;
                                font-family: var(--mono); }
  .coverage-warnings { margin-top: 10px; padding-top: 8px;
                       border-top: 1px solid var(--border-soft);
                       color: var(--warning); font-size: 12px;
                       display: flex; flex-direction: column; gap: 4px; }
  .card { background: var(--surface); border: 1px solid var(--border);
          border-radius: var(--radius); padding: 12px 20px; min-width: 130px;
          text-align: center; }
  .card .label { font-size: 11px; color: var(--muted);
                 text-transform: uppercase; letter-spacing: 0.5px; }
  .card .value { font-size: 26px; font-weight: bold; margin-top: 2px;
                 font-variant-numeric: tabular-nums; }
  .card.fail { border-color: rgba(248, 113, 113, 0.32); }
  .card.fail .value { color: var(--danger); }
  .card.pass { border-color: rgba(52, 211, 153, 0.28); }
  .card.pass .value { color: var(--success); }
  .verdict-banner { display: flex; align-items: baseline; gap: 14px;
                    padding: 10px 16px; border-radius: 10px; margin-bottom: 16px;
                    font-weight: bold; letter-spacing: .04em; }
  .verdict-banner.pass { background: rgba(52, 211, 153, 0.12);
                         color: var(--success);
                         border-left: 4px solid var(--success); }
  .verdict-banner.fail { background: rgba(248, 113, 113, 0.13);
                         color: var(--danger);
                         border-left: 4px solid var(--danger); }
  .verdict-banner.empty { background: rgba(251, 191, 36, 0.13);
                          color: var(--warning);
                          border-left: 4px solid var(--warning); }
  .verdict-banner .detail { font-weight: normal; letter-spacing: 0;
                            color: var(--text-soft); font-size: 13px; }

  .frame-section { background: var(--surface); border: 1px solid var(--border);
                   border-radius: var(--radius); margin-bottom: 12px;
                   overflow: hidden; }
  .frame-section.collapsed { content-visibility: auto;
                             contain-intrinsic-size: auto 46px; }
  .frame-header { display: flex; align-items: center; padding: 10px 16px;
                  background: linear-gradient(90deg, #1b2740, #162033 65%);
                  cursor: pointer; user-select: none; gap: 12px;
                  border-bottom: 1px solid var(--border-soft);
                  transition: background .15s ease; }
  .frame-header:hover { background: linear-gradient(90deg, #21304f, #19253c 65%); }
  .frame-header .id { font-weight: bold; font-size: 15px;
                      font-family: var(--mono); min-width: 52px;
                      color: var(--text); }
  .frame-header .name { font-weight: bold; font-size: 15px; color: var(--text);
                        font-family: var(--mono); }
  .frame-header .ts { color: var(--muted); font-size: 12px; font-family: var(--mono); }
  .frame-header .stats { margin-left: auto; font-size: 12px; display: flex;
                         gap: 8px; flex-wrap: wrap; }
  .frame-header .stats .ok { color: var(--success); }
  .frame-header .stats .err { color: var(--danger); font-weight: 600; }
  .frame-header .arrow { transition: transform .2s; font-size: 12px;
                         color: var(--muted); }
  .frame-section.collapsed .frame-body { display: none; }
  .frame-section.collapsed .arrow { transform: rotate(-90deg); }
  .frame-body { padding: 12px 16px; }

  .channel-tag { display: inline-block; padding: 1px 8px; border-radius: 999px;
                 font-size: 11px; font-weight: bold; font-family: var(--mono); }
  .channel-0 { background: rgba(79, 143, 247, 0.18); color: #7fb1ff; }
  .channel-1 { background: rgba(52, 211, 153, 0.16); color: #6ee7b7; }
  .channel-2 { background: rgba(251, 191, 36, 0.16); color: #fcd34d; }
  .channel-3 { background: rgba(167, 139, 250, 0.18); color: #c4b5fd; }
  .dbc-tag { display: inline-block; padding: 1px 7px; border-radius: 5px;
             font-size: 10px; color: var(--muted); background: var(--surface-3);
             border: 1px solid var(--border); font-family: var(--mono);
             max-width: 160px; overflow: hidden; text-overflow: ellipsis;
             white-space: nowrap; }
  .algo-tag { display: inline-block; padding: 1px 7px; border-radius: 5px;
              font-size: 10px; color: #c4b5fd;
              background: rgba(139, 92, 246, 0.14);
              border: 1px solid rgba(139, 92, 246, 0.28);
              font-family: var(--mono); }

  .hex-grid { display: flex; flex-direction: column; gap: 2px;
              font-family: var(--mono); overflow-x: auto; }
  .hex-row { display: flex; align-items: center; gap: 4px; font-size: 13px; }
  .hex-offset { color: #5f6e87; min-width: 45px; text-align: right;
                font-size: 11px; font-variant-numeric: tabular-nums; }
  .hex-bytes { display: flex; gap: 2px; }
  .hex-byte { display: inline-block; width: 28px; text-align: center;
              padding: 2px 4px; border-radius: 5px; border: 1px solid transparent;
              position: relative; cursor: default; }
  .hex-byte.crc-pass { border-color: rgba(52, 211, 153, 0.75);
                       background: rgba(52, 211, 153, 0.13); }
  .hex-byte.crc-fail { border-color: var(--danger);
                       background: rgba(248, 113, 113, 0.19);
                       color: var(--danger); font-weight: bold; }
  .hex-byte.rc-pass { border-bottom: 2px solid var(--success); }
  .hex-byte.rc-fail { border-bottom: 2px solid var(--danger);
                      background: rgba(248, 113, 113, 0.13); }
  .hex-byte.has-crc.rc-pass { border: 1px solid var(--success);
                              background: rgba(52, 211, 153, 0.16); }
  .hex-byte.has-crc.rc-fail { border: 1px solid var(--danger);
                              background: rgba(248, 113, 113, 0.21); }
  .hex-byte .tooltip { visibility: hidden; position: absolute; bottom: 110%;
                       left: 50%; transform: translateX(-50%);
                       background: #0c111b; color: var(--text);
                       border: 1px solid var(--border); font-size: 11px;
                       padding: 3px 8px; border-radius: 6px;
                       white-space: nowrap; z-index: 10; }
  .hex-byte:hover .tooltip { visibility: visible; }
  .hex-legend { display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
                margin: 6px 0 14px; color: var(--muted); font-size: 11px; }
  .hex-legend .hex-byte { width: auto; padding: 0 5px; }
  .hex-legend-title { color: var(--text); }

  .segment-label { color: #5f6e87; font-size: 10px; min-width: 85px;
                   text-align: right; margin-right: 4px; }
  .segment-label .did { color: #fcd34d; font-weight: bold;
                        background: rgba(251, 191, 36, 0.14);
                        padding: 1px 5px; border-radius: 4px;
                        cursor: default; position: relative;
                        border: 1px solid rgba(251, 191, 36, 0.38); }
  .segment-label .did .tooltip { visibility: hidden; position: absolute;
                                 bottom: 110%; left: 50%;
                                 transform: translateX(-50%);
                                 background: #0c111b; color: var(--text);
                                 border: 1px solid var(--border); font-size: 11px;
                                 padding: 3px 8px; border-radius: 6px;
                                 white-space: nowrap; z-index: 10; }
  .segment-label .did:hover .tooltip { visibility: visible; }

  .verdict-table { margin-top: 12px; border-top: 1px solid var(--border-soft);
                   padding-top: 10px; overflow-x: auto; }
  .verdict-table table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .verdict-table th { color: var(--muted); text-align: left; padding: 5px 8px;
                      font-weight: 600; font-size: 11px;
                      letter-spacing: 0.03em; white-space: nowrap;
                      border-bottom: 1px solid var(--border-soft); }
  .verdict-table td { padding: 4px 8px; font-family: var(--mono);
                      white-space: nowrap; vertical-align: top; }
  .verdict-table td:last-child { white-space: normal; overflow-wrap: anywhere;
                                 min-width: 180px; }
  .verdict-table .pass td { color: var(--success); }
  .verdict-table .fail td { color: var(--danger); }

  .filter-bar { position: sticky; top: 0; z-index: 6; margin-bottom: 12px;
                display: flex; gap: 8px; flex-wrap: wrap; align-items: center;
                padding: 10px 12px; border: 1px solid var(--border);
                border-radius: var(--radius);
                background: rgba(18, 24, 36, 0.92);
                backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); }
  .filter-bar button { padding: 6px 14px; border: 1px solid var(--border);
                       background: var(--surface-2); color: var(--text-soft);
                       border-radius: 7px; cursor: pointer; font-size: 12px;
                       transition: border-color .15s ease, background .15s ease; }
  .filter-bar button.active { background: var(--accent-soft);
                              border-color: rgba(79, 143, 247, 0.6);
                              color: #a8c8ff; }
  .filter-bar button:hover { border-color: rgba(79, 143, 247, 0.45);
                             background: var(--surface-3); }
  .filter-bar input { padding: 6px 12px; border: 1px solid var(--border);
                      background: var(--bg); color: var(--text);
                      border-radius: 7px; font-size: 12px; width: 240px;
                      outline: none; }
  .filter-bar input:focus { border-color: var(--accent);
                            box-shadow: 0 0 0 3px var(--accent-soft); }
  .filter-bar input::placeholder { color: #5f6e87; }
  .filter-bar .sep { color: #3a4863; margin: 0 4px; font-size: 12px; }

  /* Cross-page search results */
  .search-summary { background: var(--surface); border: 1px solid var(--border);
                    border-radius: var(--radius); padding: 10px 14px;
                    margin-bottom: 12px; font-size: 12px;
                    color: var(--text-soft); max-height: 280px;
                    overflow-y: auto; }
  .search-summary-head { font-weight: 600; color: var(--text);
                         margin-bottom: 6px; }
  .search-hit { display: flex; flex-wrap: wrap; align-items: baseline;
                gap: 8px; padding: 4px 0;
                border-top: 1px solid var(--border-soft); }
  .search-hit-label { font-family: var(--mono); }
  .search-hit-pages { display: inline-flex; flex-wrap: wrap; gap: 4px;
                      align-items: center; }
  .search-page-link { color: #7fb1ff; text-decoration: none; padding: 0 5px;
                      border: 1px solid var(--border); border-radius: 5px;
                      font-family: var(--mono); }
  .search-page-link:hover { background: var(--accent-soft); }
  .search-page-link.cur { color: var(--text); border-color: var(--accent); }
  .search-page-more, .search-more { color: var(--muted); font-size: 11px; }

  /* RC trend charts */
  .rc-charts { margin-bottom: 20px; }
  .rc-charts-head { display: flex; align-items: center; gap: 14px;
                    margin-bottom: 10px; flex-wrap: wrap; }
  .rc-charts h2 { font-size: 15px; margin: 0; }
  .rc-charts-hint { color: var(--muted); font-size: 11px; }
  .rc-toggle { margin-left: auto; padding: 6px 14px; border: 1px solid var(--border);
               background: var(--surface-2); color: var(--text-soft);
               border-radius: 7px; cursor: pointer; font-size: 12px; }
  .rc-toggle:hover { border-color: rgba(79, 143, 247, 0.5); }
  .rc-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .rc-chart-card { background: var(--surface); border: 1px solid var(--border);
                   border-radius: var(--radius); margin-bottom: 10px;
                   overflow: hidden; }
  .rc-chart-header { display: flex; align-items: center; padding: 8px 16px;
                     background: var(--surface-2); cursor: pointer;
                     user-select: none; gap: 12px;
                     border-bottom: 1px solid var(--border-soft); }
  .rc-chart-header .id { font-weight: bold; font-size: 14px;
                         font-family: var(--mono); min-width: 64px;
                         color: var(--text); }
  .rc-chart-header .name { font-weight: bold; font-size: 14px; color: var(--text);
                           font-family: var(--mono); }
  .rc-chart-header .frame-name { font-size: 12px; color: var(--muted);
                                 font-family: var(--mono); }
  .rc-chart-header .stats { margin-left: auto; font-size: 12px; color: var(--muted); }
  .rc-chart-header .stats .err { color: var(--danger); font-weight: bold; }
  .rc-chart-header .stats .ok { color: var(--success); }
  .rc-chart-header .arrow { transition: transform .2s; font-size: 12px;
                            color: var(--muted); }
  .rc-chart-card.collapsed .rc-chart-body { display: none; }
  .rc-chart-card.collapsed .arrow { transform: rotate(-90deg); }
  .rc-chart-body { position: relative; padding: 10px 12px 4px; }
  .rc-svg { width: 100%; height: auto; display: block; }
  .rc-line { fill: none; stroke: var(--accent); stroke-width: 2;
             stroke-linejoin: miter; stroke-linecap: butt; }
  .rc-step-fail { stroke: var(--danger); stroke-width: 2.4; }
  .rc-err-band { fill: var(--danger); opacity: 0.1; }
  .rc-gap { stroke: var(--muted); stroke-width: 1.2; stroke-dasharray: 4 4; }
  .rc-sample-dot { fill: var(--accent); stroke: var(--surface); stroke-width: 1; }
  .rc-sample-single { stroke-width: 2; }
  .rc-data { display: none; }
  .rc-grid { stroke: var(--border-soft); stroke-width: 1; }
  .rc-axis { stroke: #2b3a56; stroke-width: 1; }
  .rc-tick { fill: var(--muted); font-size: 10px; font-family: var(--mono);
             font-variant-numeric: tabular-nums; }
  .rc-tick-dense { font-size: 9px; }
  .rc-threshold { stroke: var(--warning); stroke-width: 1; }
  .rc-thr-label { fill: var(--muted); font-size: 9px; font-family: var(--mono); }
  .rc-err-dot { fill: var(--danger); stroke: var(--surface); stroke-width: 2;
                cursor: default; }
  .rc-crosshair { stroke: var(--muted); stroke-width: 1; visibility: hidden; }
  .rc-readout { position: absolute; top: 16px; right: 20px; visibility: hidden;
                font-size: 11px; color: var(--text);
                background: rgba(16, 21, 33, 0.92);
                border: 1px solid var(--border);
                padding: 3px 8px; border-radius: 6px; white-space: nowrap;
                max-width: 80%; overflow: hidden; text-overflow: ellipsis;
                font-family: var(--mono); pointer-events: none; }
  .rc-chart-note { font-size: 10px; color: var(--muted); padding: 2px 4px 6px;
                   font-family: var(--mono); }

  /* Embedded pagination */
  .report-note { background: rgba(251, 191, 36, 0.11);
                 border: 1px solid rgba(251, 191, 36, 0.3);
                 border-left: 4px solid var(--warning); color: #f6cf7a;
                 border-radius: 10px; padding: 10px 16px; margin-bottom: 16px;
                 font-size: 13px; }
  .page-nav { background: var(--surface); border: 1px solid var(--border);
              border-radius: var(--radius); padding: 10px 16px;
              margin-bottom: 20px; font-size: 13px; color: var(--muted); }
  .page-nav a { color: #7fb1ff; text-decoration: none; margin: 0 2px; }
  .page-nav a:hover { text-decoration: underline; }
  .page-nav .cur { color: var(--text); font-weight: bold; margin: 0 2px; }
  .page-nav .page-link { padding: 2px 9px; border: 1px solid var(--border);
                         background: var(--surface-2); color: var(--text-soft);
                         border-radius: 6px; cursor: pointer; font-size: 12px; }
  .page-nav .page-link:hover:not(:disabled) {
    border-color: rgba(79, 143, 247, 0.55); color: var(--text); }
  .page-nav .page-link:disabled { opacity: 0.4; cursor: default; }
  .page-loading, .frame-loading { color: var(--muted); font-size: 13px;
                                  padding: 10px 0; }
  .page-jump { margin-left: 10px; white-space: nowrap; }
  .page-jump input { width: 64px; padding: 2px 6px; margin: 0 2px;
                     background: var(--bg); color: var(--text);
                     border: 1px solid var(--border); border-radius: 6px;
                     font-size: 12px; }
  .page-jump button { padding: 2px 10px; background: var(--surface-2);
                      color: var(--text-soft); border: 1px solid var(--border);
                      border-radius: 6px; cursor: pointer; font-size: 12px; }
  .page-jump button:hover { border-color: rgba(79, 143, 247, 0.55); }
  .split-notice { margin-left: 14px; color: var(--warning); font-size: 12px; }
  #framesStart { scroll-margin-top: 60px; }

  /* Screen-reader-only label for the search box (placeholder is not a label). */
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0;
             margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0);
             white-space: nowrap; border: 0; }
  .filter-bar button:focus-visible, .filter-bar input:focus-visible,
  .frame-header:focus-visible, .rc-chart-header:focus-visible,
  .page-nav button:focus-visible {
    outline: 2px solid var(--accent); outline-offset: 1px;
  }

  @media (max-width: 720px) {
    body { margin: 10px; }
    .frame-header { flex-wrap: wrap; gap: 6px 12px; }
    .frame-header .stats { margin-left: 0; }
    .filter-bar input { width: 100%; }
    .verdict-banner { flex-wrap: wrap; gap: 4px 12px; }
  }

  /* The report is also a share/print artifact: dark-only wastes ink and
     hides the byte-highlight borders. */
  @media print {
    :root { color-scheme: light; }
    body { background: #fff; color: #111; margin: 8mm; }
    .container { max-width: none; }
    .info-bar, .card, .frame-section, .rc-chart-card, .page-nav,
    .coverage, .search-summary, .report-note {
      background: #fff; color: #111; border: 1px solid #ccc;
      box-shadow: none;
    }
    .frame-header, .rc-chart-header { background: #eee; color: #111; }
    .frame-header .id, .frame-header .name, .rc-chart-header .id,
    .rc-chart-header .name, .hex-legend-title { color: #111; }
    .frame-header .ts, .frame-header .stats, .coverage th, .coverage td,
    .coverage td.col-unverified, .verdict-table th, .hex-offset,
    .hex-legend, .rc-chart-header .stats { color: #333; }
    .filter-bar, .rc-readout, .rc-crosshair { display: none !important; }
    .rc-charts-body { display: block !important; }
    .rc-toggle { display: none !important; }
    .frame-section.collapsed .frame-body,
    .rc-chart-card.collapsed .rc-chart-body { display: block; }
    .frame-section.collapsed { content-visibility: visible; }
    .frame-section { break-inside: avoid; }
    .hex-byte.crc-pass { border-color: #1b7f3b; }
    .hex-byte.crc-fail { border-color: #b3261e; }
  }
"""
