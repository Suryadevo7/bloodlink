"""Outbound messages: SMS one-time codes and push notifications. Providers are pluggable."""
from __future__ import annotations

import json
import logging
from typing import Protocol

from .settings import settings

log = logging.getLogger("bloodapp.notify")


class SmsSender(Protocol):
    def send_otp(self, phone: str, code: str) -> None: ...


class PushSender(Protocol):
    def send(self, token: str, title: str, body: str, data: dict) -> bool: ...


class ConsoleSms:
    """Development only: writes the code to the server log instead of sending an SMS."""
    sent: list[tuple[str, str]] = []

    def send_otp(self, phone: str, code: str) -> None:
        ConsoleSms.sent.append((phone, code))
        log.warning("DEV OTP for %s: %s", phone, code)


class Msg91Sms:
    """MSG91 OTP API (popular Indian SMS gateway). Needs MSG91_AUTH_KEY and MSG91_TEMPLATE_ID
    (a DLT-registered template, as required for SMS in India)."""

    def __init__(self):
        import os
        self.key = os.environ["MSG91_AUTH_KEY"]
        self.template = os.environ["MSG91_TEMPLATE_ID"]

    def send_otp(self, phone: str, code: str) -> None:
        import requests
        r = requests.post("https://control.msg91.com/api/v5/otp",
                          params={"template_id": self.template, "mobile": phone.lstrip("+"), "otp": code},
                          headers={"authkey": self.key}, timeout=10)
        r.raise_for_status()


class ConsolePush:
    sent: list[dict] = []

    def send(self, token: str, title: str, body: str, data: dict) -> bool:
        ConsolePush.sent.append({"token": token, "title": title, "body": body, "data": data})
        log.info("PUSH -> %s: %s | %s | %s", token[:12], title, body, json.dumps(data))
        return True


class FcmPush:
    """Firebase Cloud Messaging via firebase-admin. Needs GOOGLE_APPLICATION_CREDENTIALS
    pointing at a Firebase service-account JSON file."""

    def __init__(self):
        import firebase_admin
        from firebase_admin import messaging
        if not firebase_admin._apps:
            firebase_admin.initialize_app()
        self.messaging = messaging

    def send(self, token: str, title: str, body: str, data: dict) -> bool:
        m = self.messaging.Message(
            token=token, notification=self.messaging.Notification(title=title, body=body),
            data={k: str(v) for k, v in data.items()},
            android=self.messaging.AndroidConfig(priority="high"))
        try:
            self.messaging.send(m)
            return True
        except Exception as exc:  # invalid/expired token etc.
            log.warning("FCM send failed: %s", exc)
            return False


_sms: SmsSender | None = None
_push: PushSender | None = None


def sms() -> SmsSender:
    global _sms
    if _sms is None:
        _sms = {"console": ConsoleSms, "msg91": Msg91Sms}[settings.otp_provider]()
    return _sms


def push() -> PushSender:
    global _push
    if _push is None:
        _push = {"console": ConsolePush, "fcm": FcmPush}[settings.push_provider]()
    return _push
