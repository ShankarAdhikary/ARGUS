"""Runtime configuration for the ARGUS MVP.

All infrastructure addresses come from environment variables so the same code
can run locally or inside Docker Compose.

SECURITY: Every secret must be set explicitly. The application will refuse to
start if any required secret is missing when running outside of development mode.
"""

import os


# Secrets rendered by the Vault agent sidecar: one file per secret (file name = lower-cased variable name). A non-empty
# file wins over the environment variable, so a deployment can move a secret into Vault without touching the code.
SECRETS_DIR = os.getenv("SECRETS_DIR", "/vault/secrets")


def _secret(key: str) -> str | None:
    try:
        with open(os.path.join(SECRETS_DIR, key.lower()), encoding="utf-8") as fh:
            value = fh.read().strip()
        if value:
            return value
    except OSError:
        pass
    return os.getenv(key)


def _require(key: str, default: str | None = None) -> str:
    """Return the secret (Vault file, else env var) or raise RuntimeError if it is missing in production."""
    value = _secret(key)
    if value is None:
        value = default
    if not value:
        raise RuntimeError(
            f"[ARGUS] Required environment variable {key!r} is not set. "
            "Set it in your .env file or container environment before starting."
        )
    return value


_DEV_MODE = os.getenv("ARGUS_ENV", "production").lower() in ("dev", "development", "local")
_POLICE_MODE_VALUE = os.getenv("ARGUS_POLICE_MODE", "false").strip().lower()
if _POLICE_MODE_VALUE not in {"true", "false"}:
    raise RuntimeError("[ARGUS] ARGUS_POLICE_MODE must be true or false")
POLICE_MODE = _POLICE_MODE_VALUE == "true"
if POLICE_MODE:
    # Transformers/Hugging Face must use only files already present on disk.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "localhost:9000")
MINIO_ACCESS_KEY = _secret("MINIO_ACCESS_KEY") or "admin"
MINIO_SECRET_KEY = _require("MINIO_SECRET_KEY", "password" if _DEV_MODE else None)
MINIO_SECURE = os.getenv("MINIO_SECURE", "false").lower() == "true"
BUCKET_NAME = os.getenv("MINIO_BUCKET", "argus-raw-data")

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD = _secret("REDIS_PASSWORD") or None  # None = no auth (local dev)
ELASTICSEARCH_URL = os.getenv("ELASTICSEARCH_URL", "http://localhost:9200")
ELASTICSEARCH_USER = os.getenv("ELASTICSEARCH_USER", "elastic")
ELASTICSEARCH_PASSWORD = _secret("ELASTICSEARCH_PASSWORD")
# Only send basic auth when a password is configured, so a local unsecured
# Elasticsearch still works for development.
ES_AUTH_KWARGS = (
    {"basic_auth": (ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD)}
    if ELASTICSEARCH_PASSWORD
    else {}
)
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = _require("NEO4J_PASSWORD", "password" if _DEV_MODE else None)

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq").lower()
GROQ_API_KEY = _secret("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")

# Gemini is reached through its OpenAI-compatible surface, so both providers
# share one request shape and differ only in URL, key and model.
GEMINI_API_KEY = _secret("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
GEMINI_BASE_URL = os.getenv(
    "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"
)
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
CORS_ORIGINS = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if origin.strip()]

POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_USER = os.getenv("POSTGRES_USER", "admin")
POSTGRES_PASSWORD = _require("POSTGRES_PASSWORD", "password" if _DEV_MODE else None)
POSTGRES_DB = os.getenv("POSTGRES_DB", "argus_db")

JWT_SECRET = _require("JWT_SECRET", "argus-dev-secret-change-in-production" if _DEV_MODE else None)
JWT_ALGORITHM = "HS256"
# Lifetime of a case share link (QR). Kept short on purpose; the link never grants access by itself.
SHARE_TOKEN_MINUTES = max(1, min(int(os.getenv("SHARE_TOKEN_MINUTES", "60")), 24 * 60))
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "480" if _DEV_MODE else "60"))

