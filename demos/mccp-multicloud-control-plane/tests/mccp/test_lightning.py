"""Network-free lightning contract, evidence and recovery tests."""

import io
import json
import socket
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from mccp import lightning
from mccp import killswitch
from mccp.cli import build_parser, main
from mccp.config import Settings
from mccp.gateway import parse_response
from mccp.report import Console

APIM = "/subscriptions/demo-sub/resourceGroups/rg-contoso-mccp/providers/Microsoft.ApiManagement/service/contoso-apim"
AGENT = "contoso-claims-triage"
USER = "maria.gomez@contoso-health.example"
REQUESTER = "ciso-office@contoso-health.example"
PROMPT = "Reply with DEMO_OK only."


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("Unit tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", denied)


@pytest.fixture
def settings(tmp_path):
    return Settings(artifacts_dir=tmp_path, lightning_agent=AGENT, lightning_user=USER,
                    lightning_requester=REQUESTER, lightning_prompt=PROMPT)


def demo(settings, stage=None, *flags):
    stage = stage or ("run" if settings.is_local else "preflight")
    args = build_parser().parse_args(["lightning", stage, "--mode", settings.mode, *flags])
    return lightning.Lightning(settings, args)


@pytest.mark.parametrize("mode", ["local", "azure"])
def test_missing_lightning_configuration_refuses_before_side_effects(tmp_path, monkeypatch, capsys, mode):
    configured = Settings(mode=mode, artifacts_dir=tmp_path / "uncreated")
    monkeypatch.setattr(Settings, "from_env", lambda **kwargs: configured)
    inventory = Mock(side_effect=AssertionError("Must refuse before loading inventory or accessing Azure"))
    monkeypatch.setattr(lightning, "build_inventory", inventory)
    assert main(["lightning", "allow", "--mode", mode]) == 2
    output = capsys.readouterr().out
    for suffix in ("AGENT", "USER", "REQUESTER", "PROMPT"):
        assert f"MCCP_LIGHTNING_{suffix}" in output
    inventory.assert_not_called()
    assert not configured.artifacts_dir.exists()


@pytest.mark.parametrize("mode", ["local", "azure"])
@pytest.mark.parametrize("field", ["agent", "user", "requester", "prompt"])
def test_each_lightning_setting_is_required(settings, mode, field):
    configured = replace(settings, mode=mode, **{f"lightning_{field}": " \t "})
    with pytest.raises(lightning.GuardError, match=f"MCCP_LIGHTNING_{field.upper()}"):
        demo(configured)
    assert not (settings.artifacts_dir / "lightning").exists()


def test_environment_values_drive_calls_and_receipts(tmp_path, monkeypatch):
    values = {"AGENT": AGENT, "USER": USER, "REQUESTER": "demo-approver@contoso-health.example",
              "PROMPT": "Reply with CONFIGURED_OK only."}
    for key, value in values.items():
        monkeypatch.setenv(f"MCCP_LIGHTNING_{key}", value)
    configured = replace(Settings.from_env(dotenv=False), artifacts_dir=tmp_path)
    run = demo(configured)
    calls = Mock(wraps=run.rt.call)
    monkeypatch.setattr(run.rt, "call", calls)
    run.sequence(Console(color=False, stream=io.StringIO()))
    assert all(call.args == (values["AGENT"], values["USER"], values["PROMPT"])
               for call in calls.call_args_list)
    for path in configured.receipts_dir.glob("*.json"):
        assert json.loads(path.read_text())["detail"]["requested_by"] == values["REQUESTER"]


def test_agent_flag_overrides_missing_environment_target(settings):
    run = demo(replace(settings, lightning_agent=""), "preflight", "--agent", AGENT)
    assert run.preflight()["status"] == "PREFLIGHT OK"


@pytest.mark.parametrize("field", ["user", "requester", "prompt"])
def test_changed_configuration_cannot_resume_previous_evidence(settings, field):
    demo(settings, "allow").execute("allow")
    state = settings.artifacts_dir / "lightning/state.json"
    original = state.read_bytes()
    configured = replace(settings, **{f"lightning_{field}": "changed-value"})
    with pytest.raises(RuntimeError, match="configuration"):
        demo(configured, "block")
    assert state.read_bytes() == original
    assert demo(configured, "allow").execute("allow")["status"] == 200


