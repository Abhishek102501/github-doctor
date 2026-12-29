"""Allow ``python -m github_doctor`` (same CLI as ``github-doctor``)."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
