"""Copy values from .env into this repo's GitHub Actions secrets, without ever printing them.

Usage:
  py sync_secrets.py --check   # only say which keys were found in .env; sends nothing
  py sync_secrets.py           # send them to GitHub Secrets

Needs the GitHub CLI (gh), logged in. Each value goes straight from .env into gh's input,
so it never appears on screen, in the terminal history or in a command line.
"""
import subprocess
import sys

from dotenv import dotenv_values

# Only these keys are sent. Anything else in .env stays on the laptop.
KEYS = ["IG_ACCESS_TOKEN", "IG_USER_ID"]
PLACEHOLDERS = {"paste-your-long-lived-token-here", "17841400000000000"}


def main() -> None:
    check_only = "--check" in sys.argv
    values = dotenv_values(".env")

    missing = [k for k in KEYS if not (values.get(k) or "").strip() or values[k].strip() in PLACEHOLDERS]
    if missing:
        sys.exit(f"Not set in .env (or still a placeholder): {', '.join(missing)}. Nothing was sent.")

    repo = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                          capture_output=True, text=True)
    if repo.returncode != 0:
        sys.exit("Could not find the GitHub repo. Run this inside the project folder, logged in with gh.")
    repo_name = repo.stdout.strip()

    for key in KEYS:
        if check_only:
            print(f"found  {key}  (would be sent to {repo_name})")
            continue
        result = subprocess.run(["gh", "secret", "set", key, "--repo", repo_name],
                                input=values[key].strip(), capture_output=True, text=True)
        if result.returncode != 0:
            sys.exit(f"Failed to set {key}. gh said: {result.stderr.strip()}")
        print(f"set    {key}  on {repo_name}")


if __name__ == "__main__":
    main()
