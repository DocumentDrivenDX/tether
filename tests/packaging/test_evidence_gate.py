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


@pytest.mark.parametrize(
    ("labels", "pages", "code", "expected"),
    [
        ('["ci:full"]', "1", 0, 0),
        ('["ci:full"]', "0\n1", 0, 0),
        ('["ci:full"]', "0", 0, 2),
        ('["ci:full"]', "", 0, 2),
        ('["ci:full"]', "1", 1, 1),
        ('["other"]', "1", 0, 2),
        ("[]", "1", 0, 2),
    ],
)
def test_label_pass_requires_a_green_web_check_run_on_the_head(labels, pages, code, expected):
    workflow = Path(".github/workflows/full.yml").read_text()
    start = workflow.index('          if echo "$LABELS"')
    end = workflow.index('          echo "::error::No valid evidence', start)
    script = (
        'gh() { printf "%s" "$pages"; return "$code"; }\n'
        "LABELS=$1 pages=$2 code=$3 GITHUB_REPOSITORY=example HEAD_SHA=0\n"
        + dedent(workflow[start:end])
        + "exit 2\n"
    )
    result = asyncio.run(
        run_command(["/bin/bash", "-ec", script, "gate", labels, pages, str(code)])
    )
    assert result.returncode == expected


def test_evidence_gate_runs_on_every_pull_request_event():
    workflow = Path(".github/workflows/full.yml").read_text()
    gate = workflow[workflow.index("  evidence-gate:") :]
    condition = gate[gate.index("    if:") : gate.index("\n", gate.index("    if:"))]
    assert condition == "    if: always() && github.event_name == 'pull_request'"
    assert "RESULTS" not in gate