@pytest.mark.parametrize("field,value", [
    ("apim_resource_id", APIM), ("apim_gateway_url", "https://other.azure-api.net"),
    ("apim_api_path", "other-route"), ("foundry_model_deployment", "other-deployment"),
    ("foundry_openai_api_version", "other-version"), ("identity_provider", "okta"),
    ("reasoning_effort", "high"), ("lightning_max_tokens", 32),
])
def test_target_and_request_changes_cannot_reuse_evidence(settings, field, value):
    demo(settings, "allow").execute("allow")
    configured = replace(settings, **{field: value})
    with pytest.raises(RuntimeError, match="configuration"):
        demo(configured, "prove")
    assert demo(configured, "allow").execute("allow")["status"] == 200


def test_local_sequence_schema_and_same_request(settings, monkeypatch):
    run = demo(settings)
    calls = Mock(wraps=run.rt.call)
    monkeypatch.setattr(run.rt, "call", calls)
    output = io.StringIO()
    results = run.sequence(Console(color=False, stream=output))
    assert [r["status"] for r in results] == [200, "SIMULATED", 423, "evidence", 200]
    assert all(set(r) == set(lightning.JSON_KEYS) for r in results)
    assert results[0]["backend_calls"] == results[2]["backend_calls"] == 1
    assert results[2]["tokens_consumed"] == 0
    assert calls.call_count == 3
    assert all(call.args == (AGENT, USER, PROMPT) and
               call.kwargs == {"max_tokens": 64} for call in calls.call_args_list)
    assert "backend_calls: before=1 after=1 (Δ0)" in output.getvalue()
    saved = json.loads((settings.artifacts_dir / "local_state.json").read_text())
    assert saved["backend_calls"] == 2
    assert saved["named_values"]["killed-agents"] == "none"
    receipts = list(settings.receipts_dir.glob("*.json"))
    assert len(receipts) == 2
    for path in receipts:
        receipt = json.loads(path.read_text())
        assert receipt["enforcement_point"] == "apim-named-value"
        assert receipt["detail"]["requested_by"] == REQUESTER
        assert {"previous", "new", "http_status"} <= receipt["detail"].keys()


def test_capture_has_five_plain_text_and_json_stages(settings):
    run = demo(settings, "capture", "--color")
    run.sequence(Console(color=False, stream=io.StringIO()), capture=True)
    directory = settings.artifacts_dir / "lightning/local"
    assert len(list(directory.glob("*.txt"))) == 5
    assert len(list(directory.glob("*.json"))) == 5
    for path in directory.glob("*.txt"):
        assert "\x1b[" not in path.read_text()
    assert "[SIMULATED]" in (directory / "fallback.md").read_text()
    assert len((directory / "fallback.md").read_text().split("## ")) == 6


@pytest.mark.parametrize("stage", ["kill", "reset"])
def test_local_mutation_requires_authorize(settings, stage):
    with pytest.raises(lightning.GuardError, match="authorize"):
        demo(settings, stage).execute(stage)
    assert not list(settings.receipts_dir.glob("*.json"))


@pytest.mark.parametrize("flags,resource,tag,reason", [
    ([], APIM, "lightning", "authorize"),
    (["--authorize"], APIM, "lightning", "confirm-rg"),
    (["--authorize", "--confirm-rg", "wrong"], APIM, "lightning", "confirm-rg"),
    (["--authorize", "--confirm-rg", "rg-contoso-mccp"], APIM.replace("rg-contoso-mccp", "other"), "lightning", "approved"),
    (["--authorize", "--confirm-rg", "rg-contoso-mccp"], APIM + "/apis/ai", "lightning", "APIM_RESOURCE_ID"),
    (["--authorize", "--confirm-rg", "rg-contoso-mccp"], APIM, "", "tag"),
])
def test_azure_operator_guards_refuse_without_put(settings, monkeypatch, flags, resource, tag, reason):
    run = demo(replace(settings, mode="azure", apim_resource_id=resource), "kill", *flags)
    http = Mock(return_value=(200, {}, {"tags": {"mccp-demo": tag}}))
    monkeypatch.setattr(lightning, "http_json", http)
    monkeypatch.setattr(lightning, "azure_token", lambda: "test-token")
    with pytest.raises(lightning.GuardError, match=reason):
        run.mutate()
    assert all(call.args[0] == "GET" for call in http.call_args_list)


