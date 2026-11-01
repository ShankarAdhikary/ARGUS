"""ARGUS-ALERTS: A broad alert rule raises at most ten individual alerts"""


def test_a_broad_alert_rule_raises_at_most_ten_individual():
    import rules_engine
    shown, held = rules_engine.cap_matches([{"k": i} for i in range(50)])
    assert len(shown) == 10 and held == 40
