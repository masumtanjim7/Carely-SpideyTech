import time

import jwt
from django.conf import settings


def generate_livekit_access_token(
    room_name: str, identity: str, participant_name: str
) -> dict:
    livekit_url = (getattr(settings, "LIVEKIT_URL", "") or "").strip()
    api_key = (getattr(settings, "LIVEKIT_API_KEY", "") or "").strip()
    api_secret = (getattr(settings, "LIVEKIT_API_SECRET", "") or "").strip()

    if livekit_url and api_key and api_secret:
        now = int(time.time())
        payload = {
            "iss": api_key,
            "sub": str(identity),
            "name": participant_name,
            "nbf": now,
            "exp": now + 7200,
            "video": {
                "roomJoin": True,
                "room": room_name,
                "canPublish": True,
                "canSubscribe": True,
            },
        }
        token = jwt.encode(payload, api_secret, algorithm="HS256")
        if isinstance(token, bytes):
            token = token.decode("utf-8")

        return {
            "mode": "live",
            "livekit_url": livekit_url,
            "room_name": room_name,
            "token": token,
            "fallback_message": "",
        }

    return {
        "mode": "mock",
        "livekit_url": None,
        "room_name": room_name,
        "token": None,
        "fallback_message": (
            "LiveKit keys not configured. Use mock call preview or Carely support callback."
        ),
    }
