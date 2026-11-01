"""ARGUS-USERS: Published demo passwords and weak passwords are rejected"""


def test_published_demo_passwords_and_weak_passwords_are_():
    import account_policy as ap
    for weak in ("demo123", "password123", "short1A!", "aaaaaaaaaaaaaaaa"):
        assert ap.password_problems(weak, "ARGUS-ADM-1", "Argus Admin", {"demo123", "password123"}), weak
