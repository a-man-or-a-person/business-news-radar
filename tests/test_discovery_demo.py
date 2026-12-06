import socket

from demo import run_demo
from demo_v2 import run_discovery_demo
from ml.event_scope_v1.discovery import geography, used_channel


def test_offline_discovery_keeps_citations_and_rejects_foreign_rate(monkeypatch):
    def reject_network(*args, **kwargs):
        raise AssertionError("Unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    result = run_discovery_demo()
    assert result["foreign_rate"] == {}
    assert list(result["domestic_rate"]) == ["U_9000001"]
    rate = result["domestic_rate"]["U_9000001"]
    channel = rate["channels"][0]
    assert channel["kind"] == "financing"
    assert used_channel(rate, channel["feature_refs"], channel["event_fact_ids"]) == channel
    assert used_channel(rate, channel["feature_refs"], ["unrelated fact"]) is None
    assert len(result["industry_rule"]) == 3
    assert {match["primary"] for match in result["industry_rule"].values()} == {"activity"}


def test_regional_scope_uses_supplied_portfolio_stems():
    profile = run_demo()["profiles"][0]
    profile["raw"]["REGION"] = "Казань"
    scope = {"geography": ["казань"]}
    assert geography(scope, profile, {"казан"}) == "registration_region_match"
    profile["raw"]["REGION"] = "Самара"
    assert geography(scope, profile, {"казан"}) == "unconfirmed"
