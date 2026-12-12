"""Tiny live probe: which configured models answer, and which JSON modes they accept."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from agent import config  # noqa: E402


def probe_groq():
    from groq import Groq
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
              "additionalProperties": False}
    for model in [config.REASONING_MODEL, *config.FALLBACK_MODELS]:
        for mode in ("json_schema", "json_object"):
            fmt = ({"type": "json_schema", "json_schema": {"name": "r", "schema": schema, "strict": False}}
                   if mode == "json_schema" else {"type": "json_object"})
            try:
                r = client.chat.completions.create(
                    model=model, messages=[{"role": "user", "content": 'Reply with JSON {"ok": true}.'}],
                    response_format=fmt, max_tokens=200)
                msg = r.choices[0].message
                print("groq", model, mode, "OK", repr((msg.content or "")[:60]), r.usage.prompt_tokens, r.usage.completion_tokens)
                break
            except Exception as e:  # noqa: BLE001
                print("groq", model, mode, "ERR", type(e).__name__, str(e)[:140])


def probe_gemini():
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    try:
        r = client.models.generate_content(
            model=config.VISION_MODEL, contents='Reply with JSON {"ok": true}.',
            config=types.GenerateContentConfig(response_mime_type="application/json", max_output_tokens=50))
        u = r.usage_metadata
        print("gemini", config.VISION_MODEL, "OK", repr((r.text or "")[:60]), u.prompt_token_count, u.candidates_token_count)
    except Exception as e:  # noqa: BLE001
        print("gemini", config.VISION_MODEL, "ERR", type(e).__name__, str(e)[:200])


if __name__ == "__main__":
    probe_groq()
    probe_gemini()