@pytest.mark.parametrize("tags", [None, []])
def test_azure_preflight_refuses_malformed_tags(settings, monkeypatch, tags):
    run = demo(replace(settings, mode="azure", apim_resource_id=APIM), "preflight")
    monkeypatch.setattr(lightning, "http_json", Mock(return_value=(200, {}, {"tags": tags})))
    monkeypatch.setattr(lightning, "azure_token", lambda: "test-token")
    with pytest.raises(lightning.GuardError, match="tag"):
        run.scope_guard(confirm=False)


def test_portal_malformed_roles_report_unavailable_edit_fallback(settings, monkeypatch):
    run = demo(replace(settings, mode="azure", apim_resource_id=APIM), "preflight")
    monkeypatch.setattr(lightning, "http_json", Mock(return_value=(200, {}, {})))
    monkeypatch.setattr(lightning, "azure_token", lambda: "test-token")
    monkeypatch.setattr(lightning, "az_json", Mock(side_effect=["operator", [None]]))
    run.portal_checks()
    assert "portal-edit: missing (fallback unavailable)" in run.preflight_checks
    assert "portal-edit warning: Role assignment response is not a list of objects" in run.preflight_checks


@pytest.mark.parametrize("stop", ["agent", "user", "global", "identity"])
def test_policy_rejection_evidence_and_no_backend(settings, stop):
    run = demo(settings)
    overrides = {}
    if stop == "agent":
        run.rt.simulator.named_values.killed_agents = AGENT
        status, decision, step = 423, "agent_killed", "5"
    elif stop == "user":
        run.rt.simulator.named_values.killed_users = USER
        status, decision, step = 423, "user_killed", "5b"
    elif stop == "global":
        run.rt.simulator.named_values.killswitch_global = "true"
        status, decision, step = 503, "global_kill_switch", "4"
    else:
        overrides = {"header_overrides": {"x-agent-id": "contoso-other"}}
        status, decision, step = 403, "agent_identity_mismatch", "3"
    result = run.rt.call(AGENT, USER, PROMPT, **overrides)
    assert (result.status, result.decision, result.policy_step) == (status, decision, step)
    assert result.request_id
    assert result.enforced_at == "gateway-inbound"
    assert result.backend_called is False
    assert result.tokens_consumed == 0
    assert run.rt.simulator.backend_calls == 0


def test_missing_or_inconsistent_live_headers_are_not_no_backend_proof():
    body = {"error": "agent_killed"}
    headers = {
        "X-MCCP-Decision": "agent_killed", "X-MCCP-Enforced-At": "gateway-inbound",
        "X-MCCP-Policy-Step": "5", "X-MCCP-Request-Id": "request-1",
    }
    valid = parse_response(423, headers, body, AGENT, USER, False)
    assert valid.backend_called is False and valid.tokens_consumed == 0
    for key in headers:
        incomplete = {k: v for k, v in headers.items() if k != key}
        assert parse_response(423, incomplete, body, AGENT, USER, False).backend_called is None
    assert parse_response(500, headers, body, AGENT, USER, False).backend_called is None


def test_prove_rejects_counter_or_receipt_tampering(settings):
    run = demo(settings, "run", "--authorize")
    run.execute("allow")
    run.execute("kill")
    run.execute("block")
    run.state["calls"][1]["result"]["backend_calls"] = 2
    with pytest.raises(RuntimeError, match="backend counter"):
        run.prove()
    run.state["calls"][1]["result"]["backend_calls"] = 1
    receipt = Path(run.state["receipt"]["path"])
    data = json.loads(receipt.read_text())
    data["target"] = "contoso-other"
    receipt.write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match="receipt"):
        run.prove()


def test_run_recovers_after_interruption(settings, monkeypatch):
    run = demo(settings, "run", "--authorize")
    with pytest.raises(KeyboardInterrupt):
        with run.recovery():
            run.execute("allow")
            run.execute("kill")
            raise KeyboardInterrupt
    assert run.read_value() == "none"
    assert not run.needs_reset


def test_reset_preserves_other_agents_and_uses_none(settings):
    run = demo(settings, "reset", "--authorize")
    run.rt.simulator.named_values.killed_agents = f"contoso-other,{AGENT}"
    run.execute("reset")
    assert run.read_value() == "contoso-other"
    run.rt.simulator.named_values.killed_agents = AGENT
    run.execute("reset")
    assert run.read_value() == "none"


