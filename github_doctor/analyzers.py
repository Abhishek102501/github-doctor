"""Profile, repository and portfolio analysis.

Everything here is pure: callers (``audit.py``) fetch data within the
API-call budget and hand it in; analyzers turn it into Check dicts and
schema sections. README section detection is heuristic (headings +
keywords) and says so in its evidence strings.
"""

from __future__ import annotations

import base64
import difflib
import math
import re
from collections import Counter
from datetime import datetime
from typing import Any, Optional

from .models import (
    as_int,
    clean_str,
    days_since,
    is_plausible_url,
    make_check,
)
from .scoring import grade_for, repo_score

README_CAP_BYTES = 200_000
SHORT_DESCRIPTION_LENGTH = 20

# ----------------------------------------------------------------------
# README decoding + heuristics
# ----------------------------------------------------------------------

_PLACEHOLDER_RE = re.compile(
    r"(\btodo\b|lorem ipsum|your[-_]username|your[-_]repo|placeholder text)",
    re.IGNORECASE,
)
_LINK_RE = re.compile(r"\[[^\]]*\]\([^)]+\)|https?://[^\s)\"']+")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$", re.MULTILINE)
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)|<img\s", re.IGNORECASE)


def decode_readme(data: Any) -> Optional[str]:
    """Decode a GitHub contents/readme payload to text (capped, safe).

    Returns ``None`` when the payload carries no usable content
    (e.g. files over the API size limit return empty content).
    """
    if not isinstance(data, dict):
        return None
    content = data.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    if data.get("encoding") != "base64":
        return content[:README_CAP_BYTES]
    compact = re.sub(r"\s+", "", content)
    max_b64 = (README_CAP_BYTES // 3) * 4
    if len(compact) > max_b64:
        compact = compact[:max_b64]
        compact = compact[: len(compact) - (len(compact) % 4)]
    try:
        raw = base64.b64decode(compact, validate=False)
    except (ValueError, TypeError):
        return None
    return raw[:README_CAP_BYTES].decode("utf-8", errors="ignore")


def _headings(text: str) -> list[str]:
    headings = []
    for match in _HEADING_RE.finditer(text):
        heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", match.group(1))
        heading = re.sub(r"[^a-z0-9 /&+-]", " ", heading.lower())
        headings.append(re.sub(r"\s+", " ", heading).strip())
    return headings


def _heading_matches(headings: list[str], pattern: str) -> bool:
    regex = re.compile(pattern)
    return any(regex.search(h) for h in headings)


def _first_paragraph_length(text: str) -> int:
    for block in re.split(r"\n\s*\n", text):
        stripped = block.strip()
        if not stripped or stripped.startswith(("#", "!", "[!", "<", "|")):
            continue
        return len(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", stripped))
    return 0


def readme_sections(text: str) -> dict[str, bool]:
    """Heuristic section detection for a repository README."""
    headings = _headings(text)
    body = text.lower()
    return {
        "overview": _heading_matches(
            headings, r"about|overview|introduction|what is|description"
        )
        or _first_paragraph_length(text) >= 80,
        "features": _heading_matches(
            headings, r"features|highlights|what it does|functionality"
        ),
        "tech_stack": _heading_matches(
            headings, r"tech|built with|technologies|stack|tools"
        )
        or "built with" in body,
        "installation": _heading_matches(
            headings, r"install|setup|getting started|prerequisites|run locally"
        )
        or bool(
            re.search(
                r"(pip install|npm install|yarn add|git clone|"
                r"docker compose|mvn |gradlew|go build|cargo build)",
                body,
            )
        ),
        "usage": _heading_matches(
            headings, r"usage|how to use|examples|quick ?start|getting started|running"
        )
        or "```" in text,
        "demo": _heading_matches(headings, r"demo|live|screenshot|preview|showcase")
        or bool(_IMAGE_RE.search(text))
        or "live demo" in body,
        "contributing": _heading_matches(headings, r"contributing|contribution"),
        "license": _heading_matches(headings, r"licen[cs]e")
        or "licensed under" in body
        or "mit license" in body,
    }


def profile_readme_sections(text: str) -> dict[str, bool]:
    """Heuristic section detection for a profile README."""
    headings = _headings(text)
    body = text.lower()
    return {
        "intro": len(text) >= 100
        and (
            _heading_matches(headings, r"hi|hello|about|welcome|i am|i'm")
            or _first_paragraph_length(text) >= 50
        ),
        "skills": _heading_matches(
            headings, r"skills|tech|tools|languages|stack"
        )
        or "skills" in body,
        "projects": _heading_matches(
            headings, r"projects|featured|my work|portfolio|built"
        ),
        "contact": _heading_matches(
            headings, r"contact|connect|reach|get in touch"
        )
        or bool(
            re.search(r"(linkedin\.com|mailto:|contact me|twitter\.com|x\.com/)", body)
        ),
    }


def readme_meta(text: str) -> dict[str, Any]:
    return {
        "length": len(text),
        "placeholders": bool(_PLACEHOLDER_RE.search(text)),
        "link_count": len(_LINK_RE.findall(text)),
    }


# ----------------------------------------------------------------------
# Project-type detection + community files
# ----------------------------------------------------------------------

# Root-level files that identify a project type / count as manifests.
KNOWN_MANIFESTS = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements.txt",
    "Pipfile",
    "package.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "go.mod",
    "Cargo.toml",
    "Gemfile",
    "composer.json",
    "CMakeLists.txt",
    "Makefile",
    "Dockerfile",
    "mix.exs",
    "pubspec.yaml",
}

# Project types where a dependency/build manifest is expected, and the
# filenames that satisfy the check.
EXPECTED_MANIFESTS: dict[str, tuple[str, ...]] = {
    "Python": ("pyproject.toml", "setup.py", "requirements.txt", "Pipfile"),
    "Node.js": ("package.json",),
    "React": ("package.json",),
    "Next.js": ("package.json",),
    "Java": ("pom.xml", "build.gradle", "build.gradle.kts"),
    "Spring Boot": ("pom.xml", "build.gradle", "build.gradle.kts"),
    "Go": ("go.mod",),
    "Rust": ("Cargo.toml",),
    "Ruby": ("Gemfile",),
    "PHP": ("composer.json",),
    "C/C++": ("CMakeLists.txt", "Makefile"),
    ".NET": (),  # any *.csproj / *.sln, handled specially
}

_LANGUAGE_TYPES = {
    "Python": "Python",
    "JavaScript": "Node.js",
    "TypeScript": "Node.js",
    "Java": "Java",
    "Kotlin": "Java",
    "Go": "Go",
    "Rust": "Rust",
    "Ruby": "Ruby",
    "PHP": "PHP",
    "C": "C/C++",
    "C++": "C/C++",
    "HTML": "Static website",
    "CSS": "Static website",
    "Jupyter Notebook": "Jupyter Notebook",
    "Shell": "Shell scripts",
    "C#": ".NET",
}


def _mentions(repo: dict[str, Any], *words: str) -> bool:
    haystack = " ".join(
        [
            str(repo.get("name") or ""),
            str(repo.get("description") or ""),
            " ".join(repo.get("topics") or []),
        ]
    ).lower()
    return any(word in haystack for word in words)


def detect_project_type(
    repo: dict[str, Any], manifests: list[str], readme_exists: bool
) -> str:
    """Detect project type from manifests first, then language/topics."""
    names = set(manifests)
    if "package.json" in names:
        if _mentions(repo, "nextjs", "next.js", "next-js"):
            return "Next.js"
        if _mentions(repo, "react"):
            return "React"
        return "Node.js"
    if names & {"pom.xml", "build.gradle", "build.gradle.kts"}:
        return "Spring Boot" if _mentions(repo, "spring") else "Java"
    if names & {"pyproject.toml", "setup.py", "requirements.txt", "Pipfile"}:
        return "Python"
    for manifest, project_type in (
        ("go.mod", "Go"),
        ("Cargo.toml", "Rust"),
        ("Gemfile", "Ruby"),
        ("composer.json", "PHP"),
        ("CMakeLists.txt", "C/C++"),
        ("pubspec.yaml", "Flutter"),
        ("mix.exs", "Elixir"),
    ):
        if manifest in names:
            return project_type
    if any(name.endswith((".csproj", ".sln")) for name in names):
        return ".NET"

    language = repo.get("language")
    if language in _LANGUAGE_TYPES:
        project_type = _LANGUAGE_TYPES[language]
        if project_type == "Node.js" and _mentions(repo, "react"):
            return "React"
        if project_type == "Java" and _mentions(repo, "spring"):
            return "Spring Boot"
        return project_type
    name = str(repo.get("name") or "")
    if name.endswith(".github.io"):
        return "Static website"
    if language:
        return str(language)
    if readme_exists:
        return "Documentation"
    return "Unknown"


def root_entry_names(
    root_entries: Optional[list[dict[str, Any]]]
) -> Optional[tuple[set[str], set[str]]]:
    """(file names, dir names) from a contents listing, or None."""
    if root_entries is None:
        return None
    files: set[str] = set()
    dirs: set[str] = set()
    for entry in root_entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            continue
        if entry.get("type") == "dir":
            dirs.add(name)
        else:
            files.add(name)
    return files, dirs


def needs_community_profile(
    root_entries: Optional[list[dict[str, Any]]]
) -> bool:
    """True when the community-profile call can resolve ambiguity.

    If the root listing succeeded and there is no ``.github``/``docs``
    directory, community files can only live at the root, which we
    already know — save the API call.
    """
    parsed = root_entry_names(root_entries)
    if parsed is None:
        return True
    _files, dirs = parsed
    return ".github" in dirs or "docs" in dirs


def derive_community(
    root_entries: Optional[list[dict[str, Any]]],
    community_profile: Optional[dict[str, Any]],
) -> dict[str, Any]:
    """Merge root listing + community profile into community facts.

    Values are True/False when known, ``None`` when they could not be
    determined within the API budget.
    """
    parsed = root_entry_names(root_entries)
    files: set[str] = set()
    dirs: set[str] = set()
    if parsed is not None:
        files, dirs = parsed
    lower = {name.lower() for name in files}

    def root_has(*prefixes: str) -> bool:
        return any(
            name.startswith(prefix) for name in lower for prefix in prefixes
        )

    manifests = sorted(
        name
        for name in files
        if name in KNOWN_MANIFESTS or name.endswith((".csproj", ".sln"))
    )
    has_github = ".github" in dirs
    has_docs = "docs" in dirs
    ambiguous = parsed is None or has_github or has_docs

    community_files: dict[str, Any] = {}
    if isinstance(community_profile, dict):
        raw_files = community_profile.get("files")
        if isinstance(raw_files, dict):
            community_files = raw_files

    def resolve(
        root_present: bool, community_key: Optional[str]
    ) -> Optional[bool]:
        if root_present:
            return True
        if community_key is not None and community_files:
            # Community profile is authoritative for these files
            # (it also looks in docs/ and .github/).
            return community_files.get(community_key) is not None
        if ambiguous:
            return None
        return False

    # Workflows live inside .github/, which we do not list (API
    # budget): known-absent without .github, otherwise unknown.
    if any(name.startswith(".github/workflows") for name in files):
        workflows: Optional[bool] = True
    elif parsed is not None and not has_github:
        workflows = False
    else:
        workflows = None

    return {
        "contributing": resolve(root_has("contributing"), "contributing"),
        "code_of_conduct": resolve(
            root_has("code_of_conduct", "code-of-conduct"), "code_of_conduct"
        ),
        # The community profile does not report security policies.
        "security": resolve(root_has("security"), None),
        "issue_templates": resolve(
            root_has("issue_template"), "issue_template"
        ),
        "pr_template": resolve(
            root_has("pull_request_template"), "pull_request_template"
        ),
        "gitignore": (".gitignore" in files) if parsed is not None else None,
        "workflows": workflows,
        "manifests": manifests,
    }


# ----------------------------------------------------------------------
# Profile analysis
# ----------------------------------------------------------------------

_CATEGORY = "profile_branding"


def build_profile(
    data: dict[str, Any],
    *,
    assessed: bool = True,
    social_links: Optional[list[str]] = None,
    social_assessed: bool = False,
    readme_state: str = "not_assessed",  # exists | absent | not_assessed
    readme_text: Optional[str] = None,
    website_link_ok: Optional[bool] = None,
    link_checked: bool = False,
) -> dict[str, Any]:
    """Build the ``profile`` section including its checks."""
    login = clean_str(data.get("login")) or ""
    name = clean_str(data.get("name"))
    bio = clean_str(data.get("bio"))
    avatar_url = clean_str(data.get("avatar_url"))
    location = clean_str(data.get("location"))
    website = clean_str(data.get("blog"))
    email = clean_str(data.get("email"))
    twitter = clean_str(data.get("twitter_username"))
    links = list(social_links or [])
    if twitter:
        twitter_url = f"https://twitter.com/{twitter}"
        if twitter_url not in links:
            links.append(twitter_url)

    checks: list[dict[str, Any]] = []

    def add(*args: Any) -> None:
        checks.append(make_check(*args))

    if not assessed:
        for check_id, label, points in (
            ("profile_name", "Display name set", 2),
            ("profile_bio", "Bio present and meaningful", 3),
            ("profile_avatar", "Avatar present", 1),
            ("profile_location", "Location set", 1),
            ("profile_website", "Website / portfolio link", 3),
            ("profile_email", "Public contact email", 1),
            ("profile_social", "Social links", 2),
            ("profile_readme_exists", "Profile README exists", 4),
            ("profile_readme_content", "Profile README content", 3),
        ):
            add(
                check_id, label, "not_assessed", "info",
                "Profile data could not be fetched.",
                "Re-run the audit when the API is reachable.",
                _CATEGORY, points, 0,
            )
    else:
        add(
            "profile_name", "Display name set",
            "pass" if name else "fail", "medium",
            f"Display name is '{name}'." if name else "No display name set.",
            "Set your full name in your GitHub profile settings.",
            _CATEGORY, 2, 2 if name else 0,
        )
        if not bio:
            add(
                "profile_bio", "Bio present and meaningful", "fail", "high",
                "No bio set.",
                "Add a one-line bio: role, main skills, and what you build.",
                _CATEGORY, 3, 0,
            )
        elif len(bio) < SHORT_DESCRIPTION_LENGTH:
            add(
                "profile_bio", "Bio present and meaningful", "warn", "medium",
                f"Bio is very short ({len(bio)} characters): '{bio}'.",
                "Expand the bio to mention your role, stack and focus.",
                _CATEGORY, 3, 1.5,
            )
        else:
            add(
                "profile_bio", "Bio present and meaningful", "pass", "medium",
                f"Bio present ({len(bio)} characters).",
                "Keep the bio current as your role/skills change.",
                _CATEGORY, 3, 3,
            )
        add(
            "profile_avatar", "Avatar present",
            "pass" if avatar_url else "warn", "low",
            "Avatar URL present." if avatar_url else "No avatar URL returned.",
            "Upload a clear profile photo or avatar.",
            _CATEGORY, 1, 1 if avatar_url else 0,
        )
        add(
            "profile_location", "Location set",
            "pass" if location else "warn", "low",
            f"Location is '{location}'." if location else "No location set.",
            "Add your city/country so recruiters can gauge timezone fit.",
            _CATEGORY, 1, 1 if location else 0,
        )
        if not website:
            add(
                "profile_website", "Website / portfolio link", "warn", "medium",
                "No website/portfolio link set.",
                "Link your portfolio or LinkedIn in the profile Website field.",
                _CATEGORY, 3, 0,
            )
        elif not is_plausible_url(website):
            add(
                "profile_website", "Website / portfolio link", "warn", "medium",
                f"Website '{website}' does not look like a valid URL "
                "(needs http(s):// and a host).",
                "Fix the Website field to a full https:// URL.",
                _CATEGORY, 3, 1,
            )
        else:
            add(
                "profile_website", "Website / portfolio link", "pass", "medium",
                f"Website set to {website}.",
                "Keep the linked portfolio up to date.",
                _CATEGORY, 3, 3,
            )
            if link_checked:
                add(
                    "profile_website_link", "Website link responds",
                    "pass" if website_link_ok else "fail", "high",
                    f"Website link {'responded' if website_link_ok else 'did not respond'}: {website}",
                    "Fix the deployment or update the Website URL.",
                    _CATEGORY, 1, 1 if website_link_ok else 0,
                )
            else:
                add(
                    "profile_website_link", "Website link responds",
                    "not_assessed", "info",
                    "Link checking was not enabled for this scan.",
                    "Re-run with link checking to verify the website responds.",
                    _CATEGORY, 1, 0,
                )
        if email:
            add(
                "profile_email", "Public contact email", "pass", "low",
                "A public email is shown on the profile.",
                "No action needed.",
                _CATEGORY, 1, 1,
            )
        else:
            add(
                "profile_email", "Public contact email", "not_assessed", "info",
                "No public email is visible (it may be set to private).",
                "Optionally show a contact email, or add one to your "
                "profile README.",
                _CATEGORY, 1, 0,
            )
        if links:
            add(
                "profile_social", "Social links", "pass", "low",
                f"{len(links)} social link(s) found.",
                "Keep social links current.",
                _CATEGORY, 2, 2,
            )
        elif social_assessed or twitter is not None:
            add(
                "profile_social", "Social links", "warn", "low",
                "No Twitter/social links found on the profile.",
                "Add LinkedIn/Twitter links in profile settings or the "
                "profile README.",
                _CATEGORY, 2, 0,
            )
        else:
            add(
                "profile_social", "Social links", "not_assessed", "info",
                "Social accounts could not be fetched.",
                "Re-run the audit when the API is reachable.",
                _CATEGORY, 2, 0,
            )

        # Profile README
        if readme_state == "exists":
            add(
                "profile_readme_exists", "Profile README exists", "pass",
                "high", f"Profile README found in {login}/{login}.",
                "Keep it current with your best projects.",
                _CATEGORY, 4, 4,
            )
            if readme_text is None:
                add(
                    "profile_readme_content", "Profile README content",
                    "not_assessed", "info",
                    "Profile README exists but its content could not be read.",
                    "Re-run the audit when the API is reachable.",
                    _CATEGORY, 3, 0,
                )
            else:
                sections = profile_readme_sections(readme_text)
                meta = readme_meta(readme_text)
                present = sum(1 for v in sections.values() if v)
                earned = 3 * present / 4
                status = "pass" if present >= 3 else ("warn" if present >= 1 else "fail")
                evidence = (
                    f"Heuristic section scan: {present}/4 sections "
                    f"({', '.join(k for k, v in sections.items() if v) or 'none'}); "
                    f"{meta['length']} characters, {meta['link_count']} links."
                )
                if meta["placeholders"]:
                    evidence += " Placeholder text (e.g. TODO) detected."
                    earned = min(earned, 1.5)
                    if status == "pass":
                        status = "warn"
                add(
                    "profile_readme_content", "Profile README content",
                    status, "medium", evidence,
                    "Add intro, skills, featured projects and contact "
                    "sections to the profile README.",
                    _CATEGORY, 3, earned,
                )
        elif readme_state == "absent":
            add(
                "profile_readme_exists", "Profile README exists", "fail",
                "high",
                f"No profile README (repository {login}/{login} has none).",
                f"Create a public repository named '{login}' with a "
                "README.md introducing yourself, your skills and projects.",
                _CATEGORY, 4, 0,
            )
            add(
                "profile_readme_content", "Profile README content", "fail",
                "medium",
                "No profile README, so no intro/skills/projects/contact "
                "sections are present.",
                "Create the profile README with intro, skills, projects "
                "and contact sections.",
                _CATEGORY, 3, 0,
            )
        else:
            add(
                "profile_readme_exists", "Profile README exists",
                "not_assessed", "info",
                "Profile README was not assessed in this scan.",
                "Re-run without skipping READMEs to assess it.",
                _CATEGORY, 4, 0,
            )
            add(
                "profile_readme_content", "Profile README content",
                "not_assessed", "info",
                "Profile README content was not assessed in this scan.",
                "Re-run without skipping READMEs to assess it.",
                _CATEGORY, 3, 0,
            )

    # Pinned repositories cannot be read reliably via the REST API.
    # Zero points so this structural gap never caps coverage/score.
    add(
        "profile_pinned_repos", "Pinned repositories", "not_assessed", "info",
        "Pinned repositories are not available through the GitHub REST "
        "API, so they were not assessed.",
        "Pin your 4-6 strongest projects from your GitHub profile page.",
        _CATEGORY, 0, 0,
    )

    if readme_state == "exists" and readme_text is not None:
        sections = profile_readme_sections(readme_text)
        length = len(readme_text)
    else:
        sections = {
            "intro": False, "skills": False, "projects": False, "contact": False
        }
        length = len(readme_text) if readme_text else 0

    return {
        "login": login,
        "name": name,
        "bio": bio,
        "avatar_url": avatar_url,
        "location": location,
        "website": website,
        "email": email,
        "twitter": twitter,
        "social_links": links,
        "public_repos": as_int(data.get("public_repos")),
        "followers": as_int(data.get("followers")),
        "following": as_int(data.get("following")),
        "created_at": clean_str(data.get("created_at")),
        "profile_readme": {
            "exists": readme_state == "exists",
            "assessed": readme_state in ("exists", "absent"),
            "length_chars": length,
            "sections": sections,
        },
        "checks": checks,
        "not_assessed": [
            c["id"] for c in checks if c["status"] == "not_assessed"
        ],
    }


# ----------------------------------------------------------------------
# Repository analysis
# ----------------------------------------------------------------------

_SECTION_LABELS = {
    "overview": "Overview / about",
    "features": "Features",
    "tech_stack": "Tech stack",
    "installation": "Installation / setup",
    "usage": "Usage / examples",
    "demo": "Demo / screenshots",
    "contributing": "Contributing",
    "license": "License section",
}
_SECTION_SEVERITY = {
    "overview": "medium",
    "installation": "medium",
    "usage": "medium",
}


def _category_fraction(
    checks: list[dict[str, Any]], category: str
) -> Optional[float]:
    possible = sum(
        c["points_possible"]
        for c in checks
        if c["category"] == category and c["status"] != "not_assessed"
    )
    if possible <= 0:
        return None
    earned = sum(
        c["points_earned"]
        for c in checks
        if c["category"] == category and c["status"] != "not_assessed"
    )
    return earned / possible


def showcase_for(
    repo: dict[str, Any],
    checks: list[dict[str, Any]],
    *,
    description: Optional[str],
    homepage: Optional[str],
    homepage_link_ok: Optional[bool],
    link_checked: bool,
    days: Optional[int],
) -> dict[str, Any]:
    """Transparent weighted showcase score (0-100) with reasons.

    Weights: documentation 30, demo/homepage 20, description 15,
    originality 10, configuration 10, completeness (health) 10,
    stars 5 (log-scaled, minor). Unassessed components are excluded
    and the rest renormalised.
    """
    components: list[tuple[float, float]] = []  # (earned, max)
    reasons: list[str] = []

    doc_fraction = _category_fraction(checks, "documentation")
    if doc_fraction is not None:
        components.append((doc_fraction * 30, 30))
        if doc_fraction >= 0.7:
            reasons.append("Thorough README documentation")
    config_fraction = _category_fraction(checks, "configuration")
    if config_fraction is not None:
        components.append((config_fraction * 10, 10))
        if config_fraction >= 0.7:
            reasons.append("Well configured (license/manifest/community files)")
    health_fraction = _category_fraction(checks, "repository_health")
    if health_fraction is not None:
        components.append((health_fraction * 10, 10))

    if description and len(description) >= SHORT_DESCRIPTION_LENGTH:
        components.append((15, 15))
        reasons.append("Clear one-line description")
    elif description:
        components.append((7, 15))
    else:
        components.append((0, 15))

    if homepage and is_plausible_url(homepage):
        if link_checked and homepage_link_ok is False:
            components.append((5, 20))
        else:
            components.append((20, 20))
            reasons.append("Live demo / homepage linked")
    elif homepage:
        components.append((5, 20))
    else:
        components.append((0, 20))

    if repo.get("archived"):
        components.append((4, 10))
    elif repo.get("fork"):
        components.append((2, 10))
    else:
        components.append((10, 10))
        reasons.append("Original project")

    stars = as_int(repo.get("stargazers_count"))
    components.append((min(5.0, 1.5 * math.log10(1 + stars)), 5))
    if stars >= 10:
        reasons.append(f"{stars} stars")
    if days is not None and days <= 90 and not repo.get("archived"):
        reasons.append("Recently updated")
    if len(repo.get("topics") or []) >= 3:
        reasons.append("Discoverable topics set")

    earned = sum(e for e, _m in components)
    maximum = sum(m for _e, m in components)
    score = round(earned / maximum * 100, 1) if maximum > 0 else 0.0
    return {"score": score, "reasons": reasons[:6]}


def analyze_repository(
    repo: dict[str, Any],
    *,
    readme_state: str = "not_assessed",  # exists | absent | not_assessed
    readme_text: Optional[str] = None,
    readme_size: int = 0,
    root_entries: Optional[list[dict[str, Any]]] = None,
    community_profile: Optional[dict[str, Any]] = None,
    homepage_link_ok: Optional[bool] = None,
    link_checked: bool = False,
    stale_days: int = 180,
    now: datetime,
) -> dict[str, Any]:
    """Build one entry of the ``repositories`` list."""
    name = str(repo.get("name") or "?")
    full_name = str(repo.get("full_name") or name)
    description = clean_str(repo.get("description"))
    homepage = clean_str(repo.get("homepage"))
    topics = [str(t) for t in (repo.get("topics") or [])]
    license_data = repo.get("license") if isinstance(repo.get("license"), dict) else None
    license_name = None
    if license_data:
        license_name = clean_str(license_data.get("spdx_id")) or clean_str(
            license_data.get("name")
        )
    size_kb = as_int(repo.get("size"))
    fork = bool(repo.get("fork"))
    archived = bool(repo.get("archived"))
    days = days_since(repo.get("pushed_at"), now)
    community = derive_community(root_entries, community_profile)
    project_type = detect_project_type(
        repo, community["manifests"], readme_state == "exists"
    )

    checks: list[dict[str, Any]] = []

    def add(*args: Any) -> None:
        checks.append(make_check(*args))

    # --- repository health -------------------------------------------
    if size_kb > 0:
        add(
            "repo_not_empty", "Repository has content", "pass", "critical",
            f"Repository size is {size_kb} KB.",
            "No action needed.", "repository_health", 4, 4,
        )
    elif readme_state == "exists":
        add(
            "repo_not_empty", "Repository has content", "pass", "critical",
            "Size reports 0 KB but a README exists, so the repository "
            "is not empty (GitHub rounds size to whole KB).",
            "No action needed.", "repository_health", 4, 4,
        )
    elif readme_state == "absent":
        add(
            "repo_not_empty", "Repository has content", "fail", "critical",
            "Repository is empty (0 KB, no README).",
            "Push the project code, or delete the placeholder repository.",
            "repository_health", 4, 0,
        )
    else:
        add(
            "repo_not_empty", "Repository has content", "warn", "high",
            "Size reports 0 KB and the README was not assessed, so "
            "emptiness could not be confirmed.",
            "Push code, or re-run with README checks enabled.",
            "repository_health", 4, 2,
        )

    if not description:
        add(
            "repo_description", "Description set and meaningful", "fail",
            "high", "No description set.",
            "Add a one-line description in the About section: what it "
            "does and the main tech used.",
            "repository_health", 4, 0,
        )
    elif len(description) < SHORT_DESCRIPTION_LENGTH or (
        description.lower() == name.lower()
    ):
        add(
            "repo_description", "Description set and meaningful", "warn",
            "medium",
            f"Description is very short ({len(description)} characters): "
            f"'{description}'.",
            "Expand the description to say what the project does and "
            "who it is for.",
            "repository_health", 4, 2,
        )
    else:
        add(
            "repo_description", "Description set and meaningful", "pass",
            "high", f"Description present ({len(description)} characters).",
            "Keep the description in sync with the project.",
            "repository_health", 4, 4,
        )

    if archived:
        add(
            "repo_archived", "Archived status", "pass", "info",
            "Repository is archived (read-only).",
            "Unarchive if the project is active again; otherwise the "
            "archived state signals it is finished.",
            "repository_health", 0, 0,
        )
    elif days is None:
        add(
            "repo_staleness", "Recently updated", "not_assessed", "info",
            "No push timestamp was returned for this repository.",
            "Re-run the audit when the API returns complete data.",
            "repository_health", 3, 0,
        )
    elif days <= stale_days:
        add(
            "repo_staleness", "Recently updated", "pass", "low",
            f"Last pushed {days} day(s) ago.",
            "No action needed.", "repository_health", 3, 3,
        )
    else:
        add(
            "repo_staleness", "Recently updated", "warn", "low",
            f"Not updated in {days} days (threshold: {stale_days} days).",
            "Push an update if the project is active, or note its "
            "status in the README / archive it if finished.",
            "repository_health", 3, 1,
        )

    default_branch = clean_str(repo.get("default_branch"))
    add(
        "repo_default_branch", "Default branch set",
        "pass" if default_branch else "warn", "low",
        f"Default branch is '{default_branch}'."
        if default_branch
        else "No default branch reported (often an empty repository).",
        "Push an initial commit so a default branch exists.",
        "repository_health", 1, 1 if default_branch else 0,
    )
    if fork:
        add(
            "repo_fork", "Fork status", "pass", "info",
            "Repository is a fork.",
            "Note in the README what you changed relative to upstream.",
            "repository_health", 0, 0,
        )

    # --- documentation ------------------------------------------------
    sections = {key: False for key in _SECTION_LABELS}
    readme_length = 0
    content_assessed = readme_state == "exists" and readme_text is not None
    if readme_state == "exists":
        add(
            "repo_readme_exists", "README exists", "pass", "high",
            "README found.",
            "Keep the README current with the project.",
            "documentation", 5, 5,
        )
        if content_assessed:
            assert readme_text is not None
            sections = readme_sections(readme_text)
            meta = readme_meta(readme_text)
            readme_length = meta["length"]
            if readme_length >= 500 and not meta["placeholders"]:
                add(
                    "repo_readme_length", "README has substance", "pass",
                    "medium",
                    f"README is {readme_length} characters with "
                    f"{meta['link_count']} link(s).",
                    "No action needed.", "documentation", 2, 2,
                )
            elif readme_length >= 100:
                evidence = f"README is {readme_length} characters."
                if meta["placeholders"]:
                    evidence += " Placeholder text (e.g. TODO) detected."
                add(
                    "repo_readme_length", "README has substance", "warn",
                    "medium", evidence,
                    "Expand the README: overview, features, tech stack, "
                    "setup and usage; remove placeholder text.",
                    "documentation", 2, 1,
                )
            else:
                add(
                    "repo_readme_length", "README has substance", "fail",
                    "medium",
                    f"README is only {readme_length} characters.",
                    "Expand the README: overview, features, tech stack, "
                    "setup and usage.",
                    "documentation", 2, 0,
                )
            for key, label in _SECTION_LABELS.items():
                present = sections[key]
                add(
                    f"repo_readme_section_{key}", f"README section: {label}",
                    "pass" if present else "warn",
                    _SECTION_SEVERITY.get(key, "low"),
                    f"Heuristic scan {'found' if present else 'did not find'} "
                    f"a {label.lower()} section.",
                    f"Add a '{label}' section to the README.",
                    "documentation", 1, 1 if present else 0,
                )
        else:
            readme_length = readme_size
            add(
                "repo_readme_length", "README has substance", "not_assessed",
                "info",
                "README exists but its content could not be read "
                "(size limit or fetch failure).",
                "Re-run the audit when the API is reachable.",
                "documentation", 2, 0,
            )
            for key, label in _SECTION_LABELS.items():
                add(
                    f"repo_readme_section_{key}", f"README section: {label}",
                    "not_assessed", "info",
                    "README content was not assessed in this scan.",
                    "Re-run without skipping READMEs to assess sections.",
                    "documentation", 1, 0,
                )
    elif readme_state == "absent":
        add(
            "repo_readme_exists", "README exists", "fail", "high",
            "No README found.",
            "Add a README.md: what the project is, screenshots/demo, "
            "tech stack, and how to run it.",
            "documentation", 5, 0,
        )
        add(
            "repo_readme_length", "README has substance", "fail", "medium",
            "No README, so there is no documentation content.",
            "Add a README.md with overview, features, setup and usage.",
            "documentation", 2, 0,
        )
        for key, label in _SECTION_LABELS.items():
            add(
                f"repo_readme_section_{key}", f"README section: {label}",
                "warn", _SECTION_SEVERITY.get(key, "low"),
                f"No README, so no {label.lower()} section is present.",
                f"Add a README with a '{label}' section.",
                "documentation", 1, 0,
            )
    else:
        add(
            "repo_readme_exists", "README exists", "not_assessed", "info",
            "README was not assessed in this scan.",
            "Re-run without skipping READMEs to assess it.",
            "documentation", 5, 0,
        )
        add(
            "repo_readme_length", "README has substance", "not_assessed",
            "info", "README content was not assessed in this scan.",
            "Re-run without skipping READMEs to assess it.",
            "documentation", 2, 0,
        )
        for key, label in _SECTION_LABELS.items():
            add(
                f"repo_readme_section_{key}", f"README section: {label}",
                "not_assessed", "info",
                "README content was not assessed in this scan.",
                "Re-run without skipping READMEs to assess sections.",
                "documentation", 1, 0,
            )

    # --- project showcase ---------------------------------------------
    if not homepage:
        add(
            "repo_homepage", "Homepage / live demo link", "warn", "medium",
            "No homepage / live-demo link set.",
            "Add the live demo URL in the About section if the project "
            "is deployed.",
            "project_showcase", 4, 0,
        )
    elif not is_plausible_url(homepage):
        add(
            "repo_homepage", "Homepage / live demo link", "warn", "medium",
            f"Homepage '{homepage}' does not look like a valid URL "
            "(needs http(s):// and a host).",
            "Fix the homepage to a full https:// URL in the About section.",
            "project_showcase", 4, 1,
        )
    else:
        add(
            "repo_homepage", "Homepage / live demo link", "pass", "medium",
            f"Homepage set to {homepage}.",
            "Keep the demo deployment working.",
            "project_showcase", 4, 4,
        )
        if link_checked:
            add(
                "repo_homepage_link", "Homepage link responds",
                "pass" if homepage_link_ok else "fail", "high",
                f"Homepage link "
                f"{'responded' if homepage_link_ok else 'did not respond'}: "
                f"{homepage}",
                "Fix the deployment or update the homepage URL.",
                "project_showcase", 2, 2 if homepage_link_ok else 0,
            )
        else:
            add(
                "repo_homepage_link", "Homepage link responds",
                "not_assessed", "info",
                "Link checking was not enabled for this scan.",
                "Re-run with link checking to verify the homepage responds.",
                "project_showcase", 2, 0,
            )

    if len(topics) >= 3:
        add(
            "repo_topics", "Topics set", "pass", "medium",
            f"{len(topics)} topics set: {', '.join(topics[:8])}.",
            "Keep topics aligned with the stack/domain.",
            "project_showcase", 3, 3,
        )
    elif topics:
        add(
            "repo_topics", "Topics set", "warn", "medium",
            f"Only {len(topics)} topic(s) set.",
            "Add 5-10 topics (language, framework, domain) in the "
            "About section.",
            "project_showcase", 3, 1.5,
        )
    else:
        add(
            "repo_topics", "Topics set", "warn", "medium",
            "No topics set.",
            "Add 5-10 topics (language, framework, domain) in the "
            "About section so the repo is discoverable.",
            "project_showcase", 3, 0,
        )

    # --- configuration & community ------------------------------------
    if license_name and license_name != "NOASSERTION":
        add(
            "repo_license", "License detected", "pass", "medium",
            f"License detected: {license_name}.",
            "No action needed.", "configuration", 3, 3,
        )
    elif license_name == "NOASSERTION":
        add(
            "repo_license", "License detected", "warn", "medium",
            "A license file exists but GitHub could not identify it.",
            "Use a standard license text (e.g. MIT) in a LICENSE file "
            "so it is detected.",
            "configuration", 3, 1.5,
        )
    else:
        add(
            "repo_license", "License detected", "warn", "medium",
            "No license detected.",
            "Add a LICENSE file (MIT is a good default) so others know "
            "how they may use the code.",
            "configuration", 3, 0,
        )

    if project_type not in ("Documentation", "Unknown"):
        gitignore = community["gitignore"]
        if gitignore is None:
            add(
                "repo_gitignore", ".gitignore present", "not_assessed",
                "info", "Repository contents could not be listed.",
                "Re-run the audit when the API is reachable.",
                "configuration", 2, 0,
            )
        else:
            add(
                "repo_gitignore", ".gitignore present",
                "pass" if gitignore else "warn", "low",
                ".gitignore found at the repository root."
                if gitignore
                else "No .gitignore at the repository root.",
                "Add a .gitignore for your stack (GitHub offers templates).",
                "configuration", 2, 2 if gitignore else 0,
            )

    if project_type in EXPECTED_MANIFESTS:
        expected = EXPECTED_MANIFESTS[project_type]
        if root_entries is None:
            add(
                "repo_manifest", "Build/dependency manifest", "not_assessed",
                "info", "Repository contents could not be listed.",
                "Re-run the audit when the API is reachable.",
                "configuration", 3, 0,
            )
        else:
            if project_type == ".NET":
                present = any(
                    m.endswith((".csproj", ".sln"))
                    for m in community["manifests"]
                )
                expected_text = "a .csproj/.sln file"
            else:
                present = any(m in community["manifests"] for m in expected)
                expected_text = " or ".join(expected)
            add(
                "repo_manifest", "Build/dependency manifest",
                "pass" if present else "warn", "medium",
                f"Manifest found ({', '.join(community['manifests'])})."
                if present
                else f"No {expected_text} found for this {project_type} "
                "project, so dependencies/build steps are not declared.",
                f"Add {expected_text} declaring dependencies and build "
                "configuration.",
                "configuration", 3, 3 if present else 0,
            )

    workflows = community["workflows"]
    if workflows is None:
        add(
            "repo_ci", "CI workflows", "not_assessed", "info",
            "A .github directory exists but its contents were not "
            "listed within the API-call budget, so CI presence is "
            "unknown.",
            "Add a GitHub Actions workflow under .github/workflows/ "
            "if you want CI.",
            "configuration", 1, 0,
        )
    else:
        add(
            "repo_ci", "CI workflows",
            "pass" if workflows else "warn", "low",
            "GitHub Actions workflows detected."
            if workflows
            else "No CI workflows detected (optional bonus).",
            "Optionally add a GitHub Actions workflow to build/test "
            "on push.",
            "configuration", 1, 1 if workflows else 0,
        )

    community_checks = (
        ("community_contributing", "Contributing guide", "contributing", 1.0,
         "Add a CONTRIBUTING.md explaining how to set up and contribute."),
        ("community_code_of_conduct", "Code of conduct", "code_of_conduct", 0.5,
         "Add a CODE_OF_CONDUCT.md (GitHub offers a template)."),
        ("community_security", "Security policy", "security", 0.5,
         "Add a SECURITY.md explaining how to report vulnerabilities."),
        ("community_issue_templates", "Issue templates", "issue_templates", 0.5,
         "Add issue templates under .github/ISSUE_TEMPLATE/."),
        ("community_pr_template", "Pull request template", "pr_template", 0.5,
         "Add a pull request template under .github/."),
    )
    for check_id, label, key, points, fix in community_checks:
        value = community[key]
        if value is None:
            add(
                check_id, label, "not_assessed", "info",
                f"{label} presence could not be determined within the "
                "API-call budget.",
                fix, "configuration", points, 0,
            )
        else:
            add(
                check_id, label, "pass" if value else "warn", "low",
                f"{label} {'found' if value else 'not found'}.",
                fix, "configuration", points, points if value else 0,
            )

    score = repo_score(checks)
    return {
        "name": name,
        "full_name": full_name,
        "url": clean_str(repo.get("html_url")) or "",
        "description": description,
        "homepage": homepage,
        "language": clean_str(repo.get("language")),
        "topics": topics,
        "license": license_name if license_name != "NOASSERTION" else None,
        "stars": as_int(repo.get("stargazers_count")),
        "forks": as_int(repo.get("forks_count")),
        "size_kb": size_kb,
        "fork": fork,
        "archived": archived,
        "default_branch": default_branch,
        "pushed_at": clean_str(repo.get("pushed_at")),
        "days_since_push": days,
        "project_type": project_type,
        "score": score,
        "grade": grade_for(score),
        "checks": checks,
        "documentation": {
            "readme_exists": readme_state == "exists",
            "readme_assessed": readme_state in ("exists", "absent"),
            "readme_length": readme_length,
            "sections": sections,
        },
        "community": community,
        "showcase": showcase_for(
            repo,
            checks,
            description=description,
            homepage=homepage,
            homepage_link_ok=homepage_link_ok,
            link_checked=link_checked,
            days=days,
        ),
    }


# ----------------------------------------------------------------------
# Portfolio aggregation
# ----------------------------------------------------------------------

_EASY_CHECK_IDS = {
    "repo_description",
    "repo_topics",
    "repo_homepage",
    "repo_license",
    "repo_gitignore",
}


def _eligible(repositories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Repos eligible for showcase/pin rankings (original, active)."""
    eligible = [r for r in repositories if not r["archived"] and not r["fork"]]
    return eligible or list(repositories)


def _quick_win_repos(
    repositories: list[dict[str, Any]], top: int
) -> list[str]:
    ranked: list[tuple[float, str]] = []
    for repo in repositories:
        if repo["archived"]:
            continue
        easy = [
            c
            for c in repo["checks"]
            if c["id"] in _EASY_CHECK_IDS and c["status"] in ("fail", "warn")
        ]
        if not 1 <= len(easy) <= 4:
            continue
        fixed_checks = [
            (
                {**c, "status": "pass", "points_earned": c["points_possible"]}
                if c["id"] in _EASY_CHECK_IDS
                else c
            )
            for c in repo["checks"]
        ]
        potential = repo_score(fixed_checks)
        gain = potential - repo["score"]
        if gain >= 5 and potential >= 60:
            ranked.append((gain, repo["name"]))
    ranked.sort(key=lambda item: (-item[0], item[1].lower()))
    return [name for _gain, name in ranked[:top]]


def _possible_duplicates(
    repositories: list[dict[str, Any]],
) -> list[list[str]]:
    def normalize(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", name.lower())

    pairs: list[list[str]] = []
    for i, first in enumerate(repositories):
        for second in repositories[i + 1 :]:
            name_a, name_b = normalize(first["name"]), normalize(second["name"])
            similar = False
            if name_a and name_b:
                if name_a == name_b:
                    similar = True
                elif min(len(name_a), len(name_b)) >= 5 and (
                    name_a in name_b or name_b in name_a
                ):
                    similar = True
                elif difflib.SequenceMatcher(None, name_a, name_b).quick_ratio() >= 0.85:
                    similar = (
                        difflib.SequenceMatcher(None, name_a, name_b).ratio()
                        >= 0.85
                    )
            if not similar:
                desc_a = (first["description"] or "").strip().lower()
                desc_b = (second["description"] or "").strip().lower()
                if len(desc_a) >= 20 and len(desc_b) >= 20:
                    similar = (
                        difflib.SequenceMatcher(None, desc_a, desc_b).ratio()
                        >= 0.9
                    )
            if similar:
                pairs.append([first["name"], second["name"]])
            if len(pairs) >= 20:
                return pairs
    return pairs


def build_portfolio(
    repositories: list[dict[str, Any]], top: int = 5
) -> dict[str, Any]:
    total = len(repositories)
    forks = sum(1 for r in repositories if r["fork"])
    language_counts = Counter(
        r["language"] for r in repositories if r["language"]
    )
    languages = [
        {"language": language, "repos": count}
        for language, count in sorted(
            language_counts.items(), key=lambda kv: (-kv[1], kv[0].lower())
        )
    ]
    eligible = _eligible(repositories)
    by_showcase = sorted(
        eligible,
        key=lambda r: (-r["showcase"]["score"], -r["score"], r["name"].lower()),
    )
    by_presentation = sorted(
        eligible,
        key=lambda r: (-r["score"], -r["showcase"]["score"], r["name"].lower()),
    )
    needs = sorted(
        (r for r in repositories if r["score"] < 60 and not r["archived"]),
        key=lambda r: (r["score"], r["name"].lower()),
    )
    return {
        "total": total,
        "original": total - forks,
        "forks": forks,
        "archived": sum(1 for r in repositories if r["archived"]),
        "documented": sum(
            1 for r in repositories if r["documentation"]["readme_exists"]
        ),
        "with_demo": sum(1 for r in repositories if r["homepage"]),
        "with_description": sum(1 for r in repositories if r["description"]),
        "with_license": sum(1 for r in repositories if r["license"]),
        "languages": languages,
        "top_showcase": [r["name"] for r in by_showcase[:3]],
        "top_presentation": [r["name"] for r in by_presentation[:5]],
        "quick_win_repos": _quick_win_repos(repositories, top),
        "needs_improvement": [r["name"] for r in needs[:top]],
        "possible_duplicates": _possible_duplicates(repositories),
        "fork_ratio": round(forks / total, 3) if total else 0.0,
    }
