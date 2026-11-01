"""ARGUS-REPORTS: A forged or reused signature is rejected"""


def test_a_forged_or_reused_signature_is_rejected():
    import report_signing as rs
    sha = rs.sha256_hex(b"x")
    sig = rs.sign("exp-1", "case-1", sha, "t")
    assert not rs.verify("0" * 64, "exp-1", "case-1", sha, "t")
    assert not rs.verify(sig, "exp-2", "case-1", sha, "t")
    assert not rs.verify("", "exp-1", "case-1", sha, "t")
