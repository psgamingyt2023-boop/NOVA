import os

def provider_status():
    return {
        "claude_configured": bool(os.getenv("ANTHROPIC_API_KEY")),
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
    }

class ProviderNotConfigured(RuntimeError):
    pass
