"""ARGUS-REPORTS: A report that changes by a single byte no longer verifies"""


def test_a_report_that_changes_by_a_single_byte_no_longer():
    import report_signing as rs
    data = b"%PDF-1.4 report body " * 50
    sha = rs.sha256_hex(data)
    sig = rs.sign("exp-1", "case-1", sha, "2026-10-01T10:00:00Z")
    assert rs.verify(sig, "exp-1", "case-1", sha, "2026-10-01T10:00:00Z")
    tampered = bytearray(data); tampered[10] ^= 1
    assert not rs.verify(sig, "exp-1", "case-1", rs.sha256_hex(bytes(tampered)), "2026-10-01T10:00:00Z")
