# Free model providers

Checked against each provider's own documentation on 12 December 2026. The
shipped default is Groq's free plan; Google AI Studio and OpenRouter are
alternates that cost one env var each. Anything
that could not be confirmed is listed as dropped, not guessed.

**Every free tier needs one free account and an API key.** No provider serves a
useful model with no account at all. That is the honest floor.

## Shipped default

| Provider | Free? | Card? | Free limits | Endpoint and style |
| --- | --- | --- | --- | --- |
| Groq | Yes, free plan | No | The published table is the Developer plan base: 30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD per model. Your own free-plan numbers are on the Limits page in the console, and every response carries them in `x-ratelimit-*` headers. | `https://api.groq.com/openai/v1`, OpenAI-compatible chat completions with native function calling |

Default model: `openai/gpt-oss-120b` (131k context, 65k max output). Fallbacks
already in the code: `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`.

Why Groq: it is the strongest free coding model of the free tiers checked, it
speaks the OpenAI wire format so the tool-calling router and the coding harness
use one code path, and it is fast. The catch is the 8,000 tokens-per-minute
figure on the Developer table: a large file read can use a minute's budget in
one call, so long coding sessions will hit 429s and the code retries and steps
down the model chain rather than dying.

NOVA ships the key entry for this provider (Connect free Groq API key), and the
coding harness defaults to it as well.

## Alternates, one env var each

| Provider | Free? | Card? | Free limits | Endpoint and style | Free model ids |
| --- | --- | --- | --- | --- | --- |
| Google AI Studio (Gemini API) | Yes, permanent free tier | No | Per project, shown in AI Studio. The rate-limit page shows 30 RPM / 100,000 TPM / 300 RPD for standard models and states the numbers are not guaranteed. `gemini-3.8-flash` is listed as "Free of charge" on input and output. | `https://generativelanguage.googleapis.com/v1beta/models/<model>:generateContent`, Gemini JSON, not OpenAI-shaped | `gemini-3.8-flash`, with `gemini-3.6-flash` and `gemini-3.5-flash-lite` as fallbacks in the code |
| OpenRouter | Yes, `:free` models | No | 20 requests per minute. 50 free-model requests per day while you have purchased fewer than 10 credits, 1,000 per day once you have bought 10 or more. | `https://openrouter.ai/api/v1`, OpenAI-compatible | Any id ending in `:free` from the models list; set `NOVA_OPENROUTER_MODEL` to the exact id |
| Cloudflare Workers AI | Yes | No | 10,000 Neurons per day on the Workers free plan | Account-scoped Workers AI API, not wired into NOVA yet | `@cf/...` models |

## Dropped after checking, with the reason

| Provider | Reason |
| --- | --- |
| Mistral | "Free mode includes a monthly allowance for trying Vibe and Studio, but no API usage." API calls return HTTP 402 until pay-as-you-go is enabled. |
| Cerebras | "Is there a permanently free tier? No." The $5 trial needs a verified payment method and expires in 30 days. |
| GitHub Models | Retired 30 July 2026: playground, catalog and inference API are gone for every customer. |
| Hugging Face Inference Providers | Free accounts get no included monthly credits; credits must be purchased or you need PRO. |

## The zero-key path

`llama.cpp` with a small GGUF model on the laptop needs no account and no network
after the download. On an i7 with Iris Xe it is free and offline, and it is slow
and weak: expect a few tokens per second and noticeably worse answers than any
free cloud tier. It ships **off** (`NOVA_ENABLE_LOCAL_LLAMA=false`) because a bad
first impression is worse than a sign-in prompt.

To turn it on:

1. Download a llama.cpp Windows build and a small instruct GGUF (a 4B-class Q4
   quantisation is the sensible size for 16 GB of RAM).
2. Start the server:
   `llama-server.exe -m model.gguf --port 8080 --ctx-size 8192`
3. In `.env`:
   ```
   NOVA_ENABLE_LOCAL_LLAMA=true
   NOVA_LOCAL_LLAMA_URL=http://127.0.0.1:8080/v1
   NOVA_LOCAL_LLAMA_MODEL=local
   ```
4. Restart NOVA. The local server is tried after the cloud keys, so it is the
   offline fallback rather than the default.

## Voice, plainly

The sampled voice from earlier was cloud TTS (Gemini, voice Charon). Google's
pricing page does not list the TTS models, so its free-tier status is not
confirmed, and it should be assumed to need a key that can bill. The free voice
stays Piper: offline, male, and not the sampled timbre. No amount of Piper tuning
turns it into the cloud voice.