# Built-in TOTP MFA (authenticator apps). Roles listed here MUST enrol before they can sign in;
# everyone else may opt in from the Security page.
MFA_REQUIRED_ROLES = [r.strip() for r in os.getenv("MFA_REQUIRED_ROLES", "").split(",") if r.strip()]
MFA_ISSUER = os.getenv("MFA_ISSUER", "ARGUS")
# Fernet key used to encrypt TOTP secrets at rest. Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
MFA_ENCRYPTION_KEY = _secret("MFA_ENCRYPTION_KEY") or ""

# Notifications (email and SMS). Both are optional; with neither configured alerts stay in the app. Messages never carry case content.
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = _secret("SMTP_PASSWORD") or ""
SMTP_FROM = os.getenv("SMTP_FROM", "argus@localhost")
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "true").lower() == "true"
SMS_WEBHOOK_URL = os.getenv("SMS_WEBHOOK_URL", "")            # your SMS gateway: receives POST {"to": "...", "message": "..."}
SMS_WEBHOOK_TOKEN = _secret("SMS_WEBHOOK_TOKEN") or ""
NOTIFY_DIGEST_MINUTES = int(os.getenv("NOTIFY_DIGEST_MINUTES", "10"))     # at most one message per person per channel in this window
NOTIFY_INTERVAL_SECONDS = int(os.getenv("NOTIFY_INTERVAL_SECONDS", "60"))
RULES_INTERVAL_SECONDS = int(os.getenv("RULES_INTERVAL_SECONDS", "3600"))
PUBLIC_BASE_URL = os.getenv("PUBLIC_API_BASE_URL", "https://localhost").rstrip("/")

# Hindi/Indic NER fallback (off by default: needs the optional requirements-indic.txt and a ~400 MB model download).
ENABLE_INDIC_NER = os.getenv("ENABLE_INDIC_NER", "false").lower() == "true"
INDIC_NER_MODEL = os.getenv("INDIC_NER_MODEL", "ai4bharat/IndicNER")
INDIC_NER_MIN_SCORE = float(os.getenv("INDIC_NER_MIN_SCORE", "0.5"))

# --- Optional Keycloak / OIDC single sign-on ---
# Leave KEYCLOAK_URL empty (the default) to use ARGUS's own sign-in and JWTs. When it is set, the API instead accepts only
# access tokens issued by that Keycloak realm (verified against its published signing keys) and turns local sign-in off.
KEYCLOAK_URL = os.getenv("KEYCLOAK_URL", "").rstrip("/")
KEYCLOAK_REALM = os.getenv("KEYCLOAK_REALM", "argus")
KEYCLOAK_ISSUER = os.getenv("KEYCLOAK_ISSUER", "")            # defaults to <KEYCLOAK_URL>/realms/<realm>; set if the public issuer differs
KEYCLOAK_AUDIENCE = os.getenv("KEYCLOAK_AUDIENCE", "argus-api")
KEYCLOAK_CLIENT_ID = os.getenv("KEYCLOAK_CLIENT_ID", "argus-web")   # the web app's PUBLIC client (authorization code + PKCE, no secret)
KEYCLOAK_ROLE_CLAIM = os.getenv("KEYCLOAK_ROLE_CLAIM", "realm_access.roles")   # dotted path to the list of role names
KEYCLOAK_JURISDICTION_CLAIM = os.getenv("KEYCLOAK_JURISDICTION_CLAIM", "jurisdiction")

LOGIN_MAX_FAILURES = int(os.getenv("LOGIN_MAX_FAILURES", "5"))
LOGIN_LOCKOUT_SECONDS = int(os.getenv("LOGIN_LOCKOUT_SECONDS", "900"))
MAX_REQUEST_BYTES = int(os.getenv("MAX_REQUEST_BYTES", str(100 * 1024 * 1024)))