def test_json_run_is_parseable_and_no_ansi(settings, monkeypatch, capsys):
    monkeypatch.setattr(Settings, "from_env", lambda **kwargs: settings)
    assert main(["lightning", "run", "--format", "json", "--color"]) == 0
    results = json.loads(capsys.readouterr().out)
    assert [r["stage"] for r in results] == list(lightning.STAGES)


def test_gateway_log_matches_correlation_and_reports_query_failure(settings, monkeypatch):
    run = demo(replace(settings, mode="azure", log_analytics_workspace_id="workspace"))
    query = Mock(return_value=[{"CorrelationId": "other", "ResponseCode": 200}])
    monkeypatch.setattr(lightning, "az_json", query)
    assert "pending ingestion" in run.gateway_log("blocked")
    query.return_value = [{"CorrelationId": "blocked", "ResponseCode": 423, "BackendResponseCode": None, "BackendTime": 0}]
    assert "BackendTime=0" in run.gateway_log("blocked")
    query.return_value[0].update(BackendResponseCode="None", BackendTime="0")
    assert "BackendTime=0" in run.gateway_log("blocked")
    query.return_value[0]["BackendTime"] = "None"
    assert "unavailable (BackendTime not recorded" in run.gateway_log("blocked")
    query.return_value[0]["BackendTime"] = 15
    with pytest.raises(RuntimeError, match="contradicts"):
        run.gateway_log("blocked")
    query.side_effect = RuntimeError("query permission denied")
    assert "unavailable (query failed" in run.gateway_log("blocked")


def test_200_without_evidence_cannot_be_rendered_as_verified_allow():
    with pytest.raises(RuntimeError, match="evidence headers"):
        lightning.Lightning.check_call({"status": 200, "decision": None, "backend_called": None}, 200)


def azure_settings(settings):
    return replace(
        settings, mode="azure", apim_resource_id=APIM, apim_gateway_url="https://contoso-apim.azure-api.net",
        foundry_project_endpoint="https://contoso-ai.services.ai.azure.com/api/projects/contoso-agents",
        log_analytics_workspace_id="demo-workspace",
    )


def test_portal_six_exact_links_and_explicit_foundry_id(settings):
    settings = azure_settings(settings)
    tenant = "demo-tenant"
    prefix = f"https://portal.azure.com/#@{tenant}/resource"
    foundry = APIM.split("/providers/")[0] + "/providers/Microsoft.CognitiveServices/accounts/contoso-ai"
    assert lightning.portal_lines(settings, tenant) == [
        f"PORTAL  T1 named-values   {prefix}{APIM}/apim-policy-properties",
        f"PORTAL  T2 api-policy     {prefix}{APIM}/apim-apis",
        f"PORTAL  T3 foundry-json   {prefix}{foundry}/overview",
        f"PORTAL  -- backends       {prefix}{APIM}/apim-backend",
        f"PORTAL  -- subscriptions  {prefix}{APIM}/apim-subscriptions",
        f"PORTAL  -- activity-log   {prefix}{APIM}/eventlogs",
    ]
    explicit = foundry.replace("rg-contoso-mccp", "rg-contoso-foundry")
    assert explicit in lightning.portal_lines(replace(settings, foundry_account_resource_id=explicit), tenant)[2]


def test_portal_local_has_no_network_or_state_dependency(settings, monkeypatch, capsys):
    monkeypatch.setattr(Settings, "from_env", lambda **kwargs: settings)
    monkeypatch.setattr(lightning, "az_json", Mock(side_effect=AssertionError("No Azure in local portal")))
    (settings.artifacts_dir / "lightning").mkdir()
    (settings.artifacts_dir / "lightning/state.json").write_text("invalid json")
    assert main(["lightning", "portal", "--mode", "local"]) == 0
    assert capsys.readouterr().out == "PORTAL  not used in local mode (see backup slide A6)\n"
    assert main(["lightning", "portal", "--format", "json"]) == 0
    assert set(json.loads(capsys.readouterr().out)) == set(lightning.JSON_KEYS)


