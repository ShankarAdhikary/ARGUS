"""ARGUS-USERS: Generated temporary passwords satisfy the password policy"""


def test_generated_temporary_passwords_satisfy_the_passwo():
    import account_policy as ap
    for _ in range(25):
        pw = ap.generate_password()
        assert ap.password_problems(pw, "ARGUS-ADM-1", "Argus Admin", set()) == [], pw
