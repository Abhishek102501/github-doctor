"""Report renderers for github-doctor v2.0.0 (standard library only).

All renderers accept the plain, JSON-serializable audit-result dict described
by schema_version "2.0" and code defensively: any field may be missing or
``None`` in a partial scan, and no renderer may crash on missing keys.
"""

from __future__ import annotations

import json
import re
import shutil
from typing import Any, Iterable, Optional

__all__ = [
    "render_terminal",
    "render_json",
    "render_markdown",
    "render_recruiter_terminal",
    "render_quick_wins_terminal",
    "render_compare_terminal",
    "render_history_terminal",
]

TAGLINE = "Diagnose. Improve. Stand Out."
DISCLAIMER = (
    "This report measures public GitHub presentation and documentation "
    "signals only. It is not a measure of developer skill."
)

# ---------------------------------------------------------------------------
# Defensive accessors / formatting helpers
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


def _fmt_num(value: Any) -> str:
    n = _num(value)
    return str(int(n)) if n == int(n) else f"{n:.1f}"


def _fmt_score(value: Any) -> str:
    return f"{_num(value):.1f}"


def _fmt_pct(value: Any) -> str:
    """Coverage may arrive as 0-100 or 0-1; normalise to a percent string."""
    n = _num(value)
    if 0 < n <= 1:
        n *= 100
    return f"{n:.0f}%"


def _pct_value(value: Any) -> float:
    n = _num(value)
    if 0 < n <= 1:
        n *= 100
    return n


def _trunc(text: Any, width: int) -> str:
    text = " ".join(_s(text).split())
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3].rstrip() + "..."


def _width() -> int:
    try:
        cols = shutil.get_terminal_size((88, 24)).columns
    except Exception:
        cols = 88
    return max(56, min(100, cols))


def _username(result: dict) -> str:
    target = _d(result.get("target"))
    profile = _d(result.get("profile"))
    return (
        _s(target.get("username"))
        or _s(profile.get("login"))
        or "unknown"
    )


def _target_label(result: dict) -> str:
    target = _d(result.get("target"))
    user = _username(result)
    repo = _s(target.get("repo"))
    if _s(target.get("type")) == "repo" and repo:
        return f"{user}/{repo}"
    return user


def _repos(result: dict) -> list[dict]:
    return [_d(r) for r in _l(result.get("repositories"))]


def _recs(result: dict) -> list[dict]:
    return [_d(r) for r in _l(result.get("recommendations"))]


def _categories(result: dict) -> list[dict]:
    return [_d(c) for c in _l(_d(result.get("score")).get("categories"))]


_PRIORITY_ORDER = {
    "critical": 0, "high": 1, "medium": 2, "low": 3, "informational": 4,
}


def _sorted_recs(recs: Iterable[dict]) -> list[dict]:
    return sorted(
        recs,
        key=lambda r: (
            _PRIORITY_ORDER.get(_s(r.get("priority")).lower(), 5),
            -_num(r.get("potential_impact")),
            _s(r.get("title")).lower(),
        ),
    )


def _quick_win_recs(result: dict) -> list[dict]:
    by_id = {_s(r.get("id")): r for r in _recs(result) if r.get("id")}
    out: list[dict] = []
    for item in _l(result.get("quick_wins")):
        if isinstance(item, dict):  # tolerate embedded recommendation dicts
            out.append(item)
        elif _s(item) in by_id:
            out.append(by_id[_s(item)])
    return out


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
    doc = _d(repo.get("documentation"))
    if doc.get("readme_exists") is False:
        return "Missing README"
    return "-"


# ---------------------------------------------------------------------------
# Terminal styling
# ---------------------------------------------------------------------------

class _Style:
    """ANSI styling; a no-op when color is disabled or plain mode is on."""

    CODES = {
        "purple": "38;5;141", "cyan": "36", "green": "32", "yellow": "33",
        "red": "31", "gray": "90", "bold": "1", "dim": "2",
    }

    def __init__(self, color: bool = True, plain: bool = False):
        self.enabled = bool(color) and not plain
        self.plain = bool(plain)

    def __call__(self, text: Any, *names: str) -> str:
        text = _s(text)
        if not self.enabled or not names:
            return text
        codes = ";".join(self.CODES[n] for n in names if n in self.CODES)
        return f"\033[{codes}m{text}\033[0m" if codes else text

    # glyphs ---------------------------------------------------------------
    def ok(self) -> str:
        return "[OK]" if self.plain else "✔"

    def warn(self) -> str:
        return "[!]" if self.plain else "▲"

    def fail(self) -> str:
        return "[X]" if self.plain else "✖"

    def na(self) -> str:
        return "[-]" if self.plain else "○"

    def bullet(self) -> str:
        return "-" if self.plain else "•"

    def dash(self) -> str:
        return "-" if self.plain else "—"

    def dot(self) -> str:
        return "|" if self.plain else "·"

    def status_glyph(self, status: Any) -> str:
        st = _s(status).lower()
        if st == "pass":
            return self(self.ok(), "green")
        if st == "warn":
            return self(self.warn(), "yellow")
        if st == "fail":
            return self(self.fail(), "red")
        return self(self.na(), "gray")

    def priority_tag(self, priority: Any) -> str:
        p = _s(priority) or "Medium"
        colour = {
            "critical": "red", "high": "red", "medium": "yellow",
            "low": "cyan", "informational": "gray",
        }.get(p.lower(), "gray")
        return self(f"[{p.upper()}]", colour, "bold")

    def bar(self, fraction: float, width: int = 20) -> str:
        fraction = max(0.0, min(1.0, fraction))
        filled = int(round(fraction * width))
        if self.plain:
            return "[" + "#" * filled + "-" * (width - filled) + "]"
        colour = "green" if fraction >= 0.75 else "yellow" if fraction >= 0.45 else "red"
        return self("█" * filled, colour) + self("░" * (width - filled), "gray")

    def rule(self, width: int, char: Optional[str] = None) -> str:
        if char is None:
            char = "-" if self.plain else "─"
        return self(char * width, "gray")

    def header_box(self, width: int) -> list[str]:
        title = "GITHUB DOCTOR"
        tagline = TAGLINE
        if self.plain:
            return [
                "=" * width,
                f"  {title}",
                f"  {tagline}",
                "=" * width,
            ]
        inner = width - 2
        def row(text: str, *names: str) -> str:
            pad = inner - len(text) - 2
            return (
                self("║", "purple") + "  " + self(text, *names)
                + " " * max(0, pad) + self("║", "purple")
            )
        return [
            self("╔" + "═" * inner + "╗", "purple", "bold"),
            row(title, "purple", "bold"),
            row(tagline, "cyan"),
            self("╚" + "═" * inner + "╝", "purple", "bold"),
        ]

    def heading(self, text: str) -> str:
        if self.plain:
            return text.upper()
        return self(text.upper(), "purple", "bold")


