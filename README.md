# Repo Doctor 🩺

Audit any GitHub user's public repos from your terminal. Python standard library only — no installs, no token.

Checks each repo for:
- Empty repo (no code)
- Missing description
- Missing homepage / live link
- Missing topics
- Missing README
- Stale (no push in 180+ days, configurable)

## Usage

```bash
cd repo-doctor
python3 repo_doctor.py check Abhishek102501
python3 repo_doctor.py check Abhishek102501 --json
python3 repo_doctor.py check <username> --stale-days 90 --include-forks
python3 repo_doctor.py check <username> --skip-readme   # faster, fewer API calls
```

Make it a real command:

```bash
chmod +x repo_doctor.py
ln -s "$PWD/repo_doctor.py" ~/.local/bin/repo-doctor
repo-doctor check Abhishek102501
```

## Notes

- Uses the public GitHub API: 60 requests/hour unauthenticated. README checks use 1 request per non-empty repo, so use `--skip-readme` if you hit the limit.
- Forks are skipped by default; add `--include-forks` to include them.
- Exit code 0 on success, 1 on user-not-found/rate-limit, 2 on network error.
