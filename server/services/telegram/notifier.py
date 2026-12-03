"""Outgoing Telegram messages (pickup OTP, pickup confirmation). Logs instead of sending when no token/chat."""
import base64
import logging
from typing import Optional

import requests

from server.core.config import settings
from server.services.telegram.templates import TelegramTemplates

logger = logging.getLogger("server.services.telegram.notifier")


class TelegramNotifier:
    def __init__(self, bot_token: Optional[str] = None):
        self._bot_token = bot_token

    @property
    def bot_token(self) -> Optional[str]:
        return self._bot_token or settings.TELEGRAM_BOT_TOKEN

    def _api(self, method: str, chat_id: Optional[int], text: str, **kwargs) -> bool:
        if not self.bot_token or not chat_id:
            logger.info("[Telegram MOCK %s] chat=%s\n%s", method, chat_id, text)
            return True
        try:
            resp = requests.post(f"https://api.telegram.org/bot{self.bot_token}/{method}", timeout=8.0, **kwargs)
        except requests.RequestException as exc:
            logger.error("Telegram %s failed: %s", method, exc)
            return False
        if resp.status_code != 200:
            logger.error("Telegram %s rejected: %s", method, resp.text)
        return resp.status_code == 200

    def send_message(self, chat_id: Optional[int], text: str) -> bool:
        return self._api("sendMessage", chat_id, text, json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"})

    def send_photo(self, chat_id: Optional[int], caption: str, photo_base64: str) -> bool:
        try:
            photo = base64.b64decode(photo_base64)
        except ValueError:
            return self.send_message(chat_id, caption)
        sent = self._api(
            "sendPhoto",
            chat_id,
            caption,
            data={"chat_id": chat_id, "caption": caption, "parse_mode": "Markdown"},
            files={"photo": ("delivery_proof.jpg", photo, "image/jpeg")},
        )
        return sent or self.send_message(chat_id, caption)

    def notify_parcel_deposited(
        self,
        chat_id: Optional[int],
        tracking_number: str,
        locker_number: int,
        otp_code: str,
        image_base64: Optional[str] = None,
    ) -> bool:
        message = TelegramTemplates.parcel_deposited(
            tracking_number=tracking_number,
            locker_number=locker_number,
            otp_code=otp_code,
            valid_hours=settings.OTP_VALID_HOURS,
        )
        if image_base64:
            return self.send_photo(chat_id, message, image_base64)
        return self.send_message(chat_id, message)

    def notify_parcel_collected(self, chat_id: Optional[int], tracking_number: str, locker_number: int) -> bool:
        return self.send_message(chat_id, TelegramTemplates.parcel_collected(tracking_number, locker_number))


notifier = TelegramNotifier()