# Values that appear in this public repository (.env.example, docs, older defaults). They must never be used for real.
_KNOWN_WEAK = {"changeme", "password", "admin", "secret", "argus-dev-secret-change-in-production"}


def is_weak_secret(value: str | None) -> bool:
    v = (value or "").strip()
    return len(v) < 12 or v.lower() in _KNOWN_WEAK or v.upper().startswith("CHANGE_ME")


def assert_production_safe() -> None:
    """Refuse to boot with unsafe settings unless ARGUS_ENV is dev/local."""
    if _DEV_MODE:
        return
    problems = []
    if len(JWT_SECRET) < 32:
        problems.append("JWT_SECRET must be at least 32 characters")
    for name, value in (
        ("JWT_SECRET", JWT_SECRET), ("POSTGRES_PASSWORD", POSTGRES_PASSWORD), ("NEO4J_PASSWORD", NEO4J_PASSWORD),
        ("MINIO_SECRET_KEY", MINIO_SECRET_KEY), ("REDIS_PASSWORD", REDIS_PASSWORD),
        ("ELASTICSEARCH_PASSWORD", ELASTICSEARCH_PASSWORD),
    ):
        if value and is_weak_secret(value):
            problems.append(f"{name} is a placeholder or too short (use `python scripts/init_env.py` to generate real ones)")
    if os.getenv("SEED_DEMO_USERS", "false").lower() == "true":
        problems.append("SEED_DEMO_USERS must not be true (demo credentials are public)")
    if "*" in CORS_ORIGINS:
        problems.append("CORS_ORIGINS must not contain '*'")
    if not REDIS_PASSWORD:
        problems.append("REDIS_PASSWORD must be set")
    if not MFA_ENCRYPTION_KEY:
        problems.append("MFA_ENCRYPTION_KEY must be set (Fernet key for TOTP secrets)")
    if os.getenv("ARGUS_DEBUG_PORTS_OPEN", "false").lower() == "true":
        problems.append(
            "debug ports (Neo4j browser 7474, MinIO console 9001) are published to the host; "
            "start without docker-compose.debug.yml"
        )
    if problems:
        raise RuntimeError("[ARGUS] Unsafe production configuration: " + "; ".join(problems))


def assert_police_safe() -> None:
    """The pilot must never start with demo seeding, including in development mode."""
    if POLICE_MODE and os.getenv("SEED_DEMO_USERS", "false").lower() == "true":
        raise RuntimeError("[ARGUS] Police mode refuses SEED_DEMO_USERS=true; published demo accounts are unsafe")

# Keyed hash for victim pseudonyms (Aadhaar tokens are never stored raw). Changing it orphans existing Victim nodes.
VICTIM_HASH_PEPPER = _require("VICTIM_HASH_PEPPER", "argus-dev-victim-pepper" if _DEV_MODE else None)

# Offline speech-to-text (open-weight Whisper, runs on CPU; no audio leaves the deployment).
ENABLE_VOICE = os.getenv("ENABLE_VOICE", "true").lower() == "true"
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
WHISPER_CACHE_DIR = os.getenv("WHISPER_CACHE_DIR", "/opt/whisper-cache")
VOICE_MAX_BYTES = int(os.getenv("VOICE_MAX_BYTES", str(25 * 1024 * 1024)))

# Voice biometrics (speaker identification). Off until scripts/evaluate_voiceprint.py has been run on real recordings:
# the endpoints are not registered at all while this is false. See docs/voice-biometrics-design.md.
VOICEPRINT_ENABLED = os.getenv("VOICEPRINT_ENABLED", "false").lower() == "true" and not POLICE_MODE
VOICEPRINT_CALIBRATION_FILE = os.getenv("VOICEPRINT_CALIBRATION_FILE", "uploads/voiceprint-calibration.json")
