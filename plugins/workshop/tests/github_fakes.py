"""GitHub's answers for a commit's checks and the runs behind them, in the shapes it sends."""

from unittest import mock

from workshop.etags import cut
from workshop.shell import ToolError

DEPENDABOT, CODEQL, OWN = "dynamic/dependabot/dependabot-updates", "dynamic/github-code-scanning/codeql", ".github/workflows/ci.yml"
FULL = "fd9cda6df8062dc6d97e07008385ed21c846910e"


def job(number, name="Dependabot", conclusion="failure", link=None):
    return {"name": name, "status": "completed", "conclusion": conclusion, "head_sha": FULL, "app": {"slug": "github-actions"},
            "details_url": f"https://github.com/o/r/actions/runs/{number}/job/{number}0" if link is None else link}


def github(commits, runs, asked=None):
    """Stands in for etags.read. commits maps a ref to its check runs, and runs a run's id to its path, or is the error that read gives."""

    def answer(url, shape, cwd=None, *, stored=False):
        if asked is not None:
            asked.append(url)
        if "/actions/runs?" in url:
            if isinstance(runs, Exception):
                raise runs
            listed = [{"id": number, "event": "dynamic", "path": path} for number, path in runs.items()] if f"head_sha={FULL}&" in url else []
            return cut({"total_count": len(listed), "workflow_runs": listed}, shape)
        ref = url.split("/commits/")[1].split("/")[0]
        return cut({"check_runs": commits.get(ref, [])} if "/check-runs" in url else {"statuses": []}, shape)

    return mock.patch("workshop.etags.read", side_effect=answer)


OFFLINE = ToolError("gh api failed: offline")