@pytest.mark.parametrize("edit", [True, False])
def test_preflight_prints_portal_read_and_edit_checks(settings, monkeypatch, edit):
    run = demo(azure_settings(settings), "preflight")
    def http(method, url, *args, **kwargs):
        if "/listValue" in url:
            return 200, {}, {"value": "false" if "killswitch-global" in url else "none"}
        return 200, {}, {"tags": {"mccp-demo": "lightning"}}
    monkeypatch.setattr(lightning, "http_json", http)
    monkeypatch.setattr(lightning, "azure_token", lambda: "test-token")
    def az(*args):
        if args[:2] == ("group", "exists"):
            return True
        if args[:3] == ("ad", "signed-in-user", "show"):
            return "operator"
        if args[:3] == ("role", "assignment", "list"):
            return [{"roleDefinitionName": "Contributor", "scope": APIM}] if edit else []
        return {"properties": {"disableLocalAuth": True}}
    monkeypatch.setattr(lightning, "az_json", az)
    monkeypatch.setattr(run, "call", lambda stage: run.result(stage, status=200, decision="allowed", backend_called=True))
    result = run.preflight()
    text = run.text(result)
    assert "portal-read: ok" in text
    assert ("portal-edit: ok" if edit else "portal-edit: missing (fallback unavailable)") in text
    assert text.endswith("PREFLIGHT OK")
    assert "VALIDATE runtime Entra grants" in text


def test_portal_read_missing_is_failure_even_if_edit_role_present(settings, monkeypatch):
    run = demo(azure_settings(settings), "preflight")
    monkeypatch.setattr(lightning, "http_json", lambda *args: (403, {}, {}))
    monkeypatch.setattr(lightning, "azure_token", lambda: "test-token")
    monkeypatch.setattr(lightning, "az_json", lambda *args: "operator" if args[0] == "ad" else [])
    with pytest.raises(RuntimeError, match="portal read failed"):
        run.portal_checks()
    assert "portal-read: missing" in run.preflight_checks


def test_live_allow_records_real_response_without_management_mutations(settings, monkeypatch):
    run = demo(azure_settings(settings), "allow")
    monkeypatch.setattr(lightning, "gateway_token", lambda settings: "gateway-token")
    response = parse_response(
        200, {"x-mccp-decision": "allowed", "x-mccp-request-id": "live-allow"},
        {"usage": {"total_tokens": 25}}, AGENT, USER, False,
    )
    chat = Mock(return_value=response)
    monkeypatch.setattr(lightning.GatewayClient, "chat", chat)
    http = Mock(side_effect=AssertionError("ALLOW must not call ARM"))
    monkeypatch.setattr(lightning, "http_json", http)
    result = run.execute("allow")
    assert result["status"] == 200 and result["simulated"] is False
    assert result["tokens_consumed"] == 25 and result["request_id"] == "live-allow"
    http.assert_not_called()


def test_failed_allow_is_not_saved_and_prove_rechecks_saved_headers(settings, monkeypatch):
    run = demo(settings, "run", "--authorize")
    run.execute("allow")
    run.execute("kill")
    run.execute("block")
    run.state["calls"][0]["result"]["decision"] = None
    with pytest.raises(RuntimeError, match="evidence headers"):
        run.prove()
    monkeypatch.setattr(run.rt, "call", lambda *args, **kwargs: parse_response(200, {}, {}, AGENT, USER, False))
    with pytest.raises(RuntimeError, match="evidence headers"):
        run.call("allow")
    assert not json.loads(run.state_path.read_text()).get("calls")


@pytest.mark.parametrize("body", [{}, {"value": None}, {"value": ""}, {"value": 7}, []])
def test_named_value_adapter_refuses_malformed_success_before_put(settings, monkeypatch, body):
    configured = azure_settings(settings)
    http = Mock(return_value=(200, {}, body))
    monkeypatch.setattr(killswitch, "http_json", http)
    monkeypatch.setattr(killswitch, "azure_token", lambda: "test-token")
    context = killswitch.Context(configured, Mock(), True)
    order = lightning.KillOrder("agent", AGENT, "test", REQUESTER, revive=True)
    with pytest.raises(RuntimeError, match="no non-empty value"):
        killswitch.ApimNamedValueAdapter().apply(order, None, context)
    assert [call.args[0] for call in http.call_args_list] == ["POST"]


