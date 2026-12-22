#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/backend"
uv sync
mkdir -p voices
(cd voices && uv run --project .. python -m piper.download_voices en_US-lessac-medium)
test -f voices/en_US-lessac-medium.onnx || { echo "voice download failed"; exit 1; }
uv run python -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='int8')"
echo "voice models ready"
