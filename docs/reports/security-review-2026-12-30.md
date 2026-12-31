# Security review — 2026-12-30

Scope: local ARGUS frontend, Python API, Nginx edge, Compose configuration, and the currently running API image. This is a defensive review of a private deployment; it does not certify the absence of vulnerabilities.

## Checks and results

| Area | Result | Evidence / remaining work |
| --- | --- | --- |
| Frontend dependency advisories | Pass | `npm audit --json`: 0 findings. |
| Python static analyzer | Triaged | Initial Bandit scan found 1 high, 30 medium and 39 low severity heuristics. The high item was SHA-1 for saved-search notification deduplication; changed to SHA-256. Rescan: 0 high, 30 medium, 39 low. Medium SQL-string heuristics reviewed use fixed fragments / allowlisted field names with bound values. `pickle.load` on locally generated model artifacts remains a trust-boundary consideration; model directory permissions and provenance need operational control. |
| Python runtime advisories | One open | First `pip-audit` found 11 advisory records across Pillow 13.0.0 and Transformers 4.57.6. The final image runs Transformers 5.27.1 and pip 26.3.1. A path-scoped in-container audit of 129 shipped Python packages found exactly one advisory: Pillow CVE-2026-137940. Its affected `PIL.ImageMath` division/modulo operation is not called in ARGUS code; upstream has no published patched release. Track upstream and rescan. |
| Authorization and authentication | Pass for tested paths | Role and jurisdiction tests, route auth inventory, OIDC tests, lockout tests, and face audit tests passed. MFA limiter now refuses verification in police mode if Redis is unavailable. No manual multi-user penetration test was performed. |
| Injection | No direct finding in reviewed paths | SQL/Cypher queries reviewed use bound parameters or allowlisted structure. Reviewed shell calls use argument lists. This is a code review, not a complete taint analysis. |
| Uploads and active content | Hardened | Face ZIP upload now caps compressed/uncompressed size and member count, reads entries under generated local names without extracting archive paths, and limits image bytes. Folder enrollment uses resolved path containment. Unified face enrollment accepts only decodable JPEG/PNG files before saving. |
| Transport / browser policy | Pass for local config | Nginx terminates TLS, redirects HTTP, sends HSTS, CSP, no-sniff, frame denial and noindex headers; API is not directly published. Production still needs a trusted certificate and production-origin verification. |
| Secrets / supply chain | Partial | Local tracked-file pattern review found no private keys or apparent live credentials. Production uses Vault-mounted secret files and rejects weak production settings. This did not include a full Git-history or container/base-image vulnerability scan. Docker base images are version-tagged rather than digest-pinned. |
| Logging / exceptions | Hardened | Face enrollment errors no longer return raw internal exception strings. Face actions log audit metadata. Log retention, alert routing and operator response were not exercised. |
| Browser tokens | Open design risk | Access tokens are stored in browser `localStorage`. CSP reduces script injection opportunity, but any successful same-origin script injection could read a token. Move to a reviewed HttpOnly cookie or equivalent session design before high-sensitivity production deployment. |

The category mapping follows the [OWASP Top 10:2025](https://top10.owasp.org/2025/): access control (A01), configuration (A02), supply chain (A03), cryptography (A04), injection (A05), design (A06), authentication (A07), integrity (A08), logging (A09), and exceptional conditions (A10). Each category was considered; the table above records the concrete evidence and limits. No scan can prove that all vulnerabilities are absent.

## Verification commands

```text
cd ARGUS-Frontend && npm audit --json
cd ARGUS-Pipeline && ARGUS_ENV=local python3 -m pytest tests/unit -q --tb=short
cd ARGUS-Pipeline && docker compose exec -T api python -m pip --version
# Run pip-audit inside a temporary Python 3.12 environment in the API container:
docker compose exec -T api python -m venv --system-site-packages /tmp/argus-runtime-audit
docker compose exec -T api /tmp/argus-runtime-audit/bin/pip install pip-audit
docker compose exec -T api /tmp/argus-runtime-audit/bin/pip-audit --path /usr/local/lib/python3.12/site-packages -f json
```

Backend unit suite: 590 passed, 3 skipped. The 3 skipped tests are optional real-FAISS tests in the local stubbed environment. Security-specific regression tests cover MFA limiter outage, image upload limits, ZIP entries, path containment, and active-content extension rejection.

## Handover gates

1. Track Pillow CVE-2026-137940 until upstream publishes a fix; re-audit after upgrading, or formally accept the current conditional risk with reachability evidence.
2. Obtain a trusted TLS certificate and validate the production hostname, headers, and redirects from outside the host.
3. Replace browser `localStorage` bearer-token persistence for a high-sensitivity operational deployment.
4. Run a container/base-image scan and an authenticated manual test with multiple roles against the deployment candidate.
5. Revalidate IndicNER inference with the gated model weights after the Transformers major-version upgrade; import compatibility alone does not establish model compatibility.

Relevant advisory: [Pillow CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).
