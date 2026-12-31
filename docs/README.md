# ARGUS documentation

This directory contains the current operational guides and the original product
reference material for ARGUS.

## Current guides

- [Handover and hackathon runbook](HANDOVER.md) — start, presentation path, verification, and remaining gates
- [Latest local verification](reports/local-verification-2026-12-31.md) — current test results and checks blocked by the inactive Docker daemon
- [Deployment](DEPLOYMENT.md) — local, demo, and production-oriented procedures
- [Testing](TESTING.md) — automated checks, smoke tests, and adapter validation
- [External readiness](EXTERNAL_READINESS.md) — owners, acceptance evidence, and go-live boundaries
- [SSO](SSO.md) — optional Keycloak/OIDC configuration
- [Notifications](NOTIFICATIONS.md) — inbox, email, and SMS delivery
- [Operations features](OPERATIONS_FEATURES.md) — behavior, permissions, and safety limits
- [Voice biometrics design](voice-biometrics-design.md) — design constraints and validation boundaries
- [QA report](QA_REPORT_2026-10-03.md) — recorded browser and usability verification

## Requirements reference

The [requirements](requirements/) directory preserves the product, technical,
architecture, UI, and implementation references used to build the current
synthetic-data demonstration platform. These documents describe intended
behavior and design context; they are not approval for live law-enforcement
deployment.

## Scope boundary

ARGUS is ready for controlled demonstrations with synthetic data. Live agency
connectors, legal approval, identity-provider acceptance, independent security
assessment, and production operations remain external prerequisites. See
[External readiness](EXTERNAL_READINESS.md) before planning any real deployment.
