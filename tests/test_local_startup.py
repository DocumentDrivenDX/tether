"""One-command startup uses bounded discovery and the normal native model/approval path."""

from __future__ import annotations

import asyncio
import json

import httpx2 as httpx
import pytest
from test_compatible_loopback import wire_response
from textual.widgets import Input
from tui_event_waits import (
    let_pilot_screen_wait_use_outer_owner,
    observe_session_shows,
    wait_for_state_or_operation,
)

from tether.adapters.openai_compat import OpenAICompatModel
from tether.cli import local
from tether.cli.command import parser
from tether.cli.local import LocalModelOptions, ServedModel, local_profile, options
from tether.cli.profile import ReferenceModelProfile
from tether.models import complete
from tether.tui import DemoApp
from tether.types import ModelUnavailable

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def pilot_screen_watchdog(monkeypatch):
    let_pilot_screen_wait_use_outer_owner(monkeypatch)


def test_options_enable_current_workspace_and_validate_combinations(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = parser().parse_args(["--openai-api-baseurl=http://localhost:18001/v1"])
    chosen = options(args)
    assert chosen is not None
    assert chosen.workspace == tmp_path
    assert chosen.authorization_file is None
    assert chosen.output_tokens == 1024
    assert options(parser().parse_args([])) is None
    for argv in (
        ["--model", "explicit"],
        ["--output-tokens", "0"],
        ["--model-config", "profile.json", "--base-url", "http://localhost:1/v1"],
        ["--base-url", "http://localhost:1/v1", "--output-tokens", "0"],
    ):
        with pytest.raises(ValueError, match=r"require|Choose|greater"):
            options(parser().parse_args(argv))


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/model",
        "http://example.org/v1",
        "".join(("http://", "user", "@example.org/v1")),
        "http://localhost/v1?q=x",
    ],
    ids=["file-scheme", "remote-host", "userinfo", "query"],
)
def test_anonymous_shortcut_requires_explicit_loopback_url(url, tmp_path):
    with pytest.raises(ValueError, match=r"HTTP|loopback"):
        LocalModelOptions(base_url=url, workspace=tmp_path)


