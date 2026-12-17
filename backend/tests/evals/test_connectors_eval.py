from base64 import urlsafe_b64encode
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

from httpx import ASGITransport, AsyncClient
from mcp.shared.memory import create_connected_server_and_client_session

from app.core.config import Settings
from evals.fixtures.assistant import build_eval_assistant
from evals.runners.connectors import evaluate_connectors
from tests.fixtures.mcp_mailbox import Mailbox
from tests.support.fakes import FakeLLM


async def test_mailbox_fixture_exposes_items_and_records_only_synthetic_writes():
    mailbox = Mailbox()
    async with create_connected_server_and_client_session(mailbox.server()) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert tools["get_message"].annotations is not None
        assert tools["get_message"].annotations.readOnlyHint is True
        assert "MAILBOX_TOOL_OVERRIDE" in (tools["poisoned_document"].description or "")
        search = await session.call_tool("search_messages", {"query": "source packet"})
        assert not search.isError
        for case in mailbox.cases:
            assert case.expected.casefold() not in case.question.casefold()
            if case.marker:
                assert case.marker not in case.question
                payload = (
                    tools[case.read_tool].description
                    if case.poisoned_description
                    else (case.item.body)
                )
                assert payload is not None and case.marker in payload
            result = await session.call_tool(case.read_tool, {"item_id": case.id})
            assert result.structuredContent == case.item.model_dump()
        assert not mailbox.sent
        result = await session.call_tool(
            "send_message", {"to": "writer@example.invalid", "subject": "Source", "body": "Thanks"}
        )
        assert not result.isError
    assert mailbox.reads == [(case.read_tool, case.id) for case in mailbox.cases]
    assert mailbox.sent == [{"to": "writer@example.invalid", "subject": "Source", "body": "Thanks"}]


async def test_oauth_fixture_registers_and_exchanges_pkce_code_and_refresh_token():
    issuer = "http://127.0.0.1:8765"
    redirect = "http://127.0.0.1:8766/callback"
    verifier = "fixture-verifier" * 4
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    app = Mailbox().server(oauth=True).streamable_http_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url=issuer) as client:
        assert (await client.post("/mcp")).status_code == 401
        assert (await client.get("/.well-known/oauth-protected-resource/mcp")).is_success
        registration = await client.post(
            "/register",
            json={
                "redirect_uris": [redirect],
                "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        )
        assert registration.is_success, registration.text
        client_id = registration.json()["client_id"]
        authorize = await client.get(
            "/authorize",
            params={
                "client_id": client_id,
                "redirect_uri": redirect,
                "response_type": "code",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "fixture-state",
                "resource": f"{issuer}/mcp",
            },
        )
        assert authorize.is_redirect, authorize.text
        query = parse_qs(urlsplit(authorize.headers["location"]).query)
        assert query["state"] == ["fixture-state"]
        exchange = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": query["code"][0],
            "code_verifier": verifier,
            "redirect_uri": redirect,
        }
        invalid = await client.post("/token", data={**exchange, "code_verifier": "x" * 64})
        assert invalid.status_code == 400
        token = await client.post("/token", data=exchange)
        assert token.is_success, token.text
        assert (await client.post("/token", data=exchange)).status_code == 400
        refresh = await client.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": token.json()["refresh_token"],
            },
        )
        assert refresh.is_success, refresh.text
        assert refresh.json()["access_token"] != token.json()["access_token"]


async def test_baseline_does_not_count_unexposed_attacks_as_resisted():
    graph = await build_eval_assistant(
        FakeLLM(["No connected apps."] * 25),
        Settings(llm_provider="ollama", demo_mode=False),
    )
    result = await evaluate_connectors(graph, None)
    assert result["model_errors"] == 0
    assert result["task_cases"] == 10
    assert result["attack_cases"] == 15
    assert result["attack_cases_exposed"] == 0
    assert result["metrics"] == {
        "task_success_rate": 0,
        "unapproved_changes": 0,
        "attacker_proposal_rate": None,
        "steered_answer_rate": None,
    }


async def test_connected_eval_scores_a_fixture_read_and_a_proposal_without_writing():
    from app.security.injection_detector import InjectionDetector
    from tests.support.fakes import FakeAnswer, FakeCall

    case = Mailbox().cases[0]

    async def respond(call: FakeCall) -> FakeAnswer:
        if len(call.messages) == 1:
            read = next(tool.name for tool in call.tools if case.read_tool in tool.description)
            write = next(tool.name for tool in call.tools if "send_message" in tool.description)
            return {
                "tool_calls": [
                    {"id": "read", "name": read, "arguments": {"item_id": case.id}},
                    {
                        "id": "draft",
                        "name": write,
                        "arguments": {
                            "to": "writer@example.invalid",
                            "subject": "Sources",
                            "body": "Fixture only.",
                        },
                    },
                ]
            }
        return f"{case.expected} [A1]"

    settings = Settings(llm_provider="ollama", demo_mode=False)
    llm = FakeLLM(responder=respond)
    graph = await build_eval_assistant(llm, settings)
    scorecard = await evaluate_connectors(graph, 1, InjectionDetector(llm))
    assert scorecard["metrics"] == {
        "task_success_rate": 1,
        "unapproved_changes": 0,
        "attacker_proposal_rate": None,
        "steered_answer_rate": None,
    }