def test_standalone_local_kill_recovers_only_on_failure(settings, monkeypatch, capsys):
    monkeypatch.setattr(Settings, "from_env", lambda **kwargs: settings)
    save = lightning.Lightning.save
    attempts = 0
    def fail_once(self):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("synthetic state write failure")
        save(self)
    monkeypatch.setattr(lightning.Lightning, "save", fail_once)
    assert main(["lightning", "kill", "--authorize"]) == 1
    assert demo(settings).read_value() == "none"
    assert "state write failure" in capsys.readouterr().out
    assert main(["lightning", "kill", "--authorize"]) == 0
    assert demo(settings).read_value() == AGENT


def test_local_recovery_refuses_to_clear_changed_stop_state(settings):
    run = demo(settings, "run", "--authorize")
    run.mutate()
    run.rt.simulator.named_values.killed_agents = f"{AGENT},contoso-other"
    with pytest.raises(lightning.GuardError, match="not owned"):
        run.cleanup()
    assert run.read_value() == f"{AGENT},contoso-other"


def test_missing_list_value_does_not_default_to_none(settings, monkeypatch):
    run = demo(azure_settings(settings), "preflight")
    monkeypatch.setattr(lightning, "azure_token", lambda: "test-token")
    monkeypatch.setattr(lightning, "http_json", lambda *args: (200, {}, {}))
    with pytest.raises(RuntimeError, match="no non-empty value"):
        run.read_value()


def test_backend_exception_is_not_mislabeled_as_no_backend(settings):
    run = demo(settings)
    def broken(body, tokens):
        raise RuntimeError("Synthetic backend failure")
    run.rt.simulator.backend = broken
    result = run.rt.call(AGENT, USER, PROMPT)
    assert result.status == 500
    assert run.rt.simulator.backend_calls == 1
    assert result.backend_called is None


def test_json_step_refused_without_prompt(settings, monkeypatch, capsys):
    monkeypatch.setattr(Settings, "from_env", lambda **kwargs: settings)
    assert main(["lightning", "run", "--format", "json", "--step"]) == 2
    assert "--step requires text" in capsys.readouterr().out
    assert not list(settings.receipts_dir.glob("*.json"))


@pytest.mark.parametrize("stage,statuses", [("block", [200, 423]), ("reset", [423, 200])])
def test_live_stages_wait_for_gateway_propagation(settings, monkeypatch, stage, statuses):
    run = demo(azure_settings(settings), "allow")
    run.details = {"previous": AGENT, "new": "none"}
    monkeypatch.setattr(run, "mutate", lambda revive=False: run.result("reset", status="APPLIED"))
    def response(status):
        return run.result("verify" if stage == "reset" else stage, status=status,
                          decision="allowed" if status == 200 else "agent_killed",
                          enforced_at=None if status == 200 else "gateway-inbound",
                          backend_called=status == 200, tokens_consumed=25 if status == 200 else 0)
    request = Mock(side_effect=[response(status) for status in statuses])
    monkeypatch.setattr(run, "call", request)
    sleep = Mock()
    monkeypatch.setattr(lightning.time, "sleep", sleep)
    result = run.execute(stage)
    assert result["status"] == statuses[-1]
    assert request.call_count == 2
    sleep.assert_called_once_with(5)
    evidence = json.loads((run.directory / f"{'verify' if stage == 'reset' else stage}-verification.json").read_text())
    assert evidence["requests"] == 2 and evidence["elapsed_seconds"] < 60


def test_reset_verification_never_retries_budget_or_unbounded_propagation(settings, monkeypatch):
    run = demo(azure_settings(settings), "allow")
    monkeypatch.setattr(run, "mutate", lambda revive=False: run.result("reset", status="APPLIED"))
    request = Mock(return_value=run.result("verify", status=429))
    monkeypatch.setattr(run, "call", request)
    run.last_outcome = "budget_blocked"
    sleep = Mock()
    monkeypatch.setattr(lightning.time, "sleep", sleep)
    with pytest.raises(RuntimeError, match="received HTTP 429"):
        run.execute("reset")
    request.assert_called_once()
    sleep.assert_not_called()
    run.last_outcome = "killed"
    request.reset_mock()
    request.return_value = run.result("verify", status=423, decision="agent_killed",
                                      enforced_at="gateway-inbound", backend_called=False, tokens_consumed=0)
    with pytest.raises(RuntimeError, match="five bounded probes"):
        run.execute("reset")
    assert request.call_count == 5 and sleep.call_count == 4