def _grade_colour(grade: Any) -> str:
    g = _s(grade).upper()
    if g.startswith("A"):
        return "green"
    if g == "B":
        return "cyan"
    if g == "C":
        return "yellow"
    return "red"


def _wrap(text: Any, width: int, indent: str = "") -> list[str]:
    words = _s(text).split()
    if not words:
        return []
    lines, cur = [], indent
    for word in words:
        if len(cur) + (1 if cur.strip() else 0) + len(word) > width and cur.strip():
            lines.append(cur)
            cur = indent + word
        else:
            cur = cur + (" " if cur.strip() else "") + word
    if cur.strip():
        lines.append(cur)
    return lines


def _scan_footer(result: dict, st: _Style, width: int,
                 report_paths: Any = None) -> list[str]:
    scan = _d(result.get("scan"))
    lines = [st.rule(width), st.heading("Scan details")]
    bits = []
    if scan.get("duration_seconds") is not None:
        bits.append(f"Duration: {_num(scan.get('duration_seconds')):.1f}s")
    if scan.get("api_requests") is not None:
        bits.append(f"API requests: {_int(scan.get('api_requests'))}")
    if scan.get("cache_hits") is not None:
        bits.append(f"Cache hits: {_int(scan.get('cache_hits'))}")
    if scan.get("authenticated") is not None:
        bits.append("Authenticated: " + ("yes" if scan.get("authenticated") else "no"))
    if bits:
        lines.append("  " + f"  {st.dot()}  ".join(bits))
    rl = _d(scan.get("rate_limit"))
    if rl:
        rl_bits = []
        if rl.get("remaining") is not None:
            rl_bits.append(f"remaining {_int(rl.get('remaining'))}")
        if rl.get("limit") is not None:
            rl_bits.append(f"limit {_int(rl.get('limit'))}")
        if rl.get("reset_at"):
            rl_bits.append(f"resets {_s(rl.get('reset_at'))}")
        if rl_bits:
            lines.append("  Rate limit: " + f" {st.dot()} ".join(rl_bits))
    if scan.get("partial"):
        lines.append("  " + st(f"{st.warn()} Partial scan: some data could not be assessed.", "yellow"))
    for note in _l(scan.get("coverage_notes")):
        lines.extend(_wrap(f"{st.bullet()} {_s(note)}", width, "  "))
    for err in _l(scan.get("errors")):
        lines.extend(_wrap(f"{st.fail()} {_s(err)}", width, "  "))
    for warn in _l(scan.get("warnings")):
        lines.extend(_wrap(f"{st.warn()} {_s(warn)}", width, "  "))
    paths: list[str] = []
    if isinstance(report_paths, dict):
        paths = [f"{k}: {v}" for k, v in report_paths.items() if v]
    elif isinstance(report_paths, (list, tuple)):
        paths = [_s(p) for p in report_paths if p]
    elif report_paths:
        paths = [_s(report_paths)]
    if paths:
        lines.append("  Reports written:")
        for p in paths:
            lines.append("    " + st(p, "cyan"))
    lines.extend(st(line, "gray") for line in _wrap(DISCLAIMER, width, "  "))
    return lines


# ---------------------------------------------------------------------------
# Terminal: main report
# ---------------------------------------------------------------------------

