import os

os.environ.setdefault("VOICE_HOST", "127.0.0.1")
os.environ.setdefault("VOICE_PORT", "8200")
os.environ.setdefault("VOICE_REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("VOICE_STT_PROVIDER", "whisper")
os.environ.setdefault("VOICE_STT_MODEL", "tiny")
os.environ.setdefault("VOICE_STT_LANGUAGE", "en")
os.environ.setdefault("VOICE_STT_DEVICE", "cpu")
os.environ.setdefault("VOICE_STT_COMPUTE_TYPE", "int8")
os.environ.setdefault("VOICE_TTS_PROVIDER", "piper")
os.environ.setdefault("VOICE_TTS_VOICE", "en_US-lessac-medium")