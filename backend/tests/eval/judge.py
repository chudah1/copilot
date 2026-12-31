"""Shared paid judge for both rubrics."""
import asyncio
import json
import os


def _strip_fences(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    return raw


def _judge_family(model: str) -> str:
    """Route a judge model name to the right provider family."""
    m = model.lower()
    if "claude" in m:
        return "anthropic"
    if m.startswith("gpt") or m.startswith("o3") or m.startswith("o1") or m.startswith("o4"):
        return "openai"
    if "gemini" in m:
        return "gemini"
    return "anthropic"


def require_judge(model: str) -> None:
    variable = _judge_family(model).upper() + "_API_KEY"
    if not os.environ.get(variable):
        raise RuntimeError(f"{variable} required for judge '{model}'")


async def judge(judge_model: str, system: str, user_msg: str) -> dict:
    require_judge(judge_model)
    family = _judge_family(judge_model)

    if family == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        import anthropic
        client = anthropic.AsyncAnthropic(api_key=key)
        response = await client.messages.create(
            model=judge_model,
            max_tokens=1024,
            system=system,
            messages=[{"role": "user", "content": user_msg}],
            temperature=0,
        )
        raw = next((b.text for b in response.content if hasattr(b, "text")), "")
        return json.loads(_strip_fences(raw))

    if family == "openai":
        key = os.environ.get("OPENAI_API_KEY", "")
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=key)
        # o-series models reject temperature=0 and response_format
        is_o_series = judge_model.startswith(("o1", "o3", "o4"))
        kwargs = {
            "model": judge_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_msg},
            ],
        }
        if not is_o_series:
            kwargs["temperature"] = 0
            kwargs["response_format"] = {"type": "json_object"}
        response = await client.chat.completions.create(**kwargs)
        raw = response.choices[0].message.content or "{}"
        return json.loads(_strip_fences(raw))

    if family == "gemini":
        key = os.environ.get("GEMINI_API_KEY", "")
        from google import genai
        from google.genai import types as gtypes
        client = genai.Client(api_key=key)
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=judge_model,
            contents=f"{system}\n\n{user_msg}",
            config=gtypes.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0,
            ),
        )
        return json.loads(_strip_fences(response.text or "{}"))

    raise RuntimeError(f"Unknown judge family for model '{judge_model}'")