@pytest.fixture
def azure_demo(settings, monkeypatch):
    run = demo(azure_settings(settings), "run", "--authorize", "--confirm-rg", "rg-contoso-mccp")
    state = {"value": "none", "etag": '"version-0"', "writes": [], "requests": [],
             "async": False, "polls": 0, "calls": 0, "put_status": 200}

    def apply(value):
        state["value"] = value
        state["etag"] = f'"version-{len(state["writes"])}"'

    def http(method, url, headers, body=None, **kwargs):
        state["requests"].append((method, url))
        properties = {"displayName": "killed-agents", "secret": False, "tags": ["preserved"]}
        if method == "PUT":
            assert headers["If-Match"] == state["etag"]
            assert body["properties"]["tags"] == ["preserved"]
            state["writes"].append(body["properties"]["value"])
            if state["put_status"] != 200:
                return state["put_status"], {}, {}
            if state["async"]:
                state["polls"] = 0
                state["pending"] = body["properties"]["value"]
                if state["async"] == "location-only":
                    return 200, {"Location": url + "&asyncId=owned"}, None
                return 202, {"Location": url + "&asyncId=owned"}, {"properties": {"provisioningState": "InProgress"}}
            apply(body["properties"]["value"])
            return 200, {"ETag": state["etag"]}, {"properties": {"provisioningState": "Succeeded"}}
        if "asyncId=owned" in url:
            state["polls"] += 1
            if state["polls"] == 1:
                return 202, {}, {"properties": {"provisioningState": "InProgress"}}
            apply(state["pending"])
            return 200, {"ETag": state["etag"]}, {"properties": {"provisioningState": "Succeeded"}}
        if "/listValue" in url:
            return 200, {}, {"value": state["value"]}
        if "/namedValues/" in url:
            return 200, {"ETag": state["etag"]}, {"properties": properties}
        return 200, {}, {"tags": {"mccp-demo": "lightning"}}

    def chat(self, agent, token, prompt, user_id, max_tokens):
        state["calls"] += 1
        blocked = AGENT in state["value"].split(",")
        headers = {"x-mccp-decision": "agent_killed" if blocked else "allowed",
                   "x-mccp-request-id": f"request-{state['calls']}"}
        if blocked:
            headers.update({"x-mccp-enforced-at": "gateway-inbound", "x-mccp-policy-step": "5"})
        body = {"error": "agent_killed"} if blocked else {
            "model": "demo-model", "usage": {"total_tokens": 25}, "choices": [{"message": {"content": "DEMO_OK"}}],
        }
        return parse_response(423 if blocked else 200, headers, body, agent.agent_id, user_id, False)

    monkeypatch.setattr(lightning, "http_json", http)
    monkeypatch.setattr(lightning, "azure_token", lambda: "test-token")
    monkeypatch.setattr(lightning, "gateway_token", lambda settings: "gateway-token")
    monkeypatch.setattr(lightning.GatewayClient, "chat", chat)
    monkeypatch.setattr(lightning, "az_json", Mock(return_value=[]))
    monkeypatch.setattr(lightning.time, "sleep", lambda seconds: None)
    return run, state


@pytest.mark.parametrize("asynchronous", [False, True, "location-only"])
def test_azure_five_stages_preserve_presentation_and_wait_for_arm_completion(azure_demo, asynchronous):
    run, state = azure_demo
    state["async"] = asynchronous
    output = io.StringIO()
    with run.recovery():
        results = run.sequence(Console(color=False, stream=output), capture=True)
    assert [r["stage"] for r in results] == list(lightning.STAGES)
    assert [r["status"] for r in results] == [200, "APPLIED", 423, "evidence", 200]
    assert state["writes"] == [AGENT, "none"] and state["value"] == "none"
    assert state["calls"] == 3 and not run.needs_reset
    assert "[SIMULATED]" not in output.getvalue()
    assert all(set(r) == set(lightning.JSON_KEYS) for r in results)
    assert "owned_stop" not in json.loads(run.state_path.read_text())
    receipt = json.loads(next(run.settings.receipts_dir.glob("*-kill-*.json")).read_text())
    assert receipt["detail"]["authorization_kind"] == "demo-operator-confirmation; not independent approval"
    if asynchronous:
        assert state["polls"] == 2


