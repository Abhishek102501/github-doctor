"""Standalone HTML dashboard for github-doctor v2.0.0.

Single self-contained document: no external assets, fonts, scripts, or
images. All untrusted GitHub text is HTML-escaped, URLs are validated
(http/https only), and the page works offline and degrades gracefully
without JavaScript (JS only enhances search/sort/filter/copy/theme).
Standard library only.
"""

from __future__ import annotations

import html
import math
import re
from typing import Any, Optional
from urllib.parse import urlparse

__all__ = ["render_html"]

TAGLINE = "Diagnose. Improve. Stand Out."
DISCLAIMER = (
    "This dashboard measures public GitHub presentation and documentation "
    "signals only. It is not a measure of developer skill."
)
_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; img-src data:; base-uri 'none'; "
    "form-action 'none'"
)


# ---------------------------------------------------------------------------
# Defensive helpers
# ---------------------------------------------------------------------------

def _d(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _l(value: Any) -> list:
    return value if isinstance(value, (list, tuple)) else []


def _s(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _num(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    return int(_num(value, float(default)))


def esc(value: Any) -> str:
    """Escape untrusted text for HTML content and attribute contexts."""
    return html.escape(_s(value), quote=True)


def safe_url(value: Any) -> Optional[str]:
    """Return the URL only if it is a well-formed http/https URL."""
    url = _s(value).strip()
    if not url or any(ch in url for ch in '<>"\' \t\r\n'):
        return None
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return url


def _link(label: Any, url: Any, css_class: str = "") -> str:
    href = safe_url(url)
    text = esc(label)
    if not href:
        return text
    cls = f' class="{esc(css_class)}"' if css_class else ""
    return (
        f'<a{cls} href="{esc(href)}" target="_blank" '
        f'rel="noopener noreferrer">{text}</a>'
    )


def _fmt_score(value: Any) -> str:
    return f"{_num(value):.1f}"


def _fmt_num(value: Any) -> str:
    n = _num(value)
    return str(int(n)) if n == int(n) else f"{n:.1f}"


def _pct_value(value: Any) -> float:
    n = _num(value)
    if 0 < n <= 1:
        n *= 100
    return max(0.0, min(100.0, n))


def _fmt_pct(value: Any) -> str:
    return f"{_pct_value(value):.0f}%"


def _username(result: dict) -> str:
    return (
        _s(_d(result.get("target")).get("username"))
        or _s(_d(result.get("profile")).get("login"))
        or "unknown"
    )


def _initials(name: Any, username: Any) -> str:
    source = _s(name).strip() or _s(username).strip() or "?"
    parts = [p for p in re.split(r"[\s._-]+", source) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return source[:2].upper()


def _repos(result: dict) -> list[dict]:
    return [_d(r) for r in _l(result.get("repositories"))]


def _recs(result: dict) -> list[dict]:
    return [_d(r) for r in _l(result.get("recommendations"))]


_PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "informational": 4}


def _sorted_recs(recs: list[dict]) -> list[dict]:
    return sorted(recs, key=lambda r: (
        _PRIORITY_ORDER.get(_s(r.get("priority")).lower(), 5),
        -_num(r.get("potential_impact")),
        _s(r.get("title")).lower(),
    ))


def _quick_win_recs(result: dict) -> list[dict]:
    by_id = {_s(r.get("id")): r for r in _recs(result) if r.get("id")}
    out = []
    for item in _l(result.get("quick_wins")):
        if isinstance(item, dict):
            out.append(item)
        elif _s(item) in by_id:
            out.append(by_id[_s(item)])
    return out


def _repo_status(repo: dict) -> tuple[str, str]:
    """(filter key, label) derived from score and failing checks."""
    checks = [_d(c) for c in _l(repo.get("checks"))]
    fails = sum(1 for c in checks if _s(c.get("status")).lower() == "fail")
    score = _num(repo.get("score"))
    if repo.get("archived"):
        return "archived", "Archived"
    if score >= 80 and fails == 0:
        return "healthy", "Healthy"
    if score < 50 or fails >= 3:
        return "critical", "Needs attention"
    return "needs-work", "Needs work"


def _top_issue(repo: dict) -> str:
    checks = [_d(c) for c in _l(repo.get("checks"))]
    bad = [c for c in checks if _s(c.get("status")).lower() in ("fail", "warn")]
    if bad:
        bad.sort(key=lambda c: (
            0 if _s(c.get("status")).lower() == "fail" else 1,
            -_num(c.get("points_possible")),
        ))
        return _s(bad[0].get("label")) or _s(bad[0].get("id")) or "Issue found"
    if checks:
        return "No issues found"
    if not _s(repo.get("description")):
        return "Missing description"
    if _d(repo.get("documentation")).get("readme_exists") is False:
        return "Missing README"
    return "—"


def _bar(pct: float, label: str) -> str:
    pct = max(0.0, min(100.0, pct))
    tone = "good" if pct >= 75 else "mid" if pct >= 45 else "bad"
    return (
        f'<div class="bar" role="img" aria-label="{esc(label)}: {pct:.0f}%">'
        f'<span class="bar-fill {tone}" style="width:{pct:.1f}%"></span></div>'
    )


def _score_ring(score: Any, grade: Any) -> str:
    value = max(0.0, min(100.0, _num(score)))
    radius = 52
    circumference = 2 * math.pi * radius
    offset = circumference * (1 - value / 100.0)
    return f"""
<svg class="ring" viewBox="0 0 128 128" role="img"
     aria-label="Overall score {_fmt_score(value)} out of 100, grade {esc(grade) or '-'}">
  <circle class="ring-track" cx="64" cy="64" r="{radius}"></circle>
  <circle class="ring-value" cx="64" cy="64" r="{radius}"
          stroke-dasharray="{circumference:.1f}"
          stroke-dashoffset="{offset:.1f}"></circle>
  <text class="ring-score" x="64" y="62" text-anchor="middle">{_fmt_score(value)}</text>
  <text class="ring-grade" x="64" y="84" text-anchor="middle">Grade {esc(grade) or '-'}</text>
</svg>"""


_LOGO_SVG = """
<svg class="logo" viewBox="0 0 48 48" role="img" aria-label="GitHub Doctor logo">
  <circle cx="24" cy="24" r="21" fill="none" stroke="currentColor" stroke-width="3"/>
  <path d="M10 24h8l3-8 5 16 3-8h9" fill="none" stroke="currentColor"
        stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""


_CSS = """
:root{
  --bg:#0B1020; --bg2:#111827; --card:#151D2E; --card2:#1B2740;
  --accent:#8B5CF6; --accent2:#22D3EE; --success:#10B981;
  --warning:#F59E0B; --danger:#EF4444; --text:#F8FAFC;
  --muted:#94A3B8; --border:#26334D; --chip:#1E293B;
  --shadow:0 10px 30px rgba(0,0,0,.35);
}
html[data-theme="light"]{
  --bg:#F4F6FB; --bg2:#E9EEF7; --card:#FFFFFF; --card2:#F1F5F9;
  --accent:#7C3AED; --accent2:#0891B2; --success:#059669;
  --warning:#D97706; --danger:#DC2626; --text:#0F172A;
  --muted:#52627A; --border:#D5DEEC; --chip:#E2E8F0;
  --shadow:0 10px 30px rgba(15,23,42,.10);
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:linear-gradient(180deg,var(--bg),var(--bg2));
  color:var(--text);font-family:system-ui,-apple-system,"Segoe UI",Roboto,
  Helvetica,Arial,sans-serif;line-height:1.55}
a{color:var(--accent2)}
a:hover{text-decoration:underline}
:focus-visible{outline:3px solid var(--accent2);outline-offset:2px;border-radius:4px}
.skip-link{position:absolute;left:-9999px;top:0;background:var(--accent);
  color:#fff;padding:.6rem 1rem;z-index:10}
.skip-link:focus{left:0}
.wrap{max-width:1120px;margin:0 auto;padding:1.25rem 1rem 3rem}
.hero{display:flex;flex-wrap:wrap;gap:1.5rem;align-items:center;
  background:var(--card);border:1px solid var(--border);border-radius:20px;
  padding:1.75rem;box-shadow:var(--shadow);margin-bottom:1.25rem}
.brand{display:flex;align-items:center;gap:.75rem;color:var(--accent)}
.logo{width:44px;height:44px;flex:none}
.brand-name{font-weight:800;letter-spacing:.12em;font-size:1.05rem;color:var(--text)}
.tagline{color:var(--muted);font-size:.9rem}
.hero-main{flex:1 1 320px;min-width:260px}
.hero h1{margin:.4rem 0 .2rem;font-size:2rem;line-height:1.15;overflow-wrap:anywhere}
.avatar{width:72px;height:72px;border-radius:50%;flex:none;display:flex;
  align-items:center;justify-content:center;font-size:1.6rem;font-weight:800;
  color:#fff;background:linear-gradient(135deg,var(--accent),var(--accent2))}
.hero-id{display:flex;gap:1rem;align-items:center}
.bio{color:var(--muted);margin:.35rem 0;overflow-wrap:anywhere}
.meta{color:var(--muted);font-size:.92rem;display:flex;flex-wrap:wrap;gap:.4rem 1rem}
.chips{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.8rem}
.chip{background:var(--chip);border:1px solid var(--border);border-radius:999px;
  padding:.25rem .75rem;font-size:.85rem}
.chip strong{color:var(--accent2)}
.hero-score{text-align:center;flex:none}
.ring{width:150px;height:150px;transform:rotate(-90deg)}
.ring-track{fill:none;stroke:var(--border);stroke-width:11}
.ring-value{fill:none;stroke:var(--accent);stroke-width:11;stroke-linecap:round}
.ring-score{fill:var(--text);font-size:30px;font-weight:800;transform:rotate(90deg);
  transform-origin:64px 64px}
.ring-grade{fill:var(--muted);font-size:13px;transform:rotate(90deg);
  transform-origin:64px 64px}
.theme-toggle{margin-left:auto;background:var(--chip);color:var(--text);
  border:1px solid var(--border);border-radius:999px;padding:.45rem 1rem;
  cursor:pointer;font:inherit;font-size:.9rem}
.theme-toggle:hover{border-color:var(--accent)}
section.card{background:var(--card);border:1px solid var(--border);
  border-radius:18px;padding:1.5rem;margin-bottom:1.25rem;box-shadow:var(--shadow)}
section.card h2{margin:0 0 1rem;font-size:1.35rem}
section.card h3{margin:1.1rem 0 .5rem}
.muted{color:var(--muted)}
.grid{display:grid;gap:1rem}
.grid.stats{grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}
.grid.projects{grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
.stat{background:var(--card2);border:1px solid var(--border);border-radius:14px;
  padding:1rem;text-align:center}
.stat .num{font-size:1.7rem;font-weight:800;color:var(--accent2)}
.stat .lbl{color:var(--muted);font-size:.88rem}
.bar{background:var(--chip);border-radius:999px;height:12px;overflow:hidden;flex:1}
.bar-fill{display:block;height:100%;border-radius:999px;background:var(--accent)}
.bar-fill.good{background:var(--success)}
.bar-fill.mid{background:var(--warning)}
.bar-fill.bad{background:var(--danger)}
.cat-row{display:flex;align-items:center;gap:1rem;padding:.45rem 0}
.cat-row .cat-label{flex:0 0 190px;overflow-wrap:anywhere}
.cat-row .cat-pts{flex:0 0 92px;text-align:right;color:var(--muted)}
.lang-row{display:flex;align-items:center;gap:1rem;padding:.35rem 0}
.lang-row .lang-name{flex:0 0 150px;overflow-wrap:anywhere}
.lang-row .lang-count{flex:0 0 70px;text-align:right;color:var(--muted)}
.controls{display:flex;flex-wrap:wrap;gap:.75rem;margin-bottom:1rem}
.controls label{font-size:.9rem;color:var(--muted);display:flex;
  flex-direction:column;gap:.25rem}
input[type="search"],select{background:var(--bg2);color:var(--text);
  border:1px solid var(--border);border-radius:10px;padding:.55rem .8rem;font:inherit}
.table-scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:.95rem}
th,td{text-align:left;padding:.6rem .5rem;border-bottom:1px solid var(--border);
  vertical-align:top}
th{color:var(--accent2);white-space:nowrap}
th button{background:none;border:0;color:inherit;font:inherit;font-weight:700;
  cursor:pointer;padding:0}
td.num,th.num{text-align:right}
.badge{display:inline-block;border-radius:999px;padding:.12rem .6rem;
  font-size:.8rem;font-weight:700;border:1px solid var(--border);background:var(--chip)}
.badge.healthy{color:var(--success)} .badge.needs-work{color:var(--warning)}
.badge.critical{color:var(--danger)} .badge.archived{color:var(--muted)}
.badge.p-critical,.badge.p-high{color:var(--danger)}
.badge.p-medium{color:var(--warning)} .badge.p-low{color:var(--accent2)}
.badge.p-informational{color:var(--muted)}
details{margin-top:.35rem}
summary{cursor:pointer;color:var(--accent2);font-size:.9rem}
.project{background:var(--card2);border:1px solid var(--border);
  border-radius:14px;padding:1.1rem}
.project h3{margin:.1rem 0 .4rem;overflow-wrap:anywhere}
.rec{border:1px solid var(--border);border-radius:14px;padding:1rem 1.1rem;
  margin-bottom:.9rem;background:var(--card2)}
.rec-head{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.rec-head h3{margin:0;flex:1 1 260px;overflow-wrap:anywhere}
.copy-btn{background:var(--accent);color:#fff;border:0;border-radius:10px;
  padding:.45rem .9rem;cursor:pointer;font:inherit;font-size:.88rem}
.copy-btn:hover{filter:brightness(1.12)}
.copy-source{display:none}
ol.steps{margin:.4rem 0 .4rem 1.2rem;padding:0}
.checklist{list-style:none;margin:0;padding:0}
.checklist li{padding:.45rem 0;border-bottom:1px solid var(--border)}
.status{font-weight:800;margin-right:.5rem}
.status.pass{color:var(--success)} .status.warn{color:var(--warning)}
.status.fail{color:var(--danger)} .status.not_assessed{color:var(--muted)}
.roadmap{display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.day{background:var(--card2);border:1px solid var(--border);border-radius:14px;padding:1rem}
.day h3{margin:.1rem 0 .5rem;color:var(--accent2)}
footer{color:var(--muted);text-align:center;padding:1.5rem 1rem;font-size:.9rem}
.empty{color:var(--muted)}
@media (max-width:640px){
  .cat-row .cat-label{flex-basis:120px}
  .lang-row .lang-name{flex-basis:100px}
  .hero h1{font-size:1.55rem}
  .theme-toggle{margin-left:0}
}
@media (prefers-reduced-motion:reduce){
  html{scroll-behavior:auto}
  *{transition:none !important;animation:none !important}
}
@media print{
  :root{--bg:#fff;--bg2:#fff;--card:#fff;--card2:#fff;--text:#111;
    --muted:#444;--border:#bbb;--chip:#eee;--accent2:#0369a1;--shadow:none}
  body{background:#fff;color:#111}
  .controls,.theme-toggle,.copy-btn,.skip-link{display:none !important}
  section.card,.hero,.project,.rec,.day,.stat{break-inside:avoid;box-shadow:none}
  a{color:#111;text-decoration:none}
}
"""

_THEME_SCRIPT = """
(function(){try{var t=window.localStorage.getItem('github-doctor-theme');
if(t==='light'||t==='dark'){document.documentElement.setAttribute('data-theme',t);}}
catch(e){}})();
"""

_SCRIPT = """
(function(){
  'use strict';
  var toggle=document.getElementById('theme-toggle');
  if(toggle){toggle.addEventListener('click',function(){
    var next=document.documentElement.getAttribute('data-theme')==='light'?'dark':'light';
    document.documentElement.setAttribute('data-theme',next);
    toggle.setAttribute('aria-pressed',next==='light'?'true':'false');
    try{window.localStorage.setItem('github-doctor-theme',next);}catch(e){}
  });}

  var search=document.getElementById('repo-search');
  var statusFilter=document.getElementById('repo-status');
  var tbody=document.getElementById('repo-tbody');
  function filterRepos(){
    if(!tbody){return;}
    var q=search?search.value.toLowerCase():'';
    var st=statusFilter?statusFilter.value:'all';
    var rows=tbody.querySelectorAll('tr[data-name]');
    rows.forEach(function(row){
      var show=row.getAttribute('data-name').indexOf(q)!==-1 &&
        (st==='all'||row.getAttribute('data-status')===st);
      row.style.display=show?'':'none';
    });
  }
  if(search){search.addEventListener('input',filterRepos);}
  if(statusFilter){statusFilter.addEventListener('change',filterRepos);}

  document.querySelectorAll('th button[data-sort]').forEach(function(btn){
    btn.addEventListener('click',function(){
      if(!tbody){return;}
      var key=btn.getAttribute('data-sort');
      var numeric=btn.getAttribute('data-type')==='number';
      var th=btn.closest('th');
      var dir=th.getAttribute('aria-sort')==='ascending'?-1:1;
      document.querySelectorAll('th[aria-sort]').forEach(function(h){
        h.removeAttribute('aria-sort');});
      th.setAttribute('aria-sort',dir===1?'ascending':'descending');
      var rows=Array.prototype.slice.call(tbody.querySelectorAll('tr[data-name]'));
      rows.sort(function(a,b){
        var va=a.getAttribute('data-'+key)||'',vb=b.getAttribute('data-'+key)||'';
        if(numeric){return (parseFloat(va)-parseFloat(vb))*dir;}
        return va.localeCompare(vb)*dir;
      });
      rows.forEach(function(row){tbody.appendChild(row);});
    });
  });

  var priFilter=document.getElementById('rec-priority');
  var catFilter=document.getElementById('rec-category');
  function filterRecs(){
    var p=priFilter?priFilter.value:'all';
    var c=catFilter?catFilter.value:'all';
    document.querySelectorAll('.rec[data-priority]').forEach(function(card){
      var show=(p==='all'||card.getAttribute('data-priority')===p)&&
        (c==='all'||card.getAttribute('data-category')===c);
      card.style.display=show?'':'none';
    });
  }
  if(priFilter){priFilter.addEventListener('change',filterRecs);}
  if(catFilter){catFilter.addEventListener('change',filterRecs);}

  document.querySelectorAll('.copy-btn').forEach(function(btn){
    btn.addEventListener('click',function(){
      var sourceEl=document.getElementById(btn.getAttribute('data-copy-target'));
      if(!sourceEl){return;}
      var text=sourceEl.textContent;
      function done(){var old=btn.textContent;btn.textContent='Copied';
        setTimeout(function(){btn.textContent=old;},1600);}
      if(navigator.clipboard&&navigator.clipboard.writeText){
        navigator.clipboard.writeText(text).then(done,function(){fallback();});
      }else{fallback();}
      function fallback(){
        var ta=document.createElement('textarea');
        ta.value=text;ta.setAttribute('readonly','');
        ta.style.position='absolute';ta.style.left='-9999px';
        document.body.appendChild(ta);ta.select();
        try{document.execCommand('copy');done();}catch(e){}
        document.body.removeChild(ta);
      }
    });
  });
})();
"""


def render_html(result: dict, *, top: int = 5) -> str:
    result = _d(result)
    top = max(0, _int(top, 5))
    profile = _d(result.get("profile"))
    score = _d(result.get("score"))
    portfolio = _d(result.get("portfolio"))
    recruiter = _d(result.get("recruiter"))
    scan = _d(result.get("scan"))
    repos = _repos(result)
    recs = _sorted_recs(_recs(result))
    user = _username(result)
    name = _s(profile.get("name"))
    generated = _s(result.get("generated_at"))
    potential = _d(score.get("potential"))
    parts: list[str] = []

    parts.append("<!DOCTYPE html>")
    parts.append('<html lang="en" data-theme="dark">')
    parts.append("<head>")
    parts.append('<meta charset="utf-8">')
    parts.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    # _CSP is a trusted constant containing no double quotes.
    parts.append(f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">')
    parts.append(f"<title>GitHub Doctor — @{esc(user)}</title>")
    parts.append(f"<style>{_CSS}</style>")
    parts.append(f"<script>{_THEME_SCRIPT}</script>")
    parts.append("</head>")
    parts.append("<body>")
    parts.append('<a class="skip-link" href="#main">Skip to main content</a>')
    parts.append('<div class="wrap">')

    # Hero ------------------------------------------------------------------
    meta_bits = []
    if profile.get("location"):
        meta_bits.append(f"<span>{esc(profile.get('location'))}</span>")
    if profile.get("website"):
        meta_bits.append(f"<span>{_link(profile.get('website'), profile.get('website'))}</span>")
    if profile.get("email"):
        meta_bits.append(f"<span>{esc(profile.get('email'))}</span>")
    if profile.get("twitter"):
        meta_bits.append(f"<span>@{esc(_s(profile.get('twitter')).lstrip('@'))}</span>")
    for link in _l(profile.get("social_links")):
        if safe_url(link):
            meta_bits.append(f"<span>{_link(link, link)}</span>")
    chips = [
        f'<span class="chip">Grade <strong>{esc(score.get("grade")) or "-"}</strong></span>',
        f'<span class="chip">Coverage <strong>{_fmt_pct(score.get("coverage"))}</strong></span>',
    ]
    if potential:
        chips.append(
            f'<span class="chip">Potential <strong>{_fmt_score(potential.get("value"))}'
            f' (+{_fmt_score(potential.get("gain"))})</strong></span>'
        )
    if generated:
        chips.append(f'<span class="chip">Scanned <strong>{esc(generated[:10])}</strong></span>')
    if scan.get("partial"):
        chips.append('<span class="chip">Partial scan</span>')

    parts.append('<header class="hero">')
    parts.append('<div class="hero-main">')
    parts.append(
        f'<div class="brand">{_LOGO_SVG}<div>'
        f'<div class="brand-name">GITHUB DOCTOR</div>'
        f'<div class="tagline">{esc(TAGLINE)}</div></div>'
        f'<button type="button" class="theme-toggle" id="theme-toggle" '
        f'aria-pressed="false" aria-label="Toggle light or dark theme">'
        f'Toggle theme</button></div>'
    )
    parts.append(
        f'<div class="hero-id"><div class="avatar" aria-hidden="true">'
        f'{esc(_initials(name, user))}</div><div>'
        f'<h1>{esc(name) if name else "@" + esc(user)}</h1>'
        f'<div class="muted">@{esc(user)}</div></div></div>'
    )
    if profile.get("bio"):
        parts.append(f'<p class="bio">{esc(profile.get("bio"))}</p>')
    if meta_bits:
        parts.append(f'<div class="meta">{"".join(meta_bits)}</div>')
    parts.append(f'<div class="chips">{"".join(chips)}</div>')
    parts.append("</div>")
    parts.append(
        f'<div class="hero-score">{_score_ring(score.get("value"), score.get("grade"))}'
        f'<div class="muted">Overall score</div></div>'
    )
    parts.append("</header>")

    parts.append('<main id="main">')

    # Executive summary -------------------------------------------------------
    urgent = [r for r in recs if _s(r.get("priority")).lower() in ("critical", "high")]
    wins = _quick_win_recs(result)
    summary_sentences = [
        f"@{user} scores {_fmt_score(score.get('value'))}/100 "
        f"(grade {_s(score.get('grade')) or '-'}) across "
        f"{_int(portfolio.get('total')) or len(repos)} assessed repositories, "
        f"with {_fmt_pct(score.get('coverage'))} scoring coverage."
    ]
    if potential and _num(potential.get("gain")) > 0:
        summary_sentences.append(
            f"Fixing the recommendations below could lift the score toward "
            f"{_fmt_score(potential.get('value'))}/100 "
            f"(+{_fmt_score(potential.get('gain'))})."
        )
    if urgent:
        summary_sentences.append(
            f"{len(urgent)} critical/high-priority item(s) deserve attention first; "
            f"{len(wins)} quick win(s) can be done in minutes."
        )
    elif recs:
        summary_sentences.append("No critical or high-priority issues were found.")
    else:
        summary_sentences.append("No recommendations were generated for this scan.")
    parts.append('<section class="card" aria-labelledby="summary-h">')
    parts.append('<h2 id="summary-h">Executive summary</h2>')
    parts.append(f"<p>{esc(' '.join(summary_sentences))}</p>")
    parts.append(f'<p class="muted">{esc(DISCLAIMER)}</p>')
    parts.append("</section>")

    # Overall health ----------------------------------------------------------
    cats = [_d(c) for c in _l(score.get("categories"))]
    parts.append('<section class="card" aria-labelledby="health-h">')
    parts.append('<h2 id="health-h">Overall health</h2>')
    if cats:
        for cat in cats:
            label = _s(cat.get("label")) or _s(cat.get("id")) or "Category"
            if cat.get("assessed") is False:
                parts.append(
                    f'<div class="cat-row"><span class="cat-label">{esc(label)}</span>'
                    f'<span class="muted">Not assessed</span></div>'
                )
                continue
            pts, mx = _num(cat.get("points")), _num(cat.get("max_points"))
            pct = pts / mx * 100 if mx else 0.0
            parts.append(
                f'<div class="cat-row"><span class="cat-label">{esc(label)}</span>'
                f'{_bar(pct, label)}'
                f'<span class="cat-pts">{_fmt_num(pts)}/{_fmt_num(mx)}</span></div>'
            )
            evidence = [_s(e) for e in _l(cat.get("evidence")) if _s(e)]
            if evidence:
                items = "".join(f"<li>{esc(e)}</li>" for e in evidence)
                parts.append(
                    f"<details><summary>Evidence for {esc(label)}</summary>"
                    f"<ul>{items}</ul></details>"
                )
    else:
        parts.append('<p class="empty">No category breakdown was assessed.</p>')
    parts.append(
        f'<p class="muted">Coverage {_fmt_pct(score.get("coverage"))} of scoring '
        f'signals were assessed. Unassessed signals are excluded rather than '
        f'counted as failures (scoring version '
        f'{esc(result.get("scoring_version")) or "2.0"}).</p>'
    )
    parts.append("</section>")

    # Repository analytics ------------------------------------------------------
    parts.append('<section class="card" aria-labelledby="analytics-h">')
    parts.append('<h2 id="analytics-h">Repository analytics</h2>')
    stat_defs = [
        ("total", "Repositories"), ("original", "Original"), ("forks", "Forks"),
        ("archived", "Archived"), ("documented", "Documented"),
        ("with_demo", "With demo"), ("with_description", "With description"),
        ("with_license", "With license"),
    ]
    stat_cards = "".join(
        f'<div class="stat"><div class="num">{_int(portfolio.get(key))}</div>'
        f'<div class="lbl">{esc(label)}</div></div>'
        for key, label in stat_defs if portfolio.get(key) is not None
    )
    if stat_cards:
        parts.append(f'<div class="grid stats">{stat_cards}</div>')
    langs = [_d(x) for x in _l(portfolio.get("languages"))]
    if langs:
        parts.append("<h3>Languages</h3>")
        max_repos = max((_int(x.get("repos")) for x in langs), default=1) or 1
        for lang in langs:
            lname = _s(lang.get("language")) or "Unknown"
            count = _int(lang.get("repos"))
            parts.append(
                f'<div class="lang-row"><span class="lang-name">{esc(lname)}</span>'
                f'{_bar(count / max_repos * 100, lname)}'
                f'<span class="lang-count">{count} repo(s)</span></div>'
            )
    dupes = _l(portfolio.get("possible_duplicates"))
    if dupes:
        parts.append("<h3>Possible duplicates</h3><ul>")
        for pair in dupes:
            names = [_s(n) for n in _l(pair)]
            if len(names) >= 2:
                parts.append(f"<li>{esc(names[0])} / {esc(names[1])}</li>")
        parts.append("</ul>")
    if not stat_cards and not langs:
        parts.append('<p class="empty">No repository analytics were assessed.</p>')
    parts.append("</section>")

    # Repository table ----------------------------------------------------------
    parts.append('<section class="card" aria-labelledby="repos-h">')
    parts.append('<h2 id="repos-h">Repositories</h2>')
    if not repos:
        parts.append('<p class="empty">No repositories were assessed in this scan.</p>')
    else:
        parts.append(
            '<div class="controls">'
            '<label>Search repositories'
            '<input type="search" id="repo-search" '
            'placeholder="Filter by name, language, topic..." '
            'aria-label="Search repositories"></label>'
            '<label>Status'
            '<select id="repo-status" aria-label="Filter repositories by status">'
            '<option value="all">All statuses</option>'
            '<option value="healthy">Healthy</option>'
            '<option value="needs-work">Needs work</option>'
            '<option value="critical">Needs attention</option>'
            '<option value="archived">Archived</option>'
            '</select></label></div>'
        )
        parts.append('<div class="table-scroll"><table>')
        parts.append(
            "<thead><tr>"
            '<th scope="col"><button type="button" data-sort="name">Repository</button></th>'
            '<th scope="col"><button type="button" data-sort="language">Language</button></th>'
            '<th scope="col" class="num"><button type="button" data-sort="score" '
            'data-type="number">Score</button></th>'
            '<th scope="col" class="num"><button type="button" data-sort="stars" '
            'data-type="number">Stars</button></th>'
            '<th scope="col">Status</th><th scope="col">Top issue</th>'
            "</tr></thead>"
        )
        parts.append('<tbody id="repo-tbody">')
        ordered = sorted(repos, key=lambda r: (-_num(r.get("score")), _s(r.get("name")).lower()))
        for repo in ordered:
            status_key, status_label = _repo_status(repo)
            rname = _s(repo.get("name")) or _s(repo.get("full_name")) or "?"
            topics = [_s(t) for t in _l(repo.get("topics")) if _s(t)]
            search_blob = " ".join(
                [rname, _s(repo.get("language")), _s(repo.get("description"))] + topics
            ).lower()
            detail_bits = []
            if repo.get("description"):
                detail_bits.append(f"<p>{esc(repo.get('description'))}</p>")
            if topics:
                detail_bits.append(
                    "<p>Topics: " + ", ".join(esc(t) for t in topics) + "</p>"
                )
            if repo.get("homepage"):
                if safe_url(repo.get("homepage")):
                    detail_bits.append(
                        f"<p>Demo/homepage: {_link(repo.get('homepage'), repo.get('homepage'))}</p>"
                    )
                else:
                    detail_bits.append("<p>Demo/homepage: link omitted (unsupported URL)</p>")
            doc = _d(repo.get("documentation"))
            if doc:
                detail_bits.append(
                    f"<p>README: {'present' if doc.get('readme_exists') else 'missing'}"
                    f" ({_int(doc.get('readme_length'))} chars)</p>"
                )
            checks = [_d(c) for c in _l(repo.get("checks"))]
            if checks:
                items = []
                for check in checks:
                    st = _s(check.get("status")).lower() or "not_assessed"
                    glyph = {"pass": "✔", "warn": "▲", "fail": "✖"}.get(st, "○")
                    line = f"{glyph} {_s(check.get('label')) or _s(check.get('id'))}"
                    if check.get("evidence"):
                        line += f" — {_s(check.get('evidence'))}"
                    items.append(f"<li>{esc(line)}</li>")
                detail_bits.append(f"<ul>{''.join(items)}</ul>")
            detail = (
                f"<details><summary>Details</summary>{''.join(detail_bits)}</details>"
                if detail_bits else ""
            )
            parts.append(
                f'<tr data-name="{esc(search_blob)}" data-status="{esc(status_key)}" '
                f'data-language="{esc(_s(repo.get("language")).lower())}" '
                f'data-score="{_num(repo.get("score")):.2f}" '
                f'data-stars="{_int(repo.get("stars"))}">'
                f"<td>{_link(rname, repo.get('url'))}{detail}</td>"
                f"<td>{esc(repo.get('language')) or '—'}</td>"
                f'<td class="num">{_fmt_score(repo.get("score"))} '
                f'({esc(repo.get("grade")) or "-"})</td>'
                f'<td class="num">{_int(repo.get("stars"))}</td>'
                f'<td><span class="badge {esc(status_key)}">{esc(status_label)}</span></td>'
                f"<td>{esc(_top_issue(repo))}</td></tr>"
            )
        parts.append("</tbody></table></div>")
    parts.append("</section>")

    # Best projects -------------------------------------------------------------
    by_name = {_s(r.get("name")): r for r in repos}
    showcase_names = [_s(n) for n in _l(portfolio.get("top_showcase")) if _s(n)]
    best = [by_name[n] for n in showcase_names if n in by_name]
    if not best and repos:
        best = sorted(repos, key=lambda r: -_num(r.get("score")))[:top]
    parts.append('<section class="card" aria-labelledby="best-h">')
    parts.append('<h2 id="best-h">Best projects</h2>')
    if not best:
        parts.append('<p class="empty">No showcase projects identified yet.</p>')
    else:
        parts.append('<div class="grid projects">')
        for repo in best[: max(top, 1)]:
            rname = _s(repo.get("name")) or "?"
            reasons = [_s(x) for x in _l(_d(repo.get("showcase")).get("reasons")) if _s(x)]
            parts.append('<article class="project">')
            parts.append(f"<h3>{_link(rname, repo.get('url'))}</h3>")
            if repo.get("description"):
                parts.append(f"<p>{esc(repo.get('description'))}</p>")
            meta = []
            if repo.get("language"):
                meta.append(esc(repo.get("language")))
            meta.append(f"★ {_int(repo.get('stars'))}")
            meta.append(f"Score {_fmt_score(repo.get('score'))}")
            parts.append(f'<p class="muted">{" · ".join(meta)}</p>')
            if reasons:
                parts.append(
                    "<ul>" + "".join(f"<li>{esc(r)}</li>" for r in reasons) + "</ul>"
                )
            if safe_url(repo.get("homepage")):
                parts.append(f"<p>{_link('Live demo', repo.get('homepage'))}</p>")
            parts.append("</article>")
        parts.append("</div>")
    parts.append("</section>")

    # Recommendations -------------------------------------------------------------
    parts.append('<section class="card" aria-labelledby="recs-h">')
    parts.append('<h2 id="recs-h">Recommendations</h2>')
    if not recs:
        parts.append('<p class="empty">No recommendations — looking healthy.</p>')
    else:
        priorities = sorted(
            {_s(r.get("priority")) for r in recs if _s(r.get("priority"))},
            key=lambda p: _PRIORITY_ORDER.get(p.lower(), 5),
        )
        categories = sorted({_s(r.get("category")) for r in recs if _s(r.get("category"))})
        pri_options = "".join(
            f'<option value="{esc(p.lower())}">{esc(p)}</option>' for p in priorities
        )
        cat_options = "".join(
            f'<option value="{esc(c.lower())}">{esc(c)}</option>' for c in categories
        )
        parts.append(
            '<div class="controls">'
            '<label>Priority<select id="rec-priority" '
            'aria-label="Filter recommendations by priority">'
            f'<option value="all">All priorities</option>{pri_options}</select></label>'
            '<label>Category<select id="rec-category" '
            'aria-label="Filter recommendations by category">'
            f'<option value="all">All categories</option>{cat_options}</select></label>'
            "</div>"
        )
        for idx, rec in enumerate(recs):
            priority = _s(rec.get("priority")) or "Medium"
            category = _s(rec.get("category"))
            title = _s(rec.get("title")) or _s(rec.get("id")) or "Recommendation"
            steps = [_s(s) for s in _l(rec.get("fix_steps")) if _s(s)]
            affected = [_s(a) for a in _l(rec.get("affected_repositories")) if _s(a)]
            copy_lines = [title]
            if rec.get("evidence"):
                copy_lines.append(f"Evidence: {_s(rec.get('evidence'))}")
            if steps:
                copy_lines.append("Fix steps:")
                copy_lines.extend(f"{i}. {s}" for i, s in enumerate(steps, 1))
            parts.append(
                f'<article class="rec" data-priority="{esc(priority.lower())}" '
                f'data-category="{esc(category.lower())}">'
            )
            parts.append(
                f'<div class="rec-head">'
                f'<span class="badge p-{esc(priority.lower())}">{esc(priority)}</span>'
                + (f'<span class="badge">{esc(category)}</span>' if category else "")
                + f"<h3>{esc(title)}</h3>"
                f'<button type="button" class="copy-btn" '
                f'data-copy-target="copy-{idx}" '
                f'aria-label="Copy instructions for {esc(title)}">'
                f"Copy instructions</button></div>"
            )
            meta = []
            if rec.get("effort"):
                meta.append(f"Effort: {esc(rec.get('effort'))}")
            if rec.get("potential_impact") is not None:
                meta.append(f"Potential impact: +{_fmt_num(rec.get('potential_impact'))}")
            if rec.get("confidence"):
                meta.append(f"Confidence: {esc(rec.get('confidence'))}")
            if meta:
                parts.append(f'<p class="muted">{" · ".join(meta)}</p>')
            parts.append("<details><summary>Evidence and fix steps</summary>")
            if rec.get("evidence"):
                parts.append(f"<p><strong>Evidence:</strong> {esc(rec.get('evidence'))}</p>")
            if rec.get("why"):
                parts.append(f"<p><strong>Why it matters:</strong> {esc(rec.get('why'))}</p>")
            if affected:
                parts.append(
                    "<p><strong>Affected:</strong> "
                    + ", ".join(esc(a) for a in affected) + "</p>"
                )
            if steps:
                parts.append(
                    '<ol class="steps">'
                    + "".join(f"<li>{esc(s)}</li>" for s in steps) + "</ol>"
                )
            if safe_url(rec.get("docs_url")):
                parts.append(f"<p>{_link('Reference documentation', rec.get('docs_url'))}</p>")
            parts.append("</details>")
            parts.append(
                f'<pre class="copy-source" id="copy-{idx}" aria-hidden="true">'
                f'{esc(chr(10).join(copy_lines))}</pre>'
            )
            parts.append("</article>")
    parts.append("</section>")

    # Quick wins ------------------------------------------------------------------
    parts.append('<section class="card" aria-labelledby="wins-h">')
    parts.append('<h2 id="wins-h">Quick wins</h2>')
    if wins:
        parts.append("<ul>")
        for rec in wins:
            effort = f' <span class="muted">({esc(rec.get("effort"))})</span>' if rec.get("effort") else ""
            parts.append(
                f"<li>{esc(rec.get('title') or rec.get('id'))}{effort}</li>"
            )
        parts.append("</ul>")
    else:
        parts.append('<p class="empty">No quick wins identified.</p>')
    parts.append("</section>")

    # Recruiter view ----------------------------------------------------------------
    parts.append('<section class="card" aria-labelledby="recruiter-h">')
    parts.append('<h2 id="recruiter-h">Recruiter view</h2>')
    checklist = [_d(c) for c in _l(recruiter.get("checklist"))]
    if checklist:
        parts.append('<ul class="checklist">')
        glyphs = {"pass": "✔", "warn": "▲", "fail": "✖", "not_assessed": "○"}
        for item in checklist:
            st = _s(item.get("status")).lower() or "not_assessed"
            detail = f' — <span class="muted">{esc(item.get("detail"))}</span>' if item.get("detail") else ""
            parts.append(
                f'<li><span class="status {esc(st)}" aria-label="{esc(st)}">'
                f'{glyphs.get(st, "○")}</span>{esc(item.get("label"))}{detail}</li>'
            )
        parts.append("</ul>")
    for key, label in (("strongest_projects", "Strongest projects"),
                       ("suggested_pins", "Suggested pins"),
                       ("missing_context", "Missing context"),
                       ("no_demo", "No demo link"),
                       ("top_actions", "Top actions")):
        values = [_s(v) for v in _l(recruiter.get(key)) if _s(v)]
        if values:
            parts.append(f"<h3>{esc(label)}</h3><ul>")
            parts.extend(f"<li>{esc(v)}</li>" for v in values)
            parts.append("</ul>")
    if not checklist and not recruiter:
        parts.append('<p class="empty">No recruiter-view data was assessed.</p>')
    parts.append(f'<p class="muted">{esc(DISCLAIMER)}</p>')
    parts.append("</section>")

    # Roadmap -----------------------------------------------------------------------
    roadmap = [_d(r) for r in _l(result.get("roadmap"))]
    parts.append('<section class="card" aria-labelledby="roadmap-h">')
    parts.append('<h2 id="roadmap-h">7-day roadmap</h2>')
    if roadmap:
        parts.append('<div class="roadmap">')
        for day in roadmap:
            parts.append('<div class="day">')
            parts.append(
                f"<h3>Day {esc(day.get('day'))}"
                + (f" — {esc(day.get('title'))}" if day.get("title") else "")
                + "</h3>"
            )
            actions = [_s(a) for a in _l(day.get("actions")) if _s(a)]
            if actions:
                parts.append("<ul>" + "".join(f"<li>{esc(a)}</li>" for a in actions) + "</ul>")
            parts.append("</div>")
        parts.append("</div>")
    else:
        parts.append('<p class="empty">No roadmap generated for this scan.</p>')
    parts.append("</section>")

    # Limitations ---------------------------------------------------------------------
    parts.append('<section class="card" aria-labelledby="limits-h">')
    parts.append('<h2 id="limits-h">Scan limitations</h2><ul>')
    parts.append(
        f"<li>Coverage: {_fmt_pct(score.get('coverage'))} of scoring signals assessed.</li>"
    )
    if scan.get("partial"):
        parts.append("<li>This was a partial scan; some signals could not be assessed.</li>")
    for note in _l(scan.get("coverage_notes")):
        parts.append(f"<li>{esc(note)}</li>")
    for item in _l(profile.get("not_assessed")):
        parts.append(f"<li>Not assessed: {esc(item)}</li>")
    for warn in _l(scan.get("warnings")):
        parts.append(f"<li>Warning: {esc(warn)}</li>")
    for err in _l(scan.get("errors")):
        parts.append(f"<li>Error: {esc(err)}</li>")
    rl = _d(scan.get("rate_limit"))
    if rl.get("remaining") is not None:
        parts.append(
            f"<li>GitHub API rate limit remaining: {_int(rl.get('remaining'))}"
            + (f" (resets {esc(rl.get('reset_at'))})" if rl.get("reset_at") else "")
            + ".</li>"
        )
    parts.append("<li>Only public GitHub data was used; private repositories are not visible.</li>")
    parts.append(
        "<li>The avatar is rendered as initials so this file stays fully "
        "offline; no external images are loaded.</li>"
    )
    parts.append("</ul></section>")

    parts.append("</main>")
    parts.append(
        f"<footer><p><strong>GitHub Doctor</strong> — {esc(TAGLINE)}</p>"
        f"<p>Generated locally"
        + (f" on {esc(generated)}" if generated else "")
        + f" · Tool version {esc(result.get('tool_version')) or '2.0.0'}"
        + f" · Scoring version {esc(result.get('scoring_version')) or '2.0'}"
        + f" · Schema version {esc(result.get('schema_version')) or '2.0'}</p>"
        f"<p>{esc(DISCLAIMER)}</p></footer>"
    )
    parts.append("</div>")
    parts.append(f"<script>{_SCRIPT}</script>")
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"
