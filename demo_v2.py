"""Replay three fictional events through the hackathon's Discovery V2."""

import json

from demo import run_demo
from ml.event_scope_v1.discovery import match_event


def run_discovery_demo():
    profiles = {profile["company_id"]: profile for profile in run_demo()["profiles"]}
    rate = {
        "event_id": "demo:rate", "status": "ok", "assertion_status": "announced",
        "event_type": "key_rate", "jurisdiction": "Россия", "subject": "Ставка",
        "facts": [{"quote": "В вымышленном сценарии Банк России повысил ключевую ставку."}],
    }
    activity = {
        "event_id": "demo:industry", "status": "ok", "assertion_status": "proposed",
        "event_type": "regulation", "jurisdiction": "Россия", "subject": "Металлургия",
        "facts": [{"quote": "В вымышленном сценарии предложено правило для производителей стали."}],
    }
    scope = {"status": "fixture", "scope": {"breadth": "sector", "geography": [], "affected": [{
        "okved": "24.10", "role": "producer", "channel": "regulation",
        "mechanism": "Проверка применимости отраслевого правила", "fact_ids": [0],
    }]}}
    foreign_rate = {**rate, "event_id": "demo:foreign_rate", "jurisdiction": "США",
                    "facts": [{"quote": "В вымышленном сценарии ФРС США повысила процентную ставку."}]}
    return {
        "data_source": "synthetic",
        "domestic_rate": match_event("demo_rate", rate, None, profiles),
        "industry_rule": match_event("demo_industry", activity, scope, profiles),
        "foreign_rate": match_event("demo_foreign_rate", foreign_rate, None, profiles),
    }


if __name__ == "__main__":
    print(json.dumps(run_discovery_demo(), ensure_ascii=True, indent=2))
