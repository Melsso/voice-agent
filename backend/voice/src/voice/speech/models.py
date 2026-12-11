import shutil
import uuid
from pathlib import Path
from urllib.request import urlopen

PIPER_VOICES_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def _voice_url(voice: str, filename: str) -> str:
    # "en_US-lessac-medium" -> en/en_US/lessac/medium/<filename>
    language_region, rest = voice.split("-", 1)
    name, quality = rest.rsplit("-", 1)
    language = language_region.split("_")[0]
    return f"{PIPER_VOICES_URL}/{language}/{language_region}/{name}/{quality}/{filename}"


def _download(url: str, target: Path) -> None:
    partial = target.with_name(f"{target.name}.{uuid.uuid4().hex}.part")
    with urlopen(url, timeout=60) as response, open(partial, "wb") as out:
        shutil.copyfileobj(response, out)
    partial.replace(target)


def ensure_piper_voice(voice: str, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    model = directory / f"{voice}.onnx"
    config = directory / f"{voice}.onnx.json"
    for target in (model, config):
        if not target.exists():
            _download(_voice_url(voice, target.name), target)
    return model