def render_terminal(result: dict, *, color: bool = True, plain: bool = False,
                    verbose: bool = False, top: int = 5,
                    report_paths: Any = None) -> str:
    result = _d(result)
    st = _Style(color, plain)
    width = _width()
    top = max(0, _int(top, 5))
    profile = _d(result.get("profile"))
    score = _d(result.get("score"))
    portfolio = _d(result.get("portfolio"))
    repos = _repos(result)
    lines: list[str] = []

    lines.extend(st.header_box(width))
    lines.append("")

    # Profile overview ------------------------------------------------------
    lines.append(st.heading("Profile overview"))
    name = _s(profile.get("name"))
    login = _s(profile.get("login")) or _username(result)
    who = f"{name} (@{login})" if name else f"@{login}"
    lines.append("  " + st(_trunc(who, width - 2), "bold"))
    if profile.get("bio"):
        lines.extend(_wrap(_s(profile.get("bio")), width, "  "))
    meta = []
    if profile.get("location"):
        meta.append(_s(profile.get("location")))
    if profile.get("website"):
        meta.append(_s(profile.get("website")))
    if profile.get("email"):
        meta.append(_s(profile.get("email")))
    if profile.get("twitter"):
        meta.append("@" + _s(profile.get("twitter")).lstrip("@"))
    if meta:
        lines.append("  " + st(_trunc(f" {st.dot()} ".join(meta), width - 2), "cyan"))
    stats = []
    for key, label in (("public_repos", "public repos"), ("followers", "followers"),
                       ("following", "following")):
        if profile.get(key) is not None:
            stats.append(f"{_int(profile.get(key))} {label}")
    if profile.get("created_at"):
        stats.append(f"joined {_s(profile.get('created_at'))[:10]}")
    if stats:
        lines.extend(_wrap(f" {st.dot()} ".join(stats), width, "  "))
    readme = _d(profile.get("profile_readme"))
    if readme:
        if readme.get("exists"):
            sections = _d(readme.get("sections"))
            present = [k for k, v in sections.items() if v]
            detail = f"profile README present ({_int(readme.get('length_chars'))} chars"
            detail += f"; sections: {', '.join(present)})" if present else ")"
            lines.append(f"  {st.status_glyph('pass')} {detail}")
        elif readme.get("assessed"):
            lines.append(f"  {st.status_glyph('fail')} No profile README found")
        else:
            lines.append(f"  {st.status_glyph('not_assessed')} Profile README not assessed")
    for item in _l(profile.get("not_assessed")):
        lines.append(f"  {st.status_glyph('not_assessed')} Not assessed: {_s(item)}")
    lines.append("")

    # Score -----------------------------------------------------------------
    value, grade = score.get("value"), _s(score.get("grade")) or "-"
    lines.append(st.heading("Overall score"))
    big = f"{_fmt_score(value)} / 100"
    lines.append(
        "  " + st(big, _grade_colour(grade), "bold")
        + "   Grade " + st(grade, _grade_colour(grade), "bold")
        + f"   Coverage {_fmt_pct(score.get('coverage'))}"
    )
    lines.append("  " + st.bar(_num(value) / 100.0, min(40, width - 12)))
    potential = _d(score.get("potential"))
    if potential:
        gain = _num(potential.get("gain"))
        pot = potential.get("value")
        if gain > 0:
            msg = f"Potential: {_fmt_score(pot)}/100 (+{_fmt_score(gain)} within reach)"
            lines.append("  " + st(msg, "green"))
    lines.append("")

    # Categories ------------------------------------------------------------
    cats = _categories(result)
    if cats:
        lines.append(st.heading("Category breakdown"))
        label_w = min(28, max((len(_s(c.get("label")) or _s(c.get("id"))) for c in cats), default=10))
        for cat in cats:
            label = _trunc(_s(cat.get("label")) or _s(cat.get("id")) or "Category", label_w)
            pts, mx = _num(cat.get("points")), _num(cat.get("max_points"))
            if cat.get("assessed") is False:
                lines.append(
                    f"  {label:<{label_w}}  {st.status_glyph('not_assessed')} not assessed"
                )
                continue
            frac = pts / mx if mx else 0.0
            bar_w = max(10, min(24, width - label_w - 22))
            lines.append(
                f"  {label:<{label_w}}  {st.bar(frac, bar_w)}  "
                f"{_fmt_num(pts)}/{_fmt_num(mx)}"
            )
            if verbose:
                for ev in _l(cat.get("evidence")):
                    lines.extend(_wrap(f"{st.bullet()} {_s(ev)}", width, "      "))
        lines.append("")

    # Recommendations -------------------------------------------------------
    recs = _sorted_recs(_recs(result))
    if recs:
        lines.append(st.heading("Top recommendations"))
        for rec in recs[:5]:
            title = _trunc(_s(rec.get("title")) or _s(rec.get("id")), width - 18)
            lines.append(f"  {st.priority_tag(rec.get('priority'))} {st(title, 'bold')}")
            detail_bits = []
            if rec.get("effort"):
                detail_bits.append(f"effort: {_s(rec.get('effort'))}")
            if rec.get("potential_impact") is not None:
                detail_bits.append(f"impact: +{_fmt_num(rec.get('potential_impact'))}")
            affected = [_s(a) for a in _l(rec.get("affected_repositories"))]
            if affected:
                shown = ", ".join(affected[:3])
                if len(affected) > 3:
                    shown += f" +{len(affected) - 3} more"
                detail_bits.append(_trunc(shown, max(20, width - 30)))
            if detail_bits:
                lines.append("      " + st(f" {st.dot()} ".join(detail_bits), "gray"))
            if verbose and rec.get("evidence"):
                lines.extend(_wrap(_s(rec.get("evidence")), width, "      "))
        if len(recs) > 5:
            lines.append("  " + st(f"+{len(recs) - 5} more recommendation(s) in the full report", "gray"))
        lines.append("")

    # Quick wins ------------------------------------------------------------
    wins = _quick_win_recs(result)
    if wins:
        lines.append(st.heading("Quick wins"))
        for rec in wins[:5]:
            lines.append(
                f"  {st(st.ok(), 'green')} {_trunc(_s(rec.get('title')) or _s(rec.get('id')), width - 8)}"
            )
        lines.append("")

    # Repositories ----------------------------------------------------------
    lines.append(st.heading("Repositories"))
    if not repos:
        lines.append("  No repositories were assessed in this scan.")
    else:
        summary_bits = []
        for key, label in (("total", "total"), ("original", "original"),
                           ("forks", "forks"), ("archived", "archived"),
                           ("documented", "documented"), ("with_demo", "with demo"),
                           ("with_license", "with license")):
            if portfolio.get(key) is not None:
                summary_bits.append(f"{_int(portfolio.get(key))} {label}")
        if summary_bits:
            lines.extend(_wrap(f" {st.dot()} ".join(summary_bits), width, "  "))
        ordered = sorted(repos, key=lambda r: (_num(r.get("score")), _s(r.get("name")).lower()))
        shown = ordered[:top] if top else ordered
        name_w = max(12, min(30, width // 3))
        lang_w = 12
        issue_w = max(14, width - name_w - lang_w - 16)
        header = f"  {'Repository':<{name_w}} {'Language':<{lang_w}} {'Score':>6}  Top issue"
        lines.append(st(header[:width], "cyan", "bold"))
        lines.append("  " + st.rule(min(width - 2, name_w + lang_w + issue_w + 12)))
        for repo in shown:
            nm = _trunc(_s(repo.get("name")) or _s(repo.get("full_name")) or "?", name_w)
            lang = _trunc(_s(repo.get("language")) or "-", lang_w)
            sc = _fmt_score(repo.get("score"))
            issue = _trunc(_top_issue(repo), issue_w)
            lines.append(f"  {nm:<{name_w}} {lang:<{lang_w}} {sc:>6}  {issue}")
            if verbose:
                if repo.get("description"):
                    lines.extend(_wrap(_s(repo.get("description")), width, "      "))
                for check in [_d(c) for c in _l(repo.get("checks"))]:
                    label = _s(check.get("label")) or _s(check.get("id"))
                    ev = _s(check.get("evidence"))
                    line = f"{st.status_glyph(check.get('status'))} {label}"
                    if ev:
                        line += f" {st.dash()} {ev}"
                    lines.extend(_wrap(line, width, "      "))
                    if _s(check.get("status")).lower() in ("fail", "warn") and check.get("fix"):
                        lines.extend(_wrap(f"Fix: {_s(check.get('fix'))}", width, "        "))
        if len(ordered) > len(shown):
            lines.append("  " + st(f"+{len(ordered) - len(shown)} more repositories", "gray"))
    lines.append("")

    # Portfolio highlights ----------------------------------------------------
    showcase = [_s(n) for n in _l(portfolio.get("top_showcase"))]
    presentation = [_s(n) for n in _l(portfolio.get("top_presentation"))]
    needs = [_s(n) for n in _l(portfolio.get("needs_improvement"))]
    if showcase or presentation or needs:
        lines.append(st.heading("Portfolio highlights"))
        if showcase:
            lines.append(f"  Top showcase: {', '.join(showcase[:5])}")
        if presentation:
            lines.append(f"  Best presentation: {', '.join(presentation[:5])}")
        if needs:
            lines.append(f"  Needs improvement: {', '.join(needs[:5])}")
        dupes = _l(portfolio.get("possible_duplicates"))
        for pair in dupes[:3]:
            names = [_s(n) for n in _l(pair)]
            if len(names) >= 2:
                lines.append(
                    f"  {st.warn()} Possible duplicates: {names[0]} / {names[1]}"
                )
        lines.append("")

    lines.extend(_scan_footer(result, st, width, report_paths))
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# JSON (deterministic key order following the schema)
# ---------------------------------------------------------------------------

_KEY_ORDER = [
    "schema_version", "scoring_version", "tool_version", "generated_at",
    "target", "profile", "score", "repositories", "portfolio",
    "recommendations", "quick_wins", "roadmap", "recruiter", "scan",
    "type", "username", "repo",
    "login", "name", "bio", "avatar_url", "location", "website", "email",
    "twitter", "social_links", "public_repos", "followers", "following",
    "created_at", "profile_readme", "checks", "not_assessed",
    "exists", "assessed", "length_chars", "sections",
    "intro", "skills", "projects", "contact",
    "value", "grade", "coverage", "categories", "potential", "gain",
    "id", "label", "points", "max_points", "evidence",
    "full_name", "url", "description", "homepage", "language", "topics",
    "license", "stars", "forks", "size_kb", "fork", "archived",
    "default_branch", "pushed_at", "days_since_push", "project_type",
    "documentation", "community", "showcase",
    "readme_exists", "readme_assessed", "readme_length",
    "overview", "features", "tech_stack", "installation", "usage", "demo",
    "contributing", "code_of_conduct", "security", "issue_templates",
    "pr_template", "gitignore", "workflows", "manifests", "reasons",
    "status", "severity", "fix", "category", "points_possible", "points_earned",
    "total", "original", "documented", "with_demo", "with_description",
    "with_license", "languages", "repos", "top_showcase", "top_presentation",
    "quick_win_repos", "needs_improvement", "possible_duplicates", "fork_ratio",
    "title", "priority", "affected_repositories", "why", "fix_steps",
    "effort", "potential_impact", "confidence", "docs_url",
    "day", "actions",
    "checklist", "detail", "strongest_projects", "missing_context", "no_demo",
    "suggested_pins", "top_actions",
    "duration_seconds", "api_requests", "cache_hits", "authenticated",
    "partial", "rate_limit", "limit", "remaining", "reset_at",
    "coverage_notes", "errors", "warnings",
]
_ORDER_INDEX = {k: i for i, k in enumerate(_KEY_ORDER)}


def _ordered(value: Any) -> Any:
    if isinstance(value, dict):
        keys = sorted(
            value.keys(),
            key=lambda k: (_ORDER_INDEX.get(str(k), len(_KEY_ORDER)), str(k)),
        )
        return {k: _ordered(value[k]) for k in keys}
    if isinstance(value, (list, tuple)):
        return [_ordered(v) for v in value]
    return value


def render_json(result: dict) -> str:
    """Serialize the audit result as deterministic, schema-ordered JSON."""
    return json.dumps(_ordered(_d(result)), ensure_ascii=False, indent=2) + "\n"


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def _md_escape(text: Any) -> str:
    text = _s(text).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return text.replace("|", "\\|").strip()


def _md_link(label: Any, url: Any) -> str:
    label = _md_escape(label) or "link"
    url = _s(url).strip()
    if re.match(r"^https?://[^\s)]+$", url):
        return f"[{label}]({url})"
    return label


def render_markdown(result: dict, *, top: int = 5) -> str:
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
    lines: list[str] = []

    lines.append(f"# GitHub Doctor Report — {_md_escape(_target_label(result))}")
    lines.append("")
    lines.append(f"_{TAGLINE}_")
    lines.append("")

    lines.append("## Profile overview")
    lines.append("")
    name = _s(profile.get("name"))
    who = f"{_md_escape(name)} " if name else ""
    lines.append(f"- **User:** {who}@{_md_escape(user)}")
    if profile.get("bio"):
        lines.append(f"- **Bio:** {_md_escape(profile.get('bio'))}")
    for key, label in (("location", "Location"), ("website", "Website"),
                       ("email", "Email"), ("twitter", "Twitter")):
        if profile.get(key):
            lines.append(f"- **{label}:** {_md_escape(profile.get(key))}")
    stats = []
    for key, label in (("public_repos", "public repos"), ("followers", "followers"),
                       ("following", "following")):
        if profile.get(key) is not None:
            stats.append(f"{_int(profile.get(key))} {label}")
    if stats:
        lines.append(f"- **Activity:** {', '.join(stats)}")
    readme = _d(profile.get("profile_readme"))
    if readme:
        if readme.get("exists"):
            sections = [k for k, v in _d(readme.get("sections")).items() if v]
            lines.append(
                f"- **Profile README:** present ({_int(readme.get('length_chars'))} chars"
                + (f"; sections: {', '.join(sections)}" if sections else "") + ")"
            )
        elif readme.get("assessed"):
            lines.append("- **Profile README:** missing")
        else:
            lines.append("- **Profile README:** not assessed")
    lines.append("")

    lines.append("## Overall score")
    lines.append("")
    lines.append(f"- **Score:** {_fmt_score(score.get('value'))} / 100")
    lines.append(f"- **Grade:** {_md_escape(score.get('grade')) or '-'}")
    lines.append(f"- **Coverage:** {_fmt_pct(score.get('coverage'))}")
    potential = _d(score.get("potential"))
    if potential:
        lines.append(
            f"- **Potential:** {_fmt_score(potential.get('value'))} / 100 "
            f"(+{_fmt_score(potential.get('gain'))} within reach)"
        )
    lines.append("")

    cats = _categories(result)
    if cats:
        lines.append("## Category breakdown")
        lines.append("")
        lines.append("| Category | Points | Max | Coverage | Status |")
        lines.append("| --- | ---: | ---: | ---: | --- |")
        for cat in cats:
            status = "not assessed" if cat.get("assessed") is False else "assessed"
            lines.append(
                f"| {_md_escape(cat.get('label') or cat.get('id'))} "
                f"| {_fmt_num(cat.get('points'))} | {_fmt_num(cat.get('max_points'))} "
                f"| {_fmt_pct(cat.get('coverage'))} | {status} |"
            )
        lines.append("")

    lines.append("## Portfolio summary")
    lines.append("")
    if portfolio:
        lines.append("| Metric | Count |")
        lines.append("| --- | ---: |")
        for key, label in (("total", "Total repositories"), ("original", "Original"),
                           ("forks", "Forks"), ("archived", "Archived"),
                           ("documented", "Documented"), ("with_demo", "With demo"),
                           ("with_description", "With description"),
                           ("with_license", "With license")):
            if portfolio.get(key) is not None:
                lines.append(f"| {label} | {_int(portfolio.get(key))} |")
        lines.append("")
        langs = [_d(x) for x in _l(portfolio.get("languages"))]
        if langs:
            lines.append("**Languages:** " + ", ".join(
                f"{_md_escape(x.get('language'))} ({_int(x.get('repos'))})" for x in langs
            ))
            lines.append("")
    else:
        lines.append("No portfolio data was assessed.")
        lines.append("")

    showcase = [_s(n) for n in _l(portfolio.get("top_showcase"))]
    if showcase:
        lines.append("## Top projects")
        lines.append("")
        by_name = {_s(r.get("name")): r for r in repos}
        for nm in showcase[: max(top, 1)]:
            repo = by_name.get(nm, {})
            label = _md_link(nm, repo.get("url")) if repo else _md_escape(nm)
            desc = _md_escape(repo.get("description"))
            lines.append(f"- **{label}**" + (f" — {desc}" if desc else ""))
        lines.append("")

    lines.append("## Repositories")
    lines.append("")
    if not repos:
        lines.append("No repositories were assessed in this scan.")
        lines.append("")
    else:
        lines.append("| Repository | Language | Score | Grade | Stars | Top issue |")
        lines.append("| --- | --- | ---: | :---: | ---: | --- |")
        ordered = sorted(repos, key=lambda r: (-_num(r.get("score")), _s(r.get("name")).lower()))
        for repo in ordered:
            nm = _md_link(repo.get("name") or repo.get("full_name"), repo.get("url"))
            lines.append(
                f"| {nm} | {_md_escape(repo.get('language')) or '-'} "
                f"| {_fmt_score(repo.get('score'))} | {_md_escape(repo.get('grade')) or '-'} "
                f"| {_int(repo.get('stars'))} | {_md_escape(_top_issue(repo))} |"
            )
        lines.append("")

    urgent = [r for r in recs if _s(r.get("priority")).lower() in ("critical", "high")]
    if urgent:
        lines.append("## Critical and high-priority issues")
        lines.append("")
        for rec in urgent:
            lines.append(f"- **[{_md_escape(rec.get('priority'))}]** {_md_escape(rec.get('title'))}")
        lines.append("")

    wins = _quick_win_recs(result)
    if wins:
        lines.append("## Quick wins")
        lines.append("")
        for rec in wins:
            lines.append(f"- {_md_escape(rec.get('title') or rec.get('id'))}")
        lines.append("")

    if recs:
        lines.append("## Recommendations")
        lines.append("")
        for rec in recs:
            lines.append(
                f"### [{_md_escape(rec.get('priority')) or 'Medium'}] "
                f"{_md_escape(rec.get('title') or rec.get('id'))}"
            )
            lines.append("")
            meta = []
            if rec.get("category"):
                meta.append(f"Category: {_md_escape(rec.get('category'))}")
            if rec.get("effort"):
                meta.append(f"Effort: {_md_escape(rec.get('effort'))}")
            if rec.get("potential_impact") is not None:
                meta.append(f"Potential impact: +{_fmt_num(rec.get('potential_impact'))}")
            if rec.get("confidence"):
                meta.append(f"Confidence: {_md_escape(rec.get('confidence'))}")
            if meta:
                lines.append("- " + " · ".join(meta))
            affected = [_s(a) for a in _l(rec.get("affected_repositories"))]
            if affected:
                lines.append(f"- Affected: {', '.join(_md_escape(a) for a in affected)}")
            if rec.get("evidence"):
                lines.append(f"- Evidence: {_md_escape(rec.get('evidence'))}")
            if rec.get("why"):
                lines.append(f"- Why it matters: {_md_escape(rec.get('why'))}")
            steps = [_s(s) for s in _l(rec.get("fix_steps")) if _s(s)]
            if steps:
                lines.append("- Fix steps:")
                for i, step in enumerate(steps, 1):
                    lines.append(f"  {i}. {_md_escape(step)}")
            if rec.get("docs_url"):
                lines.append(f"- Docs: {_md_link('reference', rec.get('docs_url'))}")
            lines.append("")

    roadmap = [_d(r) for r in _l(result.get("roadmap"))]
    if roadmap:
        lines.append("## 7-day roadmap")
        lines.append("")
        lines.append("| Day | Focus | Actions |")
        lines.append("| ---: | --- | --- |")
        for day in roadmap:
            actions = "; ".join(_md_escape(a) for a in _l(day.get("actions")))
            lines.append(
                f"| {_md_escape(day.get('day'))} | {_md_escape(day.get('title'))} | {actions} |"
            )
        lines.append("")

    if recruiter:
        lines.append("## Recruiter summary")
        lines.append("")
        checklist = [_d(c) for c in _l(recruiter.get("checklist"))]
        if checklist:
            lines.append("| Check | Status | Detail |")
            lines.append("| --- | --- | --- |")
            for item in checklist:
                lines.append(
                    f"| {_md_escape(item.get('label'))} | {_md_escape(item.get('status'))} "
                    f"| {_md_escape(item.get('detail'))} |"
                )
            lines.append("")
        for key, label in (("strongest_projects", "Strongest projects"),
                           ("suggested_pins", "Suggested pins"),
                           ("missing_context", "Missing context"),
                           ("no_demo", "No demo link"),
                           ("top_actions", "Top actions")):
            values = [_s(v) for v in _l(recruiter.get(key)) if _s(v)]
            if values:
                lines.append(f"- **{label}:** {', '.join(_md_escape(v) for v in values)}")
        lines.append("")
        lines.append(f"> {DISCLAIMER}")
        lines.append("")

    lines.append("## Limitations and coverage")
    lines.append("")
    lines.append(f"- Coverage: {_fmt_pct(score.get('coverage'))} of scoring signals assessed.")
    if scan.get("partial"):
        lines.append("- This was a partial scan; some signals could not be assessed.")
    for note in _l(scan.get("coverage_notes")):
        lines.append(f"- {_md_escape(note)}")
    for item in _l(profile.get("not_assessed")):
        lines.append(f"- Not assessed: {_md_escape(item)}")
    for warn in _l(scan.get("warnings")):
        lines.append(f"- Warning: {_md_escape(warn)}")
    for err in _l(scan.get("errors")):
        lines.append(f"- Error: {_md_escape(err)}")
    lines.append("- Only public GitHub data was used; private repositories are not visible.")
    lines.append("")

    lines.append("---")
    lines.append("")
    meta = []
    if result.get("generated_at"):
        meta.append(f"Generated {_md_escape(result.get('generated_at'))}")
    if result.get("tool_version"):
        meta.append(f"github-doctor {_md_escape(result.get('tool_version'))}")
    if result.get("schema_version"):
        meta.append(f"schema {_md_escape(result.get('schema_version'))}")
    if result.get("scoring_version"):
        meta.append(f"scoring {_md_escape(result.get('scoring_version'))}")
    lines.append("_" + " · ".join(meta or ["Generated by github-doctor"]) + "._")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Terminal: recruiter view / quick wins
# ---------------------------------------------------------------------------

def render_recruiter_terminal(result: dict, *, color: bool = True,
                              plain: bool = False) -> str:
    result = _d(result)
    st = _Style(color, plain)
    width = _width()
    recruiter = _d(result.get("recruiter"))
    score = _d(result.get("score"))
    lines = list(st.header_box(width)) + [""]
    lines.append(st.heading(f"Recruiter view {st.dash()} @{_username(result)}"))
    lines.append(
        f"  Score {_fmt_score(score.get('value'))}/100 "
        f"(grade {_s(score.get('grade')) or '-'}, coverage {_fmt_pct(score.get('coverage'))})"
    )
    lines.append("")
    checklist = [_d(c) for c in _l(recruiter.get("checklist"))]
    if checklist:
        lines.append(st.heading("First-impression checklist"))
        for item in checklist:
            label = _s(item.get("label"))
            detail = _s(item.get("detail"))
            line = f"{st.status_glyph(item.get('status'))} {label}"
            if detail:
                line += f" {st.dash()} {detail}"
            lines.extend(_wrap(line, width, "  "))
        lines.append("")
    sections = [
        ("strongest_projects", "Strongest projects"),
        ("suggested_pins", "Suggested pins"),
        ("missing_context", "Missing context"),
        ("no_demo", "Projects without a demo link"),
        ("top_actions", "Top actions before sharing your profile"),
    ]
    any_section = False
    for key, label in sections:
        values = [_s(v) for v in _l(recruiter.get(key)) if _s(v)]
        if not values:
            continue
        any_section = True
        lines.append(st.heading(label))
        for v in values:
            lines.extend(_wrap(f"{st.bullet()} {v}", width, "  "))
        lines.append("")
    if not checklist and not any_section:
        lines.append("  No recruiter-view data was assessed in this scan.")
        lines.append("")
    lines.append("  " + st(DISCLAIMER, "gray"))
    return "\n".join(lines).rstrip() + "\n"


def render_quick_wins_terminal(result: dict, *, color: bool = True,
                               plain: bool = False) -> str:
    result = _d(result)
    st = _Style(color, plain)
    width = _width()
    wins = _quick_win_recs(result)
    lines = list(st.header_box(width)) + [""]
    lines.append(st.heading(f"Quick wins {st.dash()} @{_username(result)}"))
    lines.append("")
    if not wins:
        lines.append("  No quick wins identified. Nice work, or run a fuller scan.")
        return "\n".join(lines).rstrip() + "\n"
    for i, rec in enumerate(wins, 1):
        lines.append(
            f"  {i}. {st.priority_tag(rec.get('priority'))} "
            + st(_trunc(_s(rec.get("title")) or _s(rec.get("id")), width - 16), "bold")
        )
        meta = []
        if rec.get("effort"):
            meta.append(f"effort: {_s(rec.get('effort'))}")
        if rec.get("potential_impact") is not None:
            meta.append(f"impact: +{_fmt_num(rec.get('potential_impact'))}")
        affected = [_s(a) for a in _l(rec.get("affected_repositories"))]
        if affected:
            meta.append("affects: " + _trunc(", ".join(affected), max(20, width - 30)))
        if meta:
            lines.append("     " + st(f" {st.dot()} ".join(meta), "gray"))
        for step in [_s(s) for s in _l(rec.get("fix_steps")) if _s(s)]:
            lines.extend(_wrap(f"{st.bullet()} {step}", width, "     "))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Terminal: compare / history
# ---------------------------------------------------------------------------

def _doc_coverage(result: dict) -> float:
    portfolio = _d(result.get("portfolio"))
    total = _num(portfolio.get("total")) or len(_repos(result))
    if not total:
        return 0.0
    documented = portfolio.get("documented")
    if documented is None:
        documented = sum(
            1 for r in _repos(result)
            if _d(r.get("documentation")).get("readme_exists")
        )
    return _num(documented) / total * 100


def _showcase_avg(result: dict) -> float:
    vals = [
        _num(_d(r.get("showcase")).get("score"))
        for r in _repos(result)
        if _d(r.get("showcase")).get("score") is not None
    ]
    return sum(vals) / len(vals) if vals else 0.0


def render_compare_terminal(result_a: dict, result_b: dict, *,
                            color: bool = True, plain: bool = False) -> str:
    a, b = _d(result_a), _d(result_b)
    st = _Style(color, plain)
    width = _width()
    name_a, name_b = _username(a), _username(b)
    lines = list(st.header_box(width)) + [""]
    lines.append(st.heading(f"Comparison {st.dash()} @{name_a} vs @{name_b}"))
    lines.append("")

    def row(label: str, va: str, vb: str, delta: str = "") -> None:
        lines.append(
            f"  {_trunc(label, 26):<26} {va:>12} {vb:>12}  {delta}"
        )

    sa, sb = _d(a.get("score")), _d(b.get("score"))
    lines.append(st(f"  {'Metric':<26} {'@' + _trunc(name_a, 11):>12} {'@' + _trunc(name_b, 11):>12}  Difference", "cyan", "bold"))
    lines.append("  " + st.rule(min(width - 2, 72)))

    def delta_str(x: float, y: float, suffix: str = "") -> str:
        d = y - x
        if abs(d) < 0.05:
            return "even"
        leader = name_b if d > 0 else name_a
        return f"@{leader} +{abs(d):.1f}{suffix}"

    row("Overall score",
        f"{_fmt_score(sa.get('value'))} ({_s(sa.get('grade')) or '-'})",
        f"{_fmt_score(sb.get('value'))} ({_s(sb.get('grade')) or '-'})",
        delta_str(_num(sa.get("value")), _num(sb.get("value"))))
    cov_a, cov_b = _pct_value(sa.get("coverage")), _pct_value(sb.get("coverage"))
    row("Coverage", f"{cov_a:.0f}%", f"{cov_b:.0f}%", delta_str(cov_a, cov_b, " pts"))
    pa, pb = _d(a.get("portfolio")), _d(b.get("portfolio"))
    count_a = _int(pa.get("total")) or len(_repos(a))
    count_b = _int(pb.get("total")) or len(_repos(b))
    row("Repositories", str(count_a), str(count_b), delta_str(count_a, count_b))
    doc_a, doc_b = _doc_coverage(a), _doc_coverage(b)
    row("Documentation coverage", f"{doc_a:.0f}%", f"{doc_b:.0f}%", delta_str(doc_a, doc_b, " pts"))
    show_a, show_b = _showcase_avg(a), _showcase_avg(b)
    row("Avg showcase score", f"{show_a:.1f}", f"{show_b:.1f}", delta_str(show_a, show_b))
    lines.append("")

    cats_a = {(_s(c.get("id")) or _s(c.get("label"))): c for c in _categories(a)}
    cats_b = {(_s(c.get("id")) or _s(c.get("label"))): c for c in _categories(b)}
    keys = list(dict.fromkeys(list(cats_a) + list(cats_b)))
    strengths_a: list[str] = []
    strengths_b: list[str] = []
    if keys:
        lines.append(st.heading("Categories"))
        for key in keys:
            ca, cb = cats_a.get(key, {}), cats_b.get(key, {})
            label = _s(ca.get("label")) or _s(cb.get("label")) or key
            def frac(c: dict) -> Optional[float]:
                if not c or c.get("assessed") is False or not _num(c.get("max_points")):
                    return None
                return _num(c.get("points")) / _num(c.get("max_points")) * 100
            fa, fb = frac(ca), frac(cb)
            va = f"{fa:.0f}%" if fa is not None else "n/a"
            vb = f"{fb:.0f}%" if fb is not None else "n/a"
            delta = delta_str(fa, fb, " pts") if fa is not None and fb is not None else ""
            row(label, va, vb, delta)
            if fa is not None and fb is not None and abs(fa - fb) >= 5:
                (strengths_b if fb > fa else strengths_a).append(label)
        lines.append("")
    for label, va, vb in (("documentation coverage", doc_a, doc_b),
                          ("showcase quality", show_a, show_b)):
        if abs(va - vb) >= 5:
            (strengths_b if vb > va else strengths_a).append(label)
    if strengths_a:
        lines.append(f"  @{name_a} stronger on: {', '.join(strengths_a)}")
    if strengths_b:
        lines.append(f"  @{name_b} stronger on: {', '.join(strengths_b)}")
    if strengths_a or strengths_b:
        lines.append("")
    if abs(cov_a - cov_b) > 15:
        lines.append(
            "  " + st(
                f"{st.warn()} Coverage differs by {abs(cov_a - cov_b):.0f} points; "
                "treat this comparison with caution.", "yellow")
        )
        lines.append("")
    lines.append("  " + st(
        "Note: this compares public GitHub presentation signals only. "
        "It is not a measure of developer skill.", "gray"))
    return "\n".join(lines).rstrip() + "\n"


def render_history_terminal(entries: list, *, color: bool = True,
                            plain: bool = False) -> str:
    st = _Style(color, plain)
    width = _width()
    rows = [_d(e) for e in _l(entries)]
    lines = list(st.header_box(width)) + [""]
    user = _s(rows[0].get("username")) if rows else ""
    lines.append(st.heading("Scan history" + (f" {st.dash()} @{user}" if user else "")))
    lines.append("")
    if not rows:
        lines.append("  No previous scans recorded yet.")
        return "\n".join(lines).rstrip() + "\n"
    lines.append(st(
        f"  {'Date':<20} {'Score':>7} {'Grade':>6} {'Coverage':>9} {'Repos':>6}  Scoring",
        "cyan", "bold"))
    lines.append("  " + st.rule(min(width - 2, 68)))
    for entry in rows:
        ts = _trunc(_s(entry.get("timestamp")).replace("T", " ")[:19], 20)
        lines.append(
            f"  {ts:<20} {_fmt_score(entry.get('score')):>7} "
            f"{_s(entry.get('grade')) or '-':>6} "
            f"{_fmt_pct(entry.get('coverage')):>9} "
            f"{_int(entry.get('repo_count')):>6}  "
            f"{_s(entry.get('scoring_version')) or '-'}"
        )
    lines.append("")
    if len(rows) >= 2:
        # Entries arrive newest-first (history.list_history); the trend
        # and sparkline read chronologically, oldest -> newest.
        chronological = list(reversed(rows))
        first = _num(chronological[0].get("score"))
        last = _num(chronological[-1].get("score"))
        delta = last - first
        arrow = "up" if delta > 0 else "down" if delta < 0 else "flat"
        lines.append(
            f"  Trend: {_fmt_score(first)} -> {_fmt_score(last)} "
            f"({delta:+.1f}, {arrow} across {len(rows)} scans)"
        )
        # Sparkline of scores (ASCII in plain mode).
        scores = [_num(r.get("score")) for r in chronological]
        lo, hi = min(scores), max(scores)
        span = (hi - lo) or 1.0
        glyphs = " .:-=+*#%@" if plain else "▁▂▃▄▅▆▇█"
        spark = "".join(
            glyphs[min(len(glyphs) - 1, int((s - lo) / span * len(glyphs)))]
            for s in scores
        )
        lines.append("  " + st(spark, "purple"))
    return "\n".join(lines).rstrip() + "\n"