async def test_authenticated_cleartext_http_requires_loopback(
    tmp_path, model_request, limits, monkeypatch
):
    token = tmp_path / "authorization.txt"
    token.write_text(" ".join(("Bearer", "fabricated-token")), encoding="utf-8")
    with pytest.raises(ValueError, match=r"loopback|HTTPS"):
        LocalModelOptions(
            base_url="http://192.168.1.10:8000/v1",
            workspace=tmp_path,
            authorization_file=token,
        )
    LocalModelOptions(
        base_url="http://127.0.0.1:8000/v1", workspace=tmp_path, authorization_file=token
    )
    LocalModelOptions(
        base_url="https://192.168.1.10:8000/v1", workspace=tmp_path, authorization_file=token
    )
    with pytest.raises(ValueError, match=r"loopback|HTTPS"):
        ReferenceModelProfile(
            id="fabricated",
            base_url="http://192.168.1.10:8000/v1",
            model_name="fabricated-wire-model",
            authorization_file=token,
            output_limit_field="max_tokens",
            context_window_tokens=4096,
            output_tokens=1024,
            safety_margin_tokens=128,
        )

    def no_open(*_args, **_kwargs):
        raise AssertionError("model discovery attempted cleartext egress")

    monkeypatch.setattr(local, "build_opener", no_open)
    with pytest.raises(ValueError, match=r"loopback|HTTPS"):
        local.model_metadata("http://192.168.1.10:8000/v1", "Bearer fabricated-token")

    class Credential:
        async def authorization(self) -> str:
            return " ".join(("Bearer", "fabricated-token"))

    with pytest.raises(ValueError, match="insecure_base_url"):
        OpenAICompatModel(
            base_url="http://192.168.1.10:8000/v1",
            tiers={"demo": "fabricated-wire-model"},
            limits=limits,
            output_limit_field="max_tokens",
            application_credential=Credential(),
        )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=wire_response(),
        )

    model = OpenAICompatModel(
        base_url="http://192.168.1.10:8000/v1",
        tiers={"demo": "fabricated-wire-model"},
        limits=limits,
        output_limit_field="max_tokens",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(ModelUnavailable, match="insecure_base_url"):
            await complete(
                model,
                model_request.model_copy(
                    update={"identity_mode": "caller", "credential": Credential()}
                ),
            )
    finally:
        await model.aclose()
    assert not seen


async def test_discovery_profiles_and_explicit_overrides(tmp_path, monkeypatch):
    def metadata(*_):
        return [
            ServedModel(id="reasoner"),
            ServedModel(
                id="fixture-chat", context_length=64000, top_provider={"max_completion_tokens": 512}
            ),
        ]

    monkeypatch.setattr(local, "model_metadata", metadata)
    selected = LocalModelOptions(base_url="http://localhost:1/v1", workspace=tmp_path)
    profile = await local_profile(selected)
    assert profile.model_name == "fixture-chat"
    assert profile.context_window_tokens == 64000
    assert profile.context_source == "server"
    assert profile.output_tokens == 512
    assert profile.identity_mode == "anonymous"
    assert profile.authorization_file is None
    assert profile.tokenizer_profile is None
    other = await local_profile(selected.model_copy(update={"model_name": "reasoner"}))
    assert other.context_source == "starter"
    assert other.context_window_tokens == 16384
    override = await local_profile(selected.model_copy(update={"context_window_tokens": 32000}))
    assert override.context_source == "configured"
    assert override.context_window_tokens == 32000
    with pytest.raises(ValueError, match="Context budget"):
        await local_profile(selected.model_copy(update={"context_window_tokens": 1024}))


async def test_missing_discovery_needs_model_and_preserves_an_explicit_model(tmp_path, monkeypatch):
    def fail(*_):
        raise OSError("fabricated outage")

    monkeypatch.setattr(local, "model_metadata", fail)
    selected = LocalModelOptions(base_url="http://localhost:1/v1", workspace=tmp_path)
    with pytest.raises(ValueError, match="Cannot discover"):
        await local_profile(selected)
    profile = await local_profile(selected.model_copy(update={"model_name": "explicit"}))
    assert profile.model_name == "explicit"
    assert profile.context_source == "starter"


class LocalPeer:
    def __init__(self):
        self.seen = []

    async def handle(self, reader, writer):
        try:
            lines = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
            headers = dict(line.lower().split(": ", 1) for line in lines[1:] if line)
            data = await reader.readexactly(int(headers.get("content-length", "0")))
            request = (lines[0], headers, json.loads(data) if data else {})
            self.seen.append(request)
            body = (
                json.dumps({"data": [{"id": "fabricated-chat", "context_length": 64000}]}).encode()
                if request[0].startswith("GET ")
                else wire_response()
            )
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\nConnection: close\r\n\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


async def test_url_only_tui_discovers_and_answers_without_credentials(tmp_path):
    peer = LocalPeer()
    server = await asyncio.start_server(peer.handle, "127.0.0.1", 0)
    try:
        chosen = LocalModelOptions(
            base_url=f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1", workspace=tmp_path
        )
        app = DemoApp(tmp_path / "journal", local_options=chosen)
        shown = observe_session_shows(app)
        async with app.run_test() as pilot:
            assert app.client is not None
            assert app.session_id is not None
            assert app.sub_title == "fabricated-chat"
            client = app.client
            session_id = app.session_id
            follower = app._follower
            assert follower is not None
            app.query_one("#message", Input).value = "Fabricated local request"
            await pilot.click("#send")

            async def response_visible():
                view = await client.get(session_id)
                history = await client.history(session_id)
                return view.summary.status == "idle" and any(
                    slot.value.record
                    and slot.value.record.message
                    and slot.value.record.message.content == "Fabricated answer."
                    for slot in history.items
                )

            await wait_for_state_or_operation(shown, response_visible, follower)
            await pilot._wait_for_screen()
            assert (await app.client.get(app.session_id)).summary.status == "idle"
            history = await app.client.history(app.session_id)
            assert any(
                slot.value.record
                and slot.value.record.message
                and slot.value.record.message.content == "Fabricated answer."
                for slot in history.items
            )
        assert len(peer.seen) == 2
        _, headers, body = peer.seen[1]
        assert "authorization" not in headers
        assert body["model"] == "fabricated-chat"
        assert body["max_tokens"] == 1024
        assert {tool["function"]["name"] for tool in body["tools"]} == {
            "record_demo",
            "bash",
            "read_file",
            "write_file",
            "web_search",
            "web_page_load",
        }
    finally:
        server.close()
        await server.wait_closed()
