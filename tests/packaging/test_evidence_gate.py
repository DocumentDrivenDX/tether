import asyncio
from pathlib import Path
from textwrap import dedent

import pytest
from process import run_command


@pytest.mark.parametrize(
    ("pages", "code", "expected"),
    [
        ("", 0, 1),
        ("[]", 0, 1),
        ('["README.md"]', 1, 1),
        ('["README.md"]', 0, 0),
        ('["README.md"]\n["src/tether/example.py"]', 0, 2),
    ],
)
def test_light_exemption_requires_successful_nonempty_listing(pages, code, expected):
    workflow = Path(".github/workflows/full.yml").read_text()
    start = workflow.index("          light=")
    end = workflow.index("          h=$(git ls-files", start)
    script = (
        'gh() { printf "%s" "$pages"; return "$code"; }\n'
        "pages=$1 code=$2 GITHUB_REPOSITORY=example PR=1\n"
        + dedent(workflow[start:end])
        + "exit 2\n"
    )
    result = asyncio.run(run_command(["/bin/bash", "-ec", script, "gate", pages, str(code)]))
    assert result.returncode == expected


GH_BY_ENDPOINT = """gh() {
  case "$*" in
    *actions/workflows/full.yml/runs*head_sha=0*event=pull_request*)
      printf "%s" "$runs"; return "$runs_code" ;;
    *actions/runs/*/jobs*) printf "%s" "$jobs"; return "$jobs_code" ;;
    *) printf "1"; return 0 ;;
  esac
}
"""


@pytest.mark.parametrize(
    ("labels", "runs", "runs_code", "jobs", "jobs_code", "expected"),
    [
        ('["ci:full"]', "7", 0, "1", 0, 0),
        ('["ci:full"]', "7", 0, "0\n1", 0, 0),
        ('["ci:full"]', "6\n7", 0, "1", 0, 0),
        ('["ci:full"]', "7", 0, "0", 0, 2),
        ('["ci:full"]', "7", 0, "", 0, 2),
        ('["ci:full"]', "", 0, "1", 0, 2),
        ('["ci:full"]', "7", 1, "1", 0, 1),
        ('["ci:full"]', "7", 0, "1", 1, 1),
        ('["other"]', "7", 0, "1", 0, 2),
        ("[]", "7", 0, "1", 0, 2),
    ],
)
def test_label_pass_requires_a_green_web_job_in_a_full_pull_request_run(
    labels, runs, runs_code, jobs, jobs_code, expected
):
    workflow = Path(".github/workflows/full.yml").read_text()
    start = workflow.index('          if echo "$LABELS"')
    end = workflow.index('          echo "::error::No valid evidence', start)
    script = (
        GH_BY_ENDPOINT
        + "LABELS=$1 runs=$2 runs_code=$3 jobs=$4 jobs_code=$5\n"
        + "GITHUB_REPOSITORY=example HEAD_SHA=0\n"
        + dedent(workflow[start:end])
        + "exit 2\n"
    )
    args = [labels, runs, str(runs_code), jobs, str(jobs_code)]
    result = asyncio.run(run_command(["/bin/bash", "-ec", script, "gate", *args]))
    assert result.returncode == expected


def test_full_workflow_runs_only_on_pull_request_events():
    workflow = Path(".github/workflows/full.yml").read_text()
    triggers = workflow[workflow.index("\non:\n") : workflow.index("\nconcurrency:")]
    assert "pull_request:" in triggers
    assert "workflow_dispatch" not in triggers
    assert "schedule" not in triggers
    gate = workflow[workflow.index("  evidence-gate:") :]
    assert "\n    if: always()\n" in gate


def test_no_other_workflow_reports_the_pull_request_check_names():
    for path in sorted(Path(".github/workflows").glob("*.yml")):
        if path.name == "full.yml":
            continue
        jobs = path.read_text().split("\njobs:\n", 1)[1]
        ids = {
            line[2:-1]
            for line in jobs.splitlines()
            if line.startswith("  ") and not line.startswith("   ") and line.endswith(":")
        }
        assert not ids & {"web", "evidence-gate"}, path
