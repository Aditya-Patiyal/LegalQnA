from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_ANON_KEY = os.environ["SUPABASE_ANON_KEY"]
# Only needed by scripts/index_law_kb.py — never used to serve a request.
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))

# Per-user limits on requests that use the shared Groq quota.
AI_REQUESTS_PER_MINUTE = int(os.getenv("AI_REQUESTS_PER_MINUTE", "5"))
AI_REQUESTS_PER_DAY = int(os.getenv("AI_REQUESTS_PER_DAY", "20"))
# Across all accounts on one internet connection, so new sign-ups don't reset the limit.
# Higher than the per-user limit because homes, colleges and mobile networks share addresses.
AI_REQUESTS_PER_DAY_PER_IP = int(os.getenv("AI_REQUESTS_PER_DAY_PER_IP", "40"))
