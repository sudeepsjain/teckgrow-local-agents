"""Claude through the API: billed to a Claude Console account (`ant auth login`, or an API key)."""
from __future__ import annotations

from .base import Provider


class ClaudeAPI(Provider):
    id = "claude-api"
    name = "Claude API"
    uses = "API billing on a Claude Console account (sign in with `ant auth login`, or set ANTHROPIC_API_KEY)"
    kind = "api"
    default_model = "claude-opus-5-5"

    def available(self) -> tuple[bool, str]:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False, "The Anthropic library isn't installed (the tool's 'cloud' extra)."
        return True, "Ready. Credentials are checked when you test or send."

    def ask(self, system, user, model="", report=lambda m, f=None: None) -> dict:
        import anthropic
        no_creds = {"error": "No Claude API credentials on this PC. Run `ant auth login`, or set ANTHROPIC_API_KEY. "
                             "Or choose Claude Code under Setup to use your Claude subscription."}
        try:
            client = anthropic.Anthropic()
        except anthropic.AnthropicError:
            return no_creds
        try:
            resp = client.beta.messages.create(
                model=model or self.default_model, max_tokens=16000, system=system,
                messages=[{"role": "user", "content": user}], output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except anthropic.AuthenticationError:
            return no_creds
        except TypeError as e:              # the SDK found no credentials at all
            if "authentication" in str(e).lower():
                return no_creds
            raise
        except anthropic.APIStatusError as e:
            return {"error": f"The API returned an error ({e.status_code})."}
        except anthropic.APIConnectionError:
            return {"error": "Couldn't reach the API."}
        if resp.stop_reason == "refusal":
            return {"error": "The model declined this question."}
        return {"text": "".join(b.text for b in resp.content if b.type == "text"),
                "usage": {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}}
