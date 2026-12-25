import asyncio
import json
import shutil
from pathlib import Path
from textwrap import dedent

import pytest
from process import Result, run_command

GIT = shutil.which("git") or "/usr/bin/git"
MARKER = "QUIGLY ZEBRA MARKER 7391"
HEAD_MODULE = '"""Fabricated module."""\n\nVALUE = 1\n'
BASE_MODULE = f'"""Fabricated module."""\n\n# {MARKER}\nVALUE = 1\n'
DOCTEST_MODULE = '"""Fabricated module.\n\n>>> VALUE + 1\n2\n"""\n\nVALUE = 1\n'
SUPPRESSION_MODULE = '"""Fabricated module."""\n\nVALUE = 1  # noqa: E501\n'


@pytest.mark.parametrize(
    ("pages", "code", "expected"),
    [
        ("", 0, 1),
        ("[]", 0, 1),
        ('[{"filename": "README.md", "status": "modified"}]', 1, 1),
        ('[{"filename": "README.md", "status": "modified"}]', 0, 0),
        (
            '[{"filename": "README.md", "status": "modified"}]\n'
            '[{"filename": "src/tether/example.py", "status": "modified"}]',
            0,
            2,
        ),
    ],
)
def test_light_exemption_requires_successful_nonempty_listing(pages, code, expected):
    workflow = Path(".github/workflows/checks.yml").read_text()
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


def _workflow_run_block() -> str:
    workflow = Path(".github/workflows/checks.yml").read_text(encoding="utf-8")
    step = workflow.index("      - name: Evidence gate\n")
    start = workflow.index("        run: |\n", step) + len("        run: |\n")
    return dedent(workflow[start:])


async def _git(cwd: Path, *arguments: str) -> str:
    result = await run_command([GIT, *arguments], cwd=cwd)
    assert result.returncode == 0, result.stderr
    return result.stdout


async def _fixture_repository(
    tmp_path: Path, base_source: str, head_source: str, readers: dict[str, str]
) -> str:
    module = tmp_path / "src" / "module.py"
    module.parent.mkdir(parents=True)
    module.write_text(base_source, encoding="utf-8")
    for name, content in readers.items():
        reader = tmp_path / name
        reader.parent.mkdir(parents=True, exist_ok=True)
        reader.write_text(content, encoding="utf-8")
    identity = ["-c", "user.name=gate", "-c", "user.email=gate@example.test"]
    await _git(tmp_path, "init", "-q")
    await _git(tmp_path, "add", "-A")
    await _git(tmp_path, *identity, "commit", "-qm", "base")
    base_sha = (await _git(tmp_path, "rev-parse", "HEAD")).strip()
    module.write_text(head_source, encoding="utf-8")
    await _git(tmp_path, "add", "-A")
    await _git(tmp_path, *identity, "commit", "-qm", "head")
    return base_sha


async def _run_gate(cwd: Path, base_sha: str) -> Result:
    pages = json.dumps([{"filename": "src/module.py", "status": "modified"}])
    script = (
        'gh() { printf "%s" "$GATE_PAGES"; }\n'
        f"GATE_PAGES='{pages}'\n"
        "PR=7 LABELS='[]' RESULTS=skipped GITHUB_REPOSITORY=example\n"
        f"BASE_SHA={base_sha}\n" + _workflow_run_block()
    )
    return await run_command(["/bin/bash", "-ec", script], cwd=cwd)


def _gate(tmp_path: Path, base_source: str, head_source: str, readers: dict[str, str]) -> Result:
    base_sha = asyncio.run(_fixture_repository(tmp_path, base_source, head_source, readers))
    return asyncio.run(_run_gate(tmp_path, base_sha))


def test_doc_test_reading_removed_comment_keeps_full_evidence(tmp_path):
    readers = {"tests/test_docs_examples.py": f'DOC_NOTE = "{MARKER}"\n'}
    result = _gate(tmp_path, BASE_MODULE, HEAD_MODULE, readers)
    assert result.returncode == 1
    assert "pass (d)" not in result.stdout


def test_source_reading_test_or_build_script_reads_removed_comment_keeps_full_evidence(tmp_path):
    readers = {"Makefile": f"NOTE ?= {MARKER}\n"}
    result = _gate(tmp_path, BASE_MODULE, HEAD_MODULE, readers)
    assert result.returncode == 1
    assert "pass (d)" not in result.stdout


def test_removed_doctest_code_block_keeps_full_evidence(tmp_path):
    result = _gate(tmp_path, DOCTEST_MODULE, HEAD_MODULE, {})
    assert result.returncode == 1
    assert "pass (d)" not in result.stdout
    assert "removed a doctest code block" in result.stderr


def test_suppression_removal_keeps_full_evidence(tmp_path):
    result = _gate(tmp_path, SUPPRESSION_MODULE, HEAD_MODULE, {})
    assert result.returncode == 1
    assert "pass (d)" not in result.stdout
    assert "suppression comment" in result.stderr


def test_pure_comment_deletion_skips_full_suite_evidence(tmp_path):
    result = _gate(tmp_path, BASE_MODULE, HEAD_MODULE, {})
    assert result.returncode == 0
    assert "pass (d): tool-checked comment-only change" in result.stdout
