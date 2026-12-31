# Third-party materials and license scope

The root [LICENSE](LICENSE) applies to original ARGUS material owned by Shankar Adhikary. It does not replace the licenses or usage terms of external components.

| Material | Where to inspect it | Scope note |
| --- | --- | --- |
| JavaScript packages and fonts | `ARGUS-Frontend/package-lock.json`, `ARGUS-Frontend/package.json` | Installed packages keep their own licenses. The repository does not relicense them. |
| Python packages and container images | `ARGUS-Pipeline/requirements*.txt`, `ARGUS-Pipeline/Dockerfile`, `ARGUS-Pipeline/docker-compose.yml` | Resolve and retain the upstream licenses and notices for the versions actually shipped. |
| SourceAFIS integration | `ARGUS-Pipeline/vendor/sourceafis/pom.xml` and fingerprint configuration | Java artifacts are fetched or installed separately; the ARGUS license does not cover SourceAFIS. |
| Public FIR research material | [FIR field learning](docs/FIR_FIELD_LEARNING.md) | Rights for the underlying FIR images are not established by the dataset's software notice. Downloaded images and model artifacts are outside the tracked release. |
| LibriSpeech voice research | [Biometric validation](docs/BIOMETRIC_VALIDATION.md) | The public speech corpus is downloaded locally for research and is not part of the tracked repository. Its own attribution and use terms apply. |
| Geographic reference tables | `ARGUS-Pipeline/data/` | Confirm the origin and redistribution rights of each non-synthetic table before packaging it for external distribution. |

The tracked evaluation FIRs and small demo samples are fictional fixtures. Runtime uploads, private `.env` files, local TLS keys, downloaded research corpora and model weights are ignored by Git and are not covered by a source-code license grant. This is a scope note; a release distributor should generate a version-specific dependency notice inventory from the final shipped artifacts.
