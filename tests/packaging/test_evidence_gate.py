"""The lightweight PR exemption needs a complete, nonempty file listing."""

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
    workflow = Path(".github/workflows/checks.yml").read_text()
    start = workflow.index("          light=")
    end = workflow.index("          h=$(git ls-files", start)
    # Exit 2 represents reaching the ordinary evidence check.
    script = (
        'gh() { printf "%s" "$pages"; return "$code"; }\n'
        "pages=$1 code=$2 GITHUB_REPOSITORY=example PR=1\n"
        + dedent(workflow[start:end])
        + "exit 2\n"
    )
    result = asyncio.run(run_command(["/bin/bash", "-ec", script, "gate", pages, str(code)]))
    assert result.returncode == expected
