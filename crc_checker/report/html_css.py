"""Stylesheet for the self-contained HTML report.

Kept separate from ``html.py`` so the renderer stays below the pylint
module-length limit.
"""

from __future__ import annotations


CSS = """
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI',
           'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif;
         line-height: 1.5; -webkit-font-smoothing: antialiased;
         margin: 20px; background: #1a1a2e; color: #e0e0e0; }
  .container { max-width: 1600px; margin: 0 auto; }
  h1 { color: #e0e0e0; margin-bottom: 16px; font-size: 22px; }
  .info-bar { background: #16213e; border-radius: 8px; padding: 10px 20px;
              margin-bottom: 16px; font-size: 12px; color: #8899aa; }
  .summary-cards { display: flex; gap: 12px; margin-bottom: 20px; flex-wrap: wrap; }
  .coverage { background: #16213e; border-radius: 8px; padding: 14px 18px;
              margin-bottom: 20px; }
  .coverage h2 { font-size: 15px; margin: 0 0 10px; }
  .coverage-table-wrap { overflow-x: auto; }
  .coverage table { border-collapse: collapse; width: 100%; min-width: 900px;
                    font-size: 13px; }
  .coverage th, .coverage td { text-align: left; padding: 8px 10px;
                               border-bottom: 1px solid rgba(255,255,255,0.08);
                               white-space: nowrap; vertical-align: top; }
  .coverage th { color: #8899aa; font-weight: 600; font-size: 12px;
                 letter-spacing: 0.02em; background: rgba(255,255,255,0.03); }
  .coverage td { font-variant-numeric: tabular-nums; }
  .coverage td.col-unverified { white-space: normal; overflow-wrap: anywhere;
                                min-width: 360px; color: #aab6c4; font-size: 12px;
                                line-height: 1.65;
                                font-family: 'SF Mono', 'Consolas', 'Courier New',
                                             'Microsoft YaHei', monospace; }
  .coverage-warnings { margin-top: 10px; color: #f1c40f; font-size: 12px;
                       display: flex; flex-direction: column; gap: 4px; }
  .card { background: #16213e; border-radius: 8px; padding: 12px 20px;
          min-width: 130px; text-align: center; }
  .card .label { font-size: 11px; color: #8899aa; text-transform: uppercase;
                 letter-spacing: 0.5px; }
  .card .value { font-size: 26px; font-weight: bold; margin-top: 2px; }
  .card.fail .value { color: #e74c3c; }
  .card.pass .value { color: #2ecc71; }
  .verdict-banner { display: flex; align-items: baseline; gap: 14px;
                    padding: 10px 16px; border-radius: 8px; margin-bottom: 16px;
                    font-weight: bold; letter-spacing: .04em; }
  .verdict-banner.pass { background: rgba(46,204,113,0.14); color: #2ecc71;
                         border-left: 4px solid #2ecc71; }
  .verdict-banner.fail { background: rgba(231,76,60,0.16); color: #e74c3c;
                         border-left: 4px solid #e74c3c; }
  .verdict-banner.empty { background: rgba(250,178,25,0.16); color: #fab219;
                          border-left: 4px solid #fab219; }
  .verdict-banner .detail { font-weight: normal; letter-spacing: 0;
                            color: #b8c4d0; font-size: 13px; }

  .frame-section { background: #16213e; border-radius: 8px; margin-bottom: 12px;
                   overflow: hidden; }
  .frame-section.collapsed { content-visibility: auto;
                             contain-intrinsic-size: auto 46px; }
  .frame-header { display: flex; align-items: center; padding: 10px 16px;
                  background: #0f3460; cursor: pointer; user-select: none;
                  gap: 16px; }
  .frame-header .id { font-weight: bold; font-size: 15px; font-family: 'SF Mono',
                      'Consolas', monospace; min-width: 80px; }
  .frame-header .name { font-weight: bold; font-size: 15px; color: #e0e0e0;
                     font-family: 'SF Mono', 'Consolas', monospace; margin-left: 2px; }
  .frame-header .ts { color: #8899aa; font-size: 12px; font-family: 'SF Mono',
                      'Consolas', monospace; }
  .frame-header .stats { margin-left: auto; font-size: 12px; display: flex; gap: 8px; }
  .frame-header .stats .ok { color: #2ecc71; }
  .frame-header .stats .err { color: #e74c3c; }
  .frame-header .arrow { transition: transform .2s; font-size: 12px; color: #8899aa; }
  .frame-section.collapsed .frame-body { display: none; }
  .frame-section.collapsed .arrow { transform: rotate(-90deg); }
  .frame-body { padding: 12px 16px; }

  .channel-tag { display: inline-block; padding: 1px 8px; border-radius: 3px;
                 font-size: 11px; font-weight: bold; font-family: 'SF Mono', 'Consolas', monospace; }
  .channel-0 { background: #1a3a5c; color: #4a8ac9; }
  .channel-1 { background: #1a4a3a; color: #4ac98a; }
  .channel-2 { background: #4a3a1a; color: #c99a4a; }
  .channel-3 { background: #3a1a4a; color: #9a4ac9; }
  .dbc-tag { display: inline-block; padding: 1px 6px; border-radius: 3px;
             font-size: 10px; color: #667788; background: #1a1a2e;
             font-family: 'SF Mono', 'Consolas', monospace;
             max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .algo-tag { display: inline-block; padding: 1px 6px; border-radius: 3px;
              font-size: 10px; color: #9a8ad8; background: #241a3a;
              font-family: 'SF Mono', 'Consolas', monospace; }

  .hex-grid { display: flex; flex-direction: column; gap: 2px;
              font-family: 'SF Mono', 'Consolas', 'Courier New', monospace;
              overflow-x: auto; }
  .hex-row { display: flex; align-items: center; gap: 4px; font-size: 13px; }
  .hex-offset { color: #556677; min-width: 45px; text-align: right;
                font-size: 11px; }
  .hex-bytes { display: flex; gap: 2px; }
  .hex-byte { display: inline-block; width: 28px; text-align: center;
              padding: 2px 4px; border-radius: 3px; border: 1px solid transparent;
              position: relative; cursor: default; }
  .hex-byte.crc-pass { border-color: #2ecc71; background: rgba(46,204,113,0.12); }
  .hex-byte.crc-fail { border-color: #e74c3c; background: rgba(231,76,60,0.18);
                       color: #e74c3c; font-weight: bold; }
  .hex-byte.rc-pass { border-bottom: 2px solid #2ecc71; }
  .hex-byte.rc-fail { border-bottom: 2px solid #e74c3c; background: rgba(231,76,60,0.12); }
  .hex-byte.has-crc.rc-pass { border: 1px solid #2ecc71; background: rgba(46,204,113,0.15); }
  .hex-byte.has-crc.rc-fail { border: 1px solid #e74c3c; background: rgba(231,76,60,0.2); }
  .hex-byte .tooltip { visibility: hidden; position: absolute; bottom: 110%;
                       left: 50%; transform: translateX(-50%); background: #333;
                       color: #fff; font-size: 11px; padding: 3px 8px;
                       border-radius: 4px; white-space: nowrap; z-index: 10; }
  .hex-byte:hover .tooltip { visibility: visible; }
  .hex-legend { display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
                margin: 6px 0 14px; color: #8899aa; font-size: 11px; }
  .hex-legend .hex-byte { width: auto; padding: 0 5px; }
  .hex-legend-title { color: #e0e0e0; }

  .segment-label { color: #556677; font-size: 10px; min-width: 85px;
                   text-align: right; margin-right: 4px; }
  .segment-label .did { color: #ffd700; font-weight: bold;
                        background: rgba(255, 215, 0, 0.16);
                        padding: 1px 5px; border-radius: 3px;
                        cursor: default; position: relative;
                        border: 1px solid rgba(255, 215, 0, 0.4); }
  .segment-label .did .tooltip { visibility: hidden; position: absolute;
                                 bottom: 110%; left: 50%;
                                 transform: translateX(-50%);
                                 background: #333; color: #fff; font-size: 11px;
                                 padding: 3px 8px; border-radius: 4px;
                                 white-space: nowrap; z-index: 10; }
  .segment-label .did:hover .tooltip { visibility: visible; }

  .verdict-table { margin-top: 12px; border-top: 1px solid #1a1a2e; padding-top: 8px;
                   overflow-x: auto; }
  .verdict-table table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .verdict-table th { color: #8899aa; text-align: left; padding: 4px 8px;
                      font-weight: normal; border-bottom: 1px solid #1a1a2e; }
  .verdict-table td { padding: 3px 8px; font-family: 'SF Mono', 'Consolas', monospace; }
  .verdict-table .pass td { color: #2ecc71; }
  .verdict-table .fail td { color: #e74c3c; }

  .filter-bar { margin-bottom: 12px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .filter-bar button { padding: 6px 14px; border: 1px solid #0f3460;
                       background: #16213e; color: #e0e0e0; border-radius: 4px;
                       cursor: pointer; font-size: 12px; }
  .filter-bar button.active { background: #0f3460; border-color: #e94560; }
  .filter-bar button:hover { background: #0f3460; }
  .filter-bar input { padding: 6px 12px; border: 1px solid #0f3460;
                      background: #16213e; color: #e0e0e0; border-radius: 4px;
                      font-size: 12px; width: 240px; outline: none; }
  .filter-bar input:focus { border-color: #e94560; }
  .filter-bar input::placeholder { color: #556677; }
  .filter-bar .sep { color: #334455; margin: 0 4px; font-size: 12px; }

  /* Cross-page search results */
  .search-summary { background: #16213e; border: 1px solid #0f3460;
                    border-radius: 8px; padding: 10px 14px; margin-bottom: 12px;
                    font-size: 12px; color: #b8c4d0; max-height: 280px;
                    overflow-y: auto; }
  .search-summary-head { font-weight: 600; color: #e0e0e0; margin-bottom: 6px; }
  .search-hit { display: flex; flex-wrap: wrap; align-items: baseline;
                gap: 8px; padding: 4px 0;
                border-top: 1px solid rgba(255,255,255,0.06); }
  .search-hit-label { font-family: 'SF Mono', 'Consolas', monospace; }
  .search-hit-pages { display: inline-flex; flex-wrap: wrap; gap: 4px;
                      align-items: center; }
  .search-page-link { color: #3987e5; text-decoration: none; padding: 0 5px;
                      border: 1px solid #0f3460; border-radius: 3px;
                      font-family: 'SF Mono', 'Consolas', monospace; }
  .search-page-link:hover { background: #0f3460; }
  .search-page-link.cur { color: #e0e0e0; border-color: #e94560; }
  .search-page-more, .search-more { color: #8899aa; font-size: 11px; }

  /* RC trend charts */
  .rc-charts { margin-bottom: 20px; }
  .rc-charts-head { display: flex; align-items: center; gap: 14px;
                    margin-bottom: 10px; }
  .rc-charts h2 { font-size: 15px; margin: 0; }
  .rc-toggle { margin-left: auto; padding: 6px 14px; border: 1px solid #0f3460;
               background: #16213e; color: #e0e0e0; border-radius: 4px;
               cursor: pointer; font-size: 12px; }
  .rc-toggle:hover { background: #0f3460; }
  .rc-toggle:focus-visible { outline: 2px solid #3987e5; outline-offset: 1px; }
  .rc-chart-card { background: #16213e; border-radius: 8px; margin-bottom: 10px;
                   overflow: hidden; }
  .rc-chart-header { display: flex; align-items: center; padding: 8px 16px;
                     background: #0f3460; cursor: pointer; user-select: none; gap: 12px; }
  .rc-chart-header .id { font-weight: bold; font-size: 14px; font-family: 'SF Mono',
                         'Consolas', monospace; min-width: 70px; }
  .rc-chart-header .name { font-weight: bold; font-size: 14px; color: #e0e0e0;
                           font-family: 'SF Mono', 'Consolas', monospace; }
  .rc-chart-header .frame-name { font-size: 12px; color: #8899aa;
                                 font-family: 'SF Mono', 'Consolas', monospace; }
  .rc-chart-header .stats { margin-left: auto; font-size: 12px; color: #8899aa; }
  .rc-chart-header .stats .err { color: #e74c3c; font-weight: bold; }
  .rc-chart-header .stats .ok { color: #2ecc71; }
  .rc-chart-header .arrow { transition: transform .2s; font-size: 12px; color: #8899aa; }
  .rc-chart-card.collapsed .rc-chart-body { display: none; }
  .rc-chart-card.collapsed .arrow { transform: rotate(-90deg); }
  .rc-chart-body { position: relative; padding: 10px 12px 4px; }
  .rc-svg { width: 100%; height: auto; display: block; }
  .rc-line { fill: none; stroke: #3987e5; stroke-width: 2;
             stroke-linejoin: round; stroke-linecap: round; }
  .rc-grid { stroke: #22355c; stroke-width: 1; }
  .rc-axis { stroke: #2c3e63; stroke-width: 1; }
  .rc-tick { fill: #8899aa; font-size: 10px; font-family: 'SF Mono', 'Consolas', monospace;
             font-variant-numeric: tabular-nums; }
  .rc-threshold { stroke: #fab219; stroke-width: 1; }
  .rc-thr-label { fill: #8899aa; font-size: 9px;
                  font-family: 'SF Mono', 'Consolas', monospace; }
  .rc-err-dot { fill: #e74c3c; stroke: #16213e; stroke-width: 2; cursor: default; }
  .rc-crosshair { stroke: #8899aa; stroke-width: 1; visibility: hidden; }
  .rc-readout { position: absolute; top: 16px; right: 20px; visibility: hidden;
                font-size: 11px; color: #e0e0e0; background: rgba(15, 52, 96, 0.9);
                padding: 3px 8px; border-radius: 4px; white-space: nowrap;
                max-width: 80%; overflow: hidden; text-overflow: ellipsis;
                font-family: 'SF Mono', 'Consolas', monospace; pointer-events: none; }
  .rc-chart-note { font-size: 10px; color: #667788; padding: 2px 4px 6px;
                   font-family: 'SF Mono', 'Consolas', monospace; }

  /* Split pages */
  .report-note { background: #4a3a1a; border-left: 4px solid #fab219; color: #f0c674;
                 border-radius: 6px; padding: 10px 16px; margin-bottom: 16px; font-size: 13px; }
  .page-nav { background: #16213e; border-radius: 8px; padding: 10px 16px;
              margin-bottom: 20px; font-size: 13px; color: #8899aa; }
  .page-nav a { color: #3987e5; text-decoration: none; margin: 0 2px; }
  .page-nav a:hover { text-decoration: underline; }
  .page-nav .cur { color: #e0e0e0; font-weight: bold; margin: 0 2px; }
  .page-nav .page-link { padding: 2px 8px; border: 1px solid #0f3460;
                         background: #0f3460; color: #e0e0e0; border-radius: 4px;
                         cursor: pointer; font-size: 12px; }
  .page-nav .page-link:hover:not(:disabled) { border-color: #e94560; }
  .page-nav .page-link:disabled { opacity: 0.4; cursor: default; }
  .page-loading, .frame-loading { color: #8899aa; font-size: 13px; padding: 10px 0; }
  .page-jump { margin-left: 10px; white-space: nowrap; }
  .page-jump input { width: 64px; padding: 2px 6px; margin: 0 2px;
                     background: #1a1a2e; color: #e0e0e0;
                     border: 1px solid #0f3460; border-radius: 4px;
                     font-size: 12px; }
  .page-jump button { padding: 2px 10px; background: #0f3460; color: #e0e0e0;
                      border: 1px solid #0f3460; border-radius: 4px;
                      cursor: pointer; font-size: 12px; }
  .page-jump button:hover { border-color: #e94560; }
  .split-notice { margin-left: 14px; color: #fab219; font-size: 12px; }
  #framesStart { scroll-margin-top: 10px; }

  /* Screen-reader-only label for the search box (placeholder is not a label). */
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0;
             margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0);
             white-space: nowrap; border: 0; }
  .filter-bar button:focus-visible, .filter-bar input:focus-visible,
  .frame-header:focus-visible, .rc-chart-header:focus-visible {
    outline: 2px solid #3987e5; outline-offset: 1px;
  }

  /* The report is also a share/print artifact: dark-only wastes ink and
     hides the byte-highlight borders. */
  @media print {
    body { background: #fff; color: #111; margin: 8mm; }
    .container { max-width: none; }
    .info-bar, .card, .frame-section, .rc-chart-card, .page-nav {
      background: #fff; color: #111; border: 1px solid #ccc;
    }
    .frame-header, .rc-chart-header { background: #eee; color: #111; }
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
