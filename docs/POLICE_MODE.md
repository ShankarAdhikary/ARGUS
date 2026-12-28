# Police mode: outbound inventory and operating limits

Set `ARGUS_POLICE_MODE=true` and `SEED_DEMO_USERS=false` in `ARGUS-Pipeline/.env` before starting Compose. The same flag reaches the API and worker. The API refuses to start when demo seeding is enabled or any stored account has a password published in this repository, even if `ARGUS_ENV=development` or SSO is configured. A database check failure also prevents startup. Use a disposable synthetic stack to verify this before a pilot.

In this mode `text_extraction.active_provider()` returns no provider even when Groq or Gemini keys are in Vault. The API therefore uses local Indic NER (when configured with a local model directory) or regex extraction. Email and SMS sending is disabled. Hugging Face libraries are placed in offline mode; Indic NER requires `INDIC_NER_MODEL` to point to a local directory. Whisper requires a local weight file before use. Voiceprint is disabled and face model loading is disabled because those libraries can download weights at run time. The Geographic Risk page now uses the bundled district polygons and no remote map tiles, in every mode. Fonts are bundled by the frontend build.

## Outbound call inventory

| Path | Destination / trigger | Police-mode treatment |
|---|---|---|
| FIR text extraction | Groq or Gemini HTTPS completion API when a key is configured | Disabled by `ARGUS_POLICE_MODE` regardless of keys. |
| Geographic Risk map | OpenStreetMap tile server on map load | Removed from page and CSP; bundled district GeoJSON is fetched from the same origin. |
| Frontend fonts | Inter, JetBrains Mono and Noto Sans Devanagari | Bundled with the app; no runtime font CDN. |
| Alert delivery | Operator-configured SMTP host or SMS webhook | Both channels disabled in police mode. |
| Hindi NER | Hugging Face model download on first use when uncached | Offline flags set; requires an explicit local model directory. |
| Voice transcription | Whisper model download on first use when uncached | Refuses an uncached model in police mode. |
| Face identification | DeepFace ArcFace/RetinaFace weight download on first use | Face model loading disabled in police mode. |
| Voice identification | SpeechBrain model download on first use when uncached | Voiceprint endpoints disabled in police mode. |
| SSO | Keycloak discovery/signing-key fetch from the configured `KEYCLOAK_URL`; browser token exchange | Optional; configure only an agency-controlled local endpoint. Sign-in may fail without it. |
| Browser API | `VITE_API_BASE_URL` in the built frontend | Build for the local nginx origin; an external value can send case requests elsewhere. |
| Core data services | Postgres, Neo4j, Elasticsearch, Redis and MinIO over Compose network; Vault agent to Vault | Required internal service traffic. Keep the stack on an agency-controlled network. |
| Image/geo/script health checks | `/health` through localhost or configured `ARGUS_BASE_URL` | Operator commands only; do not point at an external host. Geo asset generation reads a supplied local file. |
| Image build and dependency install | Docker registries, apt, PyPI, Maven, optional PyTorch/Hugging Face and model weights | Build-time traffic, before any case data is loaded. Build and pin the image before transfer to an isolated pilot host. |

`ARGUS_POLICE_MODE` controls application paths; it does not replace host or container egress rules. For a claim that *no* case data can leave the machine, deploy with a deny-by-default outbound firewall, local DNS and local SSO/API origins, then test the actual image on that network. The unit test blocks socket connections during the text case-processing path; it is not a whole-stack egress audit.