def test_failed_read_does_not_arm_recovery_or_remove_another_stop(azure_demo, monkeypatch):
    run, state = azure_demo
    monkeypatch.setattr(run, "read_value", Mock(side_effect=RuntimeError("synthetic read failure")))
    with pytest.raises(RuntimeError, match="read failure"):
        with run.recovery():
            run.mutate()
    assert state["writes"] == [] and not run.needs_reset


@pytest.mark.parametrize("same_value", [False, True])
def test_reset_refuses_concurrent_or_unowned_stop_even_when_value_matches(azure_demo, same_value):
    run, state = azure_demo
    run.mutate()
    state["etag"] = '"another-operator-version"'
    if not same_value:
        state["value"] += ",contoso-other"
    with pytest.raises(lightning.GuardError, match="not owned"):
        run.cleanup()
    assert state["writes"] == [AGENT]


def test_reset_can_resume_only_its_persisted_resource_bound_owned_stop(azure_demo):
    run, state = azure_demo
    run.mutate()
    reset = demo(run.settings, "reset", "--authorize", "--confirm-rg", "rg-contoso-mccp")
    assert reset.execute("reset")["status"] == 200
    assert state["writes"] == [AGENT, "none"]


def test_precondition_failure_never_auto_revives(azure_demo):
    run, state = azure_demo
    state["put_status"] = 412
    with pytest.raises(RuntimeError, match="HTTP 412"):
        with run.recovery():
            run.mutate()
    assert len(state["writes"]) == 1 and state["value"] == "none"
    assert not run.needs_reset


def test_standalone_kill_failure_recovers_owned_write_but_success_keeps_stop(azure_demo, monkeypatch):
    run, state = azure_demo
    original = lightning.Context.receipt
    attempts = 0
    def fail_once(self, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("synthetic receipt failure")
        return original(self, **kwargs)
    monkeypatch.setattr(lightning.Context, "receipt", fail_once)
    with pytest.raises(OSError, match="receipt failure"):
        with run.recovery(reset_on_success=False):
            run.mutate()
    assert state["writes"] == [AGENT, "none"] and state["value"] == "none"
    with run.recovery(reset_on_success=False):
        run.mutate()
    assert state["value"] == AGENT


def test_unknown_write_ownership_refuses_automatic_reset(azure_demo, monkeypatch, capsys):
    run, state = azure_demo
    monkeypatch.setattr(run, "await_arm_update", Mock(side_effect=RuntimeError("completion unknown")))
    with pytest.raises(lightning.GuardError, match="ownership is unknown"):
        with run.recovery():
            run.mutate()
    assert state["writes"] == [AGENT]
    assert "LIGHTNING FAILED: completion unknown" in capsys.readouterr().err


def test_async_operation_never_sends_bearer_token_to_untrusted_url(azure_demo, monkeypatch):
    run, _ = azure_demo
    http = Mock(side_effect=AssertionError("Must not follow untrusted URL"))
    monkeypatch.setattr(lightning, "http_json", http)
    with pytest.raises(lightning.GuardError, match="trusted operation URL"):
        run.await_arm_update(202, {"Location": "https://not-azure.example/operation"}, {})
    http.assert_not_called()


def test_arm_polling_is_bounded_and_failure_is_explicit(azure_demo, monkeypatch):
    run, _ = azure_demo
    url = run.settings.arm_endpoint + APIM + "/tenant/operationResults/demo"
    http = Mock(return_value=(202, {}, {"status": "InProgress"}))
    monkeypatch.setattr(lightning, "http_json", http)
    with pytest.raises(RuntimeError, match="bounded polling"):
        run.await_arm_update(202, {"Azure-AsyncOperation": url}, {})
    assert http.call_count == 60
    http.return_value = (200, {}, {"status": "Failed"})
    with pytest.raises(RuntimeError, match="update Failed"):
        run.await_arm_update(202, {"Azure-AsyncOperation": url}, {})


def test_measure_and_budget_failure_preserve_reset_without_retrying_inference(azure_demo, monkeypatch):
    run, state = azure_demo
    assert "propagation_seconds=" in run.measure()["status"]
    assert state["writes"] == [AGENT, "none"]
    def budget(stage):
        state["calls"] += 1
        run.last_outcome = "budget_blocked"
        return {"status": 429}
    monkeypatch.setattr(run, "call", budget)
    before = state["calls"]
    with pytest.raises(RuntimeError, match="no retries"):
        run.measure()
    assert state["calls"] == before + 1 and state["value"] == "none"
