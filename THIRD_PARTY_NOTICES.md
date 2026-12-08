# Third-party notices for NOVA

## Piper TTS runtime

NOVA uses Piper TTS 1.9.0 from the Open Home Foundation project:
https://github.com/OHF-Voice/piper1-gpl

The Piper runtime is distributed under GNU General Public License version 3.0.
The project source and complete license are available at the upstream repository.
The Python package is pinned in requirements-voice.txt as piper-tts==1.9.0.

## Piper voice model: en_US-joe-medium

The installer includes en_US-joe-medium.onnx and its JSON configuration from:
https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/joe/medium

The upstream model card identifies the voice dataset license as CC0:
https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/joe/medium/MODEL_CARD

The model is downloaded by the Windows build workflow, checked against its published
SHA-256 digest, and included with the installer. The model card is bundled beside it
as en_US-joe-medium.MODEL_CARD.

## Vosk

NOVA uses Vosk for offline speech recognition:
https://github.com/alphacep/vosk-api
