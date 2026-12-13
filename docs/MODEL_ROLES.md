# Which model does which job

The table is `app/intelligence/model_roles.py`. It is a config table: override any
role with JSON in `NOVA_MODEL_ROLES`, and the rest keep their defaults.

## The real list on his Groq key

`GET https://api.groq.com/openai/v1/models` on 12 December 2026 returned 11 active
models. Context windows are from the API; speeds are from Groq's model page.

| Model | Context | Tools | What it is |
| --- | --- | --- | --- |
| `openai/gpt-oss-120b` | 131,072 | yes (verified live) | reasoning model, ~500 tok/s, the strongest here |
| `openai/gpt-oss-20b` | 131,072 | yes (verified live) | reasoning model, ~1000 tok/s, the fastest useful one |
| `qwen/qwen3.8-27b` | 131,072 | yes (verified live) | preview status, ~450 tok/s, a genuine second opinion |
| `openai/gpt-oss-safeguard-20b` | 131,072 | no | a safety classifier with a 2,000 TPM cap |
| `allam-2-7b` | 4,096 | no | Arabic-focused small model |
| `canopylabs/orpheus-v1-english` | 4,000 | no | text to speech |
| `canopylabs/orpheus-arabic-saudi` | 4,000 | no | text to speech |
| `meta-llama/llama-prompt-guard-2-22m` | 512 | no | prompt classifier |
| `meta-llama/llama-prompt-guard-2-86m` | 512 | no | prompt classifier |
| `whisper-large-v3` | 448 | no | speech to text |
| `whisper-large-v3-turbo` | 448 | no | speech to text |

**There is no vision model on his key.** Groq's list has nothing that takes an
image, so the vision role points at Google's `gemini-3.8-flash`, which is
multimodal. If only a Groq key exists, the vision role reports itself unavailable
rather than quietly handing the job to a text model.

**Not usable for chat, and excluded from every role:** the two Orpheus models
(audio output), both prompt-guard models (classifiers with 512-token windows), both
Whisper models (audio input), the safeguard model (a classifier on a 2,000 TPM
budget), and `allam-2-7b` (4k context, Arabic-focused, too small for project work).

## The mapping

| Role | First choice | Then | Why |
| --- | --- | --- | --- |
| `trivial` | groq `gpt-oss-20b` | groq `qwen3.8-27b`, gemini flash | a greeting does not need the big model, and 20b is the fastest thing with tools |
| `fast` | groq `gpt-oss-20b` | groq `qwen3.8-27b` | first token and low-latency work |
| `reasoning` | groq `gpt-oss-120b` | groq `qwen3.8-27b`, gemini flash | hard planning; 120b is the strongest model on the key |
| `coding` | groq `gpt-oss-120b` | groq `qwen3.8-27b`, gemini flash | same model the coding harness ships as its default |
| `vision` | gemini `gemini-3.8-flash` | — | the only multimodal model available to him |
| `general` | groq `gpt-oss-120b` | gemini flash, groq `qwen3.8-27b` | hard answers |

Editing it:

```
NOVA_MODEL_ROLES='{"coding": [["groq", "qwen/qwen3.8-27b"]]}'
```

A malformed value is ignored and the defaults stand, rather than leaving NOVA with
no model at all. An empty list for a role is ignored for the same reason.

## The ensemble and the roles

The ensemble takes its candidates from this table, so with a single Groq key it
still asks two genuinely different models (`gpt-oss-120b` and `qwen3.8-27b`) rather
than the same model three times. A Google key adds a third from another provider.
A model id never appears twice in one turn.
