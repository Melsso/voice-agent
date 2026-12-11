import os

os.environ.setdefault("API_HOST", "127.0.0.1")
os.environ.setdefault("API_PORT", "8000")
os.environ.setdefault("API_REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("API_VOICE_WS_URL", "ws://localhost:8200/ws")
