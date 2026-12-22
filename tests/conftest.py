import os

# Set before anything imports backend.config. No test talks to a real service.
os.environ.update(SUPABASE_URL="http://localhost:9", SUPABASE_ANON_KEY="x.y.z", GROQ_API_KEY="", CORS_ORIGINS="")
