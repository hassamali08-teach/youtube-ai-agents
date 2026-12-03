"""Small ElevenLabs REST client (text-to-speech with the client's cloned voice).

The API key comes from .env (ELEVENLABS_API_KEY) via config.py. Never hard-code it.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import requests

API_BASE = "https://api.elevenlabs.io"
# eleven_v4: the only model family whose language list includes Amharic (checked 2026-11-27);
# eleven_multilingual_v2 / flash_v2_5 do not support Amharic.
DEFAULT_MODEL = "eleven_v4"
DEFAULT_FORMAT = "mp3_44100_128"


class ElevenLabsError(RuntimeError):
    rejected = False  # True: ElevenLabs clearly refused the request, so nothing was changed


def _rejected(message: str) -> ElevenLabsError:
    exc = ElevenLabsError(message)
    exc.rejected = True
    return exc


def _refusal(resp) -> str:
    """Plain words for a 401/403, including ElevenLabs' own reason (e.g. a missing permission)."""
    try:
        detail = resp.json().get("detail") or {}
    except ValueError:
        detail = {}
    reason = detail.get("message") if isinstance(detail, dict) else None
    if isinstance(detail, dict) and detail.get("status") == "missing_permissions":
        return (f"ElevenLabs: {reason} Fix: elevenlabs.io/app/settings/api-keys -> edit this key -> "
                "give it that permission (the key itself stays the same).")
    return f"ElevenLabs refused the API key ({reason or 'check ELEVENLABS_API_KEY and its permissions'})."

class ElevenLabs:
    def __init__(self, api_key: str, *, timeout: float = 120.0, retries: int = 3):
        if not api_key:
            raise ElevenLabsError("ELEVENLABS_API_KEY is empty. Run /youtube-studio:setup.")
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.session.headers.update({"xi-api-key": api_key})

    @classmethod
    def from_config(cls, cfg) -> "ElevenLabs":
        return cls(cfg.require("ELEVENLABS_API_KEY"))

    # -- low level -----------------------------------------------------------------
    def _request(self, method: str, path: str, *, once: bool = False,
                 timeout: float | None = None, **kwargs) -> requests.Response:
        """once=True: never repeat it (a repeat could create or upload something twice)."""
        url = f"{API_BASE}{path}"
        last_error = ""
        tries = 1 if once else self.retries
        for attempt in range(tries):
            try:
                resp = self.session.request(method, url, timeout=timeout or self.timeout, **kwargs)
            except requests.RequestException as exc:
                last_error = f"network error: {exc}"
            else:
                if resp.status_code < 400:
                    return resp
                if resp.status_code in (401, 403):
                    raise _rejected(_refusal(resp))
                if resp.status_code not in (429, 500, 502, 503, 504):
                    message = f"ElevenLabs error {resp.status_code}: {resp.text[:500]}"
                    raise _rejected(message) if resp.status_code < 500 else ElevenLabsError(message)
                if once and resp.status_code == 429:
                    raise _rejected("ElevenLabs is busy (429). Nothing was changed; try again later.")
                last_error = f"ElevenLabs busy ({resp.status_code})"
            if attempt + 1 < tries:
                time.sleep(2 ** attempt)
        raise ElevenLabsError(f"ElevenLabs request failed after {tries} tries: {last_error}")

    # -- account -------------------------------------------------------------------
    def subscription(self) -> dict:
        """Plan details: tier, character_count, character_limit, voice-cloning flags."""
        return self._request("GET", "/v1/user/subscription").json()

    def voices(self) -> list[dict]:
        return self._request("GET", "/v1/voices").json().get("voices", [])

    def own_voices(self) -> list[dict]:
        """Only the voices made in this account (clones), not ElevenLabs' ready-made ones."""
        return [v for v in self.voices()
                if v.get("category") in ("cloned", "professional") and v.get("is_owner") is not False]

    @staticmethod
    def trained_on(voice: dict, model: str) -> bool:
        """Professional clones only work properly on models they were trained on."""
        if voice.get("category") != "professional":
            return True
        return ((voice.get("fine_tuning") or {}).get("state") or {}).get(model) == "fine_tuned"

    def voice_exists(self, voice_id: str) -> bool:
        return any(v.get("voice_id") == voice_id for v in self.voices())

    def add_voice(self, name: str, files: list[str | os.PathLike], *,
                  description: str | None = None,
                  remove_background_noise: bool = False) -> dict:
        """Create an Instant Voice Clone (POST /v1/voices/add, multipart).

        Returns ElevenLabs' answer: voice_id, requires_verification, library_voice_match.
        """
        data = {"name": name, "remove_background_noise": "true" if remove_background_noise else "false"}
        if description:
            data["description"] = description
        # Read the bytes once, so a retry (429/5xx) sends the same audio again.
        upload = [("files", (Path(f).name, Path(f).read_bytes(), "audio/mpeg")) for f in files]
        return self._request("POST", "/v1/voices/add", data=data, files=upload).json()

    # -- Professional Voice Clone (docs checked 2026-11-30) -------------------------
    def voice(self, voice_id: str) -> dict:
        return self._request("GET", f"/v1/voices/{voice_id}").json()

    def create_pvc(self, name: str, language: str, *, description: str | None = None) -> dict:
        body = {"name": name, "language": language}
        if description:
            body["description"] = description
        return self._request("POST", "/v1/voices/pvc", once=True, json=body).json()

    def add_pvc_samples(self, voice_id: str, files: list[str | os.PathLike]) -> None:
        upload = [("files", (Path(f).name, Path(f).read_bytes(), "audio/mpeg")) for f in files]
        self._request("POST", f"/v1/voices/pvc/{voice_id}/samples", once=True, timeout=900,
                      data={"remove_background_noise": "false"}, files=upload)

    def train_pvc(self, voice_id: str, model_id: str) -> None:
        self._request("POST", f"/v1/voices/pvc/{voice_id}/train", once=True,
                      json={"model_id": model_id})

    # -- speech --------------------------------------------------------------------
    def tts(self, text: str, voice_id: str, out_path: str | os.PathLike, *,
            model_id: str = DEFAULT_MODEL, output_format: str = DEFAULT_FORMAT,
            language_code: str | None = None, voice_settings: dict | None = None,
            previous_text: str | None = None, next_text: str | None = None) -> Path:
        """Generate speech for one segment and save it. Returns the output path."""
        body: dict = {"text": text, "model_id": model_id}
        if language_code:
            body["language_code"] = language_code
        if voice_settings:
            body["voice_settings"] = voice_settings
        if previous_text:
            body["previous_text"] = previous_text
        if next_text:
            body["next_text"] = next_text
        resp = self._request("POST", f"/v1/text-to-speech/{voice_id}",
                             params={"output_format": output_format}, json=body)
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(resp.content)
        return out
