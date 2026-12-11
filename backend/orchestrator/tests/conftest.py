import os

os.environ.setdefault("ORCH_REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("ORCH_LLM_PROVIDER", "fake")
os.environ.setdefault("ORCH_LLM_MODEL", "fake")
