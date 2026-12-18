"""Stylesheet for the self-contained HTML report.

Kept separate from ``html.py`` so the renderer stays below the pylint
module-length limit. Shares the web UI's "Test Bench Protocol" palette:
cool zinc paper (light) / deep bench ink (dark), teal data trace, vermilion
failure. Dark is the default; the masthead toggle switches to light and
remembers the choice. Print always uses the light palette.
"""

from __future__ import annotations


CSS = """
  :root { color-scheme: light;
          --bg: #eef1ef; --surface: #ffffff; --surface-2: #f5f8f6;
          --surface-3: #e4ebe8; --border: #d2dcd7; --border-soft: #e7eeea;
          --border-strong: #9aada5;
          --text: #101a17; --text-soft: #303f3a; --muted: #52625c;
          --ink: #12211d; --ink-border: #0b1613; --ink-text: #f5f8f6;
          --ink-soft: #b9c9c2;
          --accent: #c2470c; --accent-strong: #9a3607; --accent-soft: #fbeadd;
          --accent-border: #dfb49c; --on-accent: #ffffff;
          --data: #0e6b62; --data-soft: #e8f1ef; --data-border: #bcd4d0;
          --success: #157a4a; --success-soft: #e3f2ea; --success-border: #a8d3bd;
          --danger: #b3261e; --danger-soft: #fbe8e6; --danger-border: #e7b5b1;
          --warning: #8a5a00; --warning-soft: #fbf1dc; --warning-border: #e6ce9c;
          --grid: #dde6e2; --band-opacity: 0.09;
          --tooltip-bg: #12211d; --tooltip-fg: #f5f8f6; --tooltip-border: #12211d;
          --placeholder: #63736d; --scrollbar: #b3c1bb;
          --selection-bg: #f6d3bd; --selection-fg: #12211d;
          --ch0-bg: #e8f1ef; --ch0-fg: #0e6b62; --ch0-border: #bcd4d0;
          --ch1-bg: #fbf1dc; --ch1-fg: #7a4f00; --ch1-border: #e6ce9c;
          --ch2-bg: #ecebfa; --ch2-fg: #3f3185; --ch2-border: #cbc6ec;
          --ch3-bg: #e8eef6; --ch3-fg: #1f4c73; --ch3-border: #bccfe2;
          --hex-crc-pass-bg: #e8f4ec; --hex-crc-pass-border: #6aa98a;
          --hex-rc-fail-bg: #fdf2f0;
          --hex-both-pass-bg: #e0f1e7; --hex-both-fail-bg: #f9dedb;
          --radius: 8px; --radius-sm: 5px;
          --ui: 'Segoe UI Variable Text', 'Segoe UI', 'PingFang SC',
                'Microsoft YaHei', 'Noto Sans SC', system-ui, sans-serif;
          --display: 'Bahnschrift', 'DIN Alternate', 'Segoe UI Variable Display',
                     'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
          --mono: 'Cascadia Mono', 'SF Mono', Consolas, 'Liberation Mono',
                  'Microsoft YaHei', monospace; }
  :root[data-theme='dark'] { color-scheme: dark;
          --bg: #0d1513; --surface: #131e1b; --surface-2: #182622;
          --surface-3: #22342e; --border: #2d423b; --border-soft: #22332d;
          --border-strong: #50695f;
          --text: #e9f0ed; --text-soft: #c6d3ce; --muted: #93a69f;
          --ink: #0a1210; --ink-border: #1d2e28; --ink-text: #f5f8f6;
          --ink-soft: #b9c9c2;
          --accent: #f07a3c; --accent-strong: #ffa272; --accent-soft: #35241b;
          --accent-border: #6b3f2a; --on-accent: #1b0e07;
          --data: #4fd0c2; --data-soft: #12302c; --data-border: #22524b;
          --success: #5bd890; --success-soft: #123220; --success-border: #245d3c;
          --danger: #ff857d; --danger-soft: #3a1c1a; --danger-border: #73332f;
          --warning: #f2ba55; --warning-soft: #352a12; --warning-border: #6b5320;
          --grid: #2a3d36; --band-opacity: 0.16;
          --tooltip-bg: #e9f0ed; --tooltip-fg: #0d1513; --tooltip-border: #50695f;
          --placeholder: #8fa39b; --scrollbar: #3a5049;
          --selection-bg: #4a3020; --selection-fg: #f5f8f6;
          --ch0-bg: #12302c; --ch0-fg: #4fd0c2; --ch0-border: #22524b;
          --ch1-bg: #352a12; --ch1-fg: #f2ba55; --ch1-border: #6b5320;
          --ch2-bg: #262345; --ch2-fg: #c3b8ff; --ch2-border: #45407a;
          --ch3-bg: #12293d; --ch3-fg: #9fc9e8; --ch3-border: #274d6e;
          --hex-crc-pass-bg: #12301f; --hex-crc-pass-border: #2c7a4f;
          --hex-rc-fail-bg: #2f1817;
          --hex-both-pass-bg: #123220; --hex-both-fail-bg: #3a1c1a; }
  * { box-sizing: border-box; margin: 0; padding: 0;
      scrollbar-color: var(--scrollbar) transparent; scrollbar-width: thin; }
  body { font-family: var(--ui); line-height: 1.55;
         -webkit-font-smoothing: antialiased;
         margin: 20px; background: var(--bg); color: var(--text); }
  ::selection { background: var(--selection-bg); color: var(--selection-fg); }
  .container { max-width: 1600px; margin: 0 auto; }
  .report-masthead { display: flex; align-items: center; gap: 12px;
                     background: var(--ink); color: var(--ink-text);
                     border: 1px solid var(--ink-border);
                     border-radius: var(--radius); padding: 13px 18px;
                     margin-bottom: 14px; }
  .report-mark { flex: 0 0 auto; display: block; }
  .masthead-copy { min-width: 0; }
  h1 { color: var(--ink-text); margin: 0; font-size: 20px;
       font-family: var(--display); font-weight: 600;
       letter-spacing: 0.02em; }
  .report-sub { color: var(--ink-soft); font-size: 12px;
                margin-top: 2px; }
  .masthead-btn { margin-left: auto; display: inline-flex; align-items: center;
                  gap: 6px; min-height: 28px; padding: 4px 12px;
                  border-radius: var(--radius-sm);
                  border: 1px solid rgba(255, 255, 255, 0.22);
                  background: rgba(255, 255, 255, 0.08); color: #e6eeeb;
                  font-family: var(--mono); font-size: 12px; font-weight: 600;
                  cursor: pointer; }
  .masthead-btn:hover { color: #fff; border-color: rgba(255, 255, 255, 0.38);
                        background: rgba(255, 255, 255, 0.14); }
  .info-bar { background: var(--surface); border: 1px solid var(--border);
              border-radius: var(--radius); padding: 10px 20px;
              margin-bottom: 14px; font-size: 12px; color: var(--muted);
              overflow-wrap: anywhere; }
  .summary-cards { display: flex; gap: 8px; margin-bottom: 18px; flex-wrap: wrap; }
  .coverage { background: var(--surface); border: 1px solid var(--border);
              border-radius: var(--radius); padding: 14px 18px;
              margin-bottom: 18px; }
  .coverage h2 { font-size: 15px; margin: 0 0 10px; color: var(--text); }
  .coverage-table-wrap { overflow-x: auto; }
  .coverage table { border-collapse: collapse; width: 100%; min-width: 640px;
                    font-size: 13px; }
  .coverage th, .coverage td { text-align: left; padding: 8px 10px;
                               border-bottom: 1px solid var(--border);
                               white-space: nowrap; vertical-align: top; }
  .coverage th { color: var(--muted); font-weight: 600; font-size: 11px;
                 letter-spacing: 0.03em; background: var(--surface-2); }
  .coverage td { font-variant-numeric: tabular-nums; color: var(--text-soft); }
  .coverage tbody tr:last-child td { border-bottom: 0; }
  .coverage td.col-unverified { white-space: normal; overflow-wrap: anywhere;
                                min-width: 180px; color: var(--muted);
                                font-size: 12px; line-height: 1.65;
                                font-family: var(--mono); }
  .coverage-warnings { margin-top: 10px; padding-top: 8px;
                       border-top: 1px solid var(--border);
                       color: var(--warning); font-size: 12px;
                       display: flex; flex-direction: column; gap: 4px; }
  .card { background: var(--surface-2); border: 1px solid var(--border);
          border-radius: var(--radius); padding: 11px 18px 12px; min-width: 130px;
          text-align: left; }
  .card .label { font-size: 11px; font-weight: 600; color: var(--muted);
                 letter-spacing: 0.04em; }
  .card .value { font-size: 23px; font-weight: 600; margin-top: 3px;
                 font-family: var(--mono); line-height: 1.25;
                 font-variant-numeric: tabular-nums; color: var(--text); }
  .card.fail { border-color: var(--danger-border); background: var(--danger-soft); }
  .card.fail .value { color: var(--danger); }
  .card.pass { border-color: var(--success-border); background: var(--success-soft); }
  .card.pass .value { color: var(--success); }
  .verdict-banner { display: flex; align-items: baseline; gap: 14px;
                    padding: 10px 16px; border-radius: var(--radius);
                    border: 1px solid var(--border); margin-bottom: 16px;
                    font-weight: 700; letter-spacing: .04em; }
  .verdict-banner.pass { background: var(--success-soft);
                         border-color: var(--success-border); color: var(--success); }
  .verdict-banner.fail { background: var(--danger-soft);
                         border-color: var(--danger-border); color: var(--danger); }
  .verdict-banner.empty { background: var(--warning-soft);
                          border-color: var(--warning-border); color: var(--warning); }
  .verdict-banner .detail { font-weight: 400; letter-spacing: 0;
                            color: var(--text-soft); font-size: 13px; }

  .frame-section { background: var(--surface); border: 1px solid var(--border);
                   border-radius: var(--radius); margin-bottom: 10px;
                   overflow: hidden; }
  .frame-section.collapsed { content-visibility: auto;
                             contain-intrinsic-size: auto 46px; }
  .frame-header { display: flex; align-items: center; padding: 10px 16px;
                  background: var(--surface-2);
                  cursor: pointer; user-select: none; gap: 12px;
                  border-bottom: 1px solid var(--border-soft);
                  transition: background .15s ease; }
  .frame-header:hover { background: var(--surface-3); }
  .frame-header .id { font-weight: 700; font-size: 15px;
                      font-family: var(--mono); min-width: 52px;
                      color: var(--text); }
  .frame-header .name { font-weight: 600; font-size: 15px; color: var(--text);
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

  .channel-tag { display: inline-block; padding: 4px 8px; border-radius: 4px;
                 font-size: 11px; font-weight: 600; font-family: var(--mono);
                 border: 1px solid transparent; }
  .channel-0 { background: var(--ch0-bg); color: var(--ch0-fg);
               border-color: var(--ch0-border); }
  .channel-1 { background: var(--ch1-bg); color: var(--ch1-fg);
               border-color: var(--ch1-border); }
  .channel-2 { background: var(--ch2-bg); color: var(--ch2-fg);
               border-color: var(--ch2-border); }
  .channel-3 { background: var(--ch3-bg); color: var(--ch3-fg);
               border-color: var(--ch3-border); }
  .dbc-tag { display: inline-block; padding: 4px 8px; border-radius: 4px;
             font-size: 11px; color: var(--muted); background: var(--surface-3);
             border: 1px solid var(--border); font-family: var(--mono);
             max-width: 160px; overflow: hidden; text-overflow: ellipsis;
             white-space: nowrap; }
  .algo-tag { display: inline-block; padding: 4px 8px; border-radius: 4px;
              font-size: 11px; color: var(--data);
              background: var(--data-soft); border: 1px solid var(--data-border);
              font-family: var(--mono); }

  .hex-grid { display: flex; flex-direction: column; gap: 2px;
              font-family: var(--mono); overflow-x: auto; }
  .hex-row { display: flex; align-items: center; gap: 4px; font-size: 13px; }
  .hex-offset { color: var(--muted); min-width: 45px; text-align: right;
                font-size: 11px; font-variant-numeric: tabular-nums; }
  .hex-bytes { display: flex; gap: 2px; }
  .hex-byte { display: inline-block; width: 28px; text-align: center;
              padding: 2px 4px; border-radius: 4px; border: 1px solid transparent;
              position: relative; cursor: default; }
  .hex-byte.crc-pass { border-color: var(--hex-crc-pass-border);
                       background: var(--hex-crc-pass-bg); }
  .hex-byte.crc-fail { border-color: var(--danger);
                       background: var(--danger-soft);
                       color: var(--danger); font-weight: 700; }
  .hex-byte.rc-pass { box-shadow: inset 0 -2px 0 var(--success); }
  .hex-byte.rc-fail { box-shadow: inset 0 -2px 0 var(--danger);
                      background: var(--hex-rc-fail-bg); }
  .hex-byte.has-crc.rc-pass { border: 1px solid var(--success);
                              background: var(--hex-both-pass-bg); }
  .hex-byte.has-crc.rc-fail { border: 1px solid var(--danger);
                              background: var(--hex-both-fail-bg); }
  .hex-byte .tooltip { visibility: hidden; position: absolute; bottom: 110%;
                       left: 50%; transform: translateX(-50%);
                       background: var(--tooltip-bg); color: var(--tooltip-fg);
                       border: 1px solid var(--tooltip-border); font-size: 11px;
                       padding: 3px 8px; border-radius: 4px;
                       white-space: nowrap; z-index: 10; }
  .hex-byte:hover .tooltip { visibility: visible; }
  .hex-legend { display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
                margin: 6px 0 14px; color: var(--muted); font-size: 11px; }
  .hex-legend .hex-byte { width: auto; padding: 0 5px; }
  .hex-legend-title { color: var(--text); font-weight: 600; }

  .segment-label { color: var(--muted); font-size: 11px; min-width: 85px;
                   text-align: right; margin-right: 4px; }
  .segment-label .did { color: var(--warning); font-weight: 700;
                        background: var(--warning-soft);
                        padding: 1px 5px; border-radius: 4px;
                        cursor: default; position: relative;
                        border: 1px solid var(--warning-border); }
  .segment-label .did .tooltip { visibility: hidden; position: absolute;
                                 bottom: 110%; left: 50%;
                                 transform: translateX(-50%);
                                 background: var(--tooltip-bg); color: var(--tooltip-fg);
                                 border: 1px solid var(--tooltip-border); font-size: 11px;
                                 padding: 3px 8px; border-radius: 4px;
                                 white-space: nowrap; z-index: 10; }
  .segment-label .did:hover .tooltip { visibility: visible; }

  .verdict-table { margin-top: 12px; border-top: 1px solid var(--border);
                   padding-top: 10px; overflow-x: auto; }
  .verdict-table table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .verdict-table th { color: var(--muted); text-align: left; padding: 5px 8px;
                      font-weight: 600; font-size: 11px;
                      letter-spacing: 0.03em; white-space: nowrap;
                      border-bottom: 1px solid var(--border); }
  .verdict-table td { padding: 4px 8px; font-family: var(--mono);
                      white-space: nowrap; vertical-align: top;
                      color: var(--text-soft); }
  .verdict-table td:last-child { white-space: normal; overflow-wrap: anywhere;
                                 min-width: 180px; }
  .verdict-table .pass td { color: var(--success); }
  .verdict-table .fail td { color: var(--danger); }

  .filter-bar { position: sticky; top: 0; z-index: 6; margin-bottom: 12px;
                display: flex; gap: 8px; flex-wrap: wrap; align-items: center;
                padding: 10px 12px; border: 1px solid var(--border);
                border-radius: var(--radius); background: var(--surface); }
  .filter-bar button { padding: 6px 14px; border: 1px solid var(--border);
                       background: var(--surface-2); color: var(--text-soft);
                       border-radius: var(--radius-sm); cursor: pointer;
                       font-size: 12px; font-weight: 600;
                       transition: border-color .15s ease, background .15s ease; }
  .filter-bar button.active { background: var(--accent-soft);
                              border-color: var(--accent);
                              color: var(--accent-strong); }
  .filter-bar button:hover { border-color: var(--border-strong);
                             background: var(--surface-3); }
  .filter-bar input { padding: 6px 12px; border: 1px solid var(--border);
                      background: var(--surface-2); color: var(--text);
                      border-radius: var(--radius-sm); font-size: 12px;
                      width: 240px; outline: none; }
  .filter-bar input:focus { border-color: var(--accent);
                            box-shadow: 0 0 0 3px var(--accent-soft); }
  .filter-bar input::placeholder { color: var(--placeholder); }
  .filter-bar .sep { color: var(--border-strong); margin: 0 4px; font-size: 12px; }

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
  .search-page-link { color: var(--accent-strong); text-decoration: none;
                      padding: 0 5px;
                      border: 1px solid var(--border); border-radius: 4px;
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
  .rc-head-actions { margin-left: auto; display: flex; align-items: center;
                     gap: 8px; flex-wrap: wrap; }
  .rc-toggle { padding: 6px 14px; border: 1px solid var(--border);
               background: var(--surface-2); color: var(--text-soft);
               border-radius: var(--radius-sm); cursor: pointer; font-size: 12px;
               font-weight: 600; }
  .rc-toggle:hover { border-color: var(--accent); color: var(--accent-strong); }
  .rc-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .rc-chart-card { background: var(--surface); border: 1px solid var(--border);
                   border-radius: var(--radius); margin-bottom: 10px;
                   overflow: hidden; }
  .rc-charts-body.hide-clean .rc-chart-card.clean-signal { display: none; }
  .rc-chart-header { display: flex; align-items: center; padding: 8px 16px;
                     background: var(--surface-2); cursor: pointer;
                     user-select: none; gap: 12px;
                     border-bottom: 1px solid var(--border-soft); }
  .rc-chart-header .id { font-weight: 700; font-size: 14px;
                         font-family: var(--mono); min-width: 64px;
                         color: var(--text); }
  .rc-chart-header .name { font-weight: 600; font-size: 14px; color: var(--text);
                           font-family: var(--mono); }
  .rc-chart-header .frame-name { font-size: 12px; color: var(--muted);
                                 font-family: var(--mono); }
  .rc-chart-header .stats { margin-left: auto; font-size: 12px; color: var(--muted); }
  .rc-chart-header .stats .err { color: var(--danger); font-weight: 700; }
  .rc-chart-header .stats .ok { color: var(--success); }
  .rc-chart-header .arrow { transition: transform .2s; font-size: 12px;
                            color: var(--muted); }
  .rc-chart-card.collapsed .rc-chart-body { display: none; }
  .rc-chart-card.collapsed .arrow { transform: rotate(-90deg); }
  .rc-chart-body { position: relative; padding: 10px 12px 4px;
                   background: var(--surface-2); }
  .rc-svg { width: 100%; height: auto; display: block; }
  .rc-line { fill: none; stroke: var(--data); stroke-width: 2;
             stroke-linejoin: miter; stroke-linecap: butt; }
  .rc-step-fail { stroke: var(--danger); stroke-width: 2.4; }
  .rc-err-band { fill: var(--danger); opacity: var(--band-opacity); }
  .rc-gap { stroke: var(--muted); stroke-width: 1.2; stroke-dasharray: 4 4; }
  .rc-sample-dot { fill: var(--data); stroke: var(--surface-2); stroke-width: 1; }
  .rc-sample-single { stroke-width: 2; }
  .rc-data { display: none; }
  .rc-grid { stroke: var(--grid); stroke-width: 1; }
  .rc-axis { stroke: var(--border-strong); stroke-width: 1; }
  .rc-tick { fill: var(--muted); font-size: 11px; font-family: var(--mono);
             font-variant-numeric: tabular-nums; }
  .rc-tick-dense { font-size: 11px; }
  .rc-threshold { stroke: var(--warning); stroke-width: 1;
                  stroke-dasharray: 5 4; }
  .rc-thr-label { fill: var(--warning); font-size: 11px;
                  font-family: var(--mono); }
  .rc-err-dot { fill: var(--danger); stroke: var(--surface-2); stroke-width: 2;
                cursor: default; }
  .rc-crosshair { stroke: var(--text-soft); stroke-width: 1; visibility: hidden; }
  .rc-readout { position: absolute; top: 16px; right: 20px; visibility: hidden;
                font-size: 11px; color: var(--text);
                background: var(--surface);
                border: 1px solid var(--border-strong);
                padding: 3px 8px; border-radius: var(--radius-sm);
                white-space: nowrap;
                max-width: 80%; overflow: hidden; text-overflow: ellipsis;
                font-family: var(--mono); pointer-events: none; }
  .rc-chart-note { font-size: 12px; color: var(--muted); padding: 2px 4px 6px;
                   font-family: var(--mono); }

  /* Embedded pagination */
  .report-note { background: var(--warning-soft);
                 border: 1px solid var(--warning-border); color: var(--warning);
                 border-radius: var(--radius); padding: 10px 16px;
                 margin-bottom: 16px; font-size: 13px; }
  .page-nav { background: var(--surface); border: 1px solid var(--border);
              border-radius: var(--radius); padding: 10px 16px;
              margin-bottom: 20px; font-size: 13px; color: var(--muted); }
  .page-nav a { color: var(--accent-strong); text-decoration: none; margin: 0 2px; }
  .page-nav a:hover { text-decoration: underline; }
  .page-nav .cur { color: var(--text); font-weight: 700; margin: 0 2px; }
  .page-nav .page-link { padding: 2px 9px; border: 1px solid var(--border);
                         background: var(--surface-2); color: var(--text-soft);
                         border-radius: var(--radius-sm); cursor: pointer;
                         font-size: 12px; }
  .page-nav .page-link:hover:not(:disabled) {
    border-color: var(--accent); color: var(--accent-strong); }
  .page-nav .page-link:disabled { opacity: 0.45; cursor: default; }
  .page-loading, .frame-loading { color: var(--muted); font-size: 13px;
                                  padding: 10px 0; }
  .page-jump { margin-left: 10px; white-space: nowrap; }
  .page-jump input { width: 64px; padding: 2px 6px; margin: 0 2px;
                     background: var(--surface-2); color: var(--text);
                     border: 1px solid var(--border); border-radius: 4px;
                     font-size: 12px; }
  .page-jump button { padding: 2px 10px; background: var(--surface-2);
                      color: var(--text-soft); border: 1px solid var(--border);
                      border-radius: var(--radius-sm); cursor: pointer;
                      font-size: 12px; }
  .page-jump button:hover { border-color: var(--accent); color: var(--accent-strong); }
  .split-notice { margin-left: 14px; color: var(--warning); font-size: 12px; }
  #framesStart { scroll-margin-top: 60px; }

  /* Screen-reader-only label for the search box (placeholder is not a label). */
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0;
             margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0);
             white-space: nowrap; border: 0; }
  .filter-bar button:focus-visible, .filter-bar input:focus-visible,
  .frame-header:focus-visible, .rc-chart-header:focus-visible,
  .page-nav button:focus-visible, .masthead-btn:focus-visible {
    outline: 2px solid var(--accent); outline-offset: 1px;
  }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      animation-duration: 0.01ms !important;
      animation-iteration-count: 1 !important;
      transition-duration: 0.01ms !important;
      scroll-behavior: auto !important;
    }
  }

  @media (max-width: 720px) {
    body { margin: 10px; }
    .report-masthead { flex-wrap: wrap; }
    .frame-header { flex-wrap: wrap; gap: 6px 12px; }
    .frame-header .stats { margin-left: 0; }
    .filter-bar input { width: 100%; }
    .verdict-banner { flex-wrap: wrap; gap: 4px 12px; }
  }

  /* The report is also a share/print artifact: flatten surfaces and keep the
     byte-highlight borders legible on paper, whatever theme is on screen. */
  @media print {
    :root, :root[data-theme='dark'] {
      color-scheme: light;
      --bg: #fff; --surface: #fff; --surface-2: #f5f8f6;
      --surface-3: #e4ebe8; --border: #bbb; --border-soft: #ddd;
      --border-strong: #999;
      --text: #111; --text-soft: #222; --muted: #444;
      --ink: #fff; --ink-border: #bbb; --ink-text: #111; --ink-soft: #333;
      --accent: #c2470c; --accent-strong: #9a3607; --accent-soft: #fbeadd;
      --accent-border: #dfb49c;
      --data: #0e6b62; --data-soft: #e8f1ef; --data-border: #bcd4d0;
      --success: #157a4a; --success-soft: #e3f2ea; --success-border: #a8d3bd;
      --danger: #b3261e; --danger-soft: #fbe8e6; --danger-border: #e7b5b1;
      --warning: #8a5a00; --warning-soft: #fbf1dc; --warning-border: #e6ce9c;
      --grid: #dde6e2; --band-opacity: 0.09;
      --tooltip-bg: #fff; --tooltip-fg: #111; --tooltip-border: #bbb;
      --ch0-bg: #e8f1ef; --ch0-fg: #0e6b62; --ch0-border: #bcd4d0;
      --ch1-bg: #fbf1dc; --ch1-fg: #7a4f00; --ch1-border: #e6ce9c;
      --ch2-bg: #ecebfa; --ch2-fg: #3f3185; --ch2-border: #cbc6ec;
      --ch3-bg: #e8eef6; --ch3-fg: #1f4c73; --ch3-border: #bccfe2;
      --hex-crc-pass-bg: #e8f4ec; --hex-crc-pass-border: #6aa98a;
      --hex-rc-fail-bg: #fdf2f0;
      --hex-both-pass-bg: #e0f1e7; --hex-both-fail-bg: #f9dedb;
    }
    body { background: #fff; color: #111; margin: 8mm; }
    .container { max-width: none; }
    .info-bar, .card, .frame-section, .rc-chart-card, .page-nav,
    .coverage, .search-summary, .report-note {
      background: #fff; color: #111; border: 1px solid #bbb;
      box-shadow: none;
    }
    .report-masthead { background: #fff; color: #111; border: 1px solid #bbb; }
    .report-masthead h1 { color: #111; }
    .report-sub { color: #333; }
    .masthead-btn { display: none !important; }
    .card .value, .card .label { color: #111; }
    .card.pass .value, .card.fail .value { color: #111; }
    .frame-header, .rc-chart-header, .rc-chart-body { background: #f1f3f2; color: #111; }
    .frame-header .id, .frame-header .name, .rc-chart-header .id,
    .rc-chart-header .name, .hex-legend-title { color: #111; }
    .frame-header .ts, .frame-header .stats, .coverage th, .coverage td,
    .coverage td.col-unverified, .verdict-table th, .hex-offset,
    .hex-legend, .rc-chart-header .stats { color: #333; }
    .filter-bar, .rc-readout, .rc-crosshair, .rc-toggle,
    .rc-head-actions { display: none !important; }
    .rc-charts-body { display: block !important; }
    .frame-section.collapsed .frame-body,
    .rc-chart-card.collapsed .rc-chart-body { display: block; }
    .frame-section.collapsed { content-visibility: visible; }
    .frame-section { break-inside: avoid; }
    .hex-byte { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .hex-byte.crc-pass { border-color: var(--hex-crc-pass-border); }
    .hex-byte.crc-fail { border-color: var(--danger); }
  }
"""
