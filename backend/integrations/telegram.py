from __future__ import annotations
import asyncio, logging, re
import httpx

from backend.config import cfg

log = logging.getLogger("jarvis.telegram")

_TOKEN_RE = re.compile(r"/bot[0-9]+:[A-Za-z0-9_-]+")


class _RedactTokenFilter(logging.Filter):
    def filter(self, record):
        if hasattr(record, "msg") and isinstance(record.msg, str):
            record.msg = _TOKEN_RE.sub("/bot<REDACTED>", record.msg)
        if hasattr(record, "args") and record.args:
            record.args = tuple(
                _TOKEN_RE.sub("/bot<REDACTED>", str(a)) if isinstance(a, str) else a
                for a in record.args
            )
        return True


class _SuppressTelegramURLFilter(logging.Filter):
    """Suppress httpx log lines that contain Telegram bot URLs."""
    def filter(self, record):
        msg = record.getMessage()
        if "api.telegram.org/bot" in msg:
            return False
        return True


for _logger_name in ("httpx", "httpcore"):
    _lg = logging.getLogger(_logger_name)
    _lg.addFilter(_RedactTokenFilter())
    _lg.addFilter(_SuppressTelegramURLFilter())


def _make_redacted_client(**kwargs) -> httpx.AsyncClient:
    """Create an httpx client with event hooks that redact tokens from log messages."""
    original_kwargs = dict(kwargs)

    async def _log_request(request: httpx.Request):
        url = str(request.url)
        redacted = _TOKEN_RE.sub("/bot<REDACTED>", url)
        log.debug(f"Telegram request: {request.method} {redacted}")

    async def _log_response(response: httpx.Response):
        url = str(response.request.url)
        redacted = _TOKEN_RE.sub("/bot<REDACTED>", url)
        log.debug(f"Telegram response: {redacted} {response.status_code}")

    return httpx.AsyncClient(
        event_hooks={"request": [_log_request], "response": [_log_response]},
        **original_kwargs,
    )


class TelegramBot:
    def __init__(self):
        self.token = cfg.telegram_bot_token
        self.chat_id = cfg.telegram_chat_id
        self._offset = 0
        self._running = False
        self._on_message = None

    @property
    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    async def send(self, text: str, parse_mode: str = "HTML") -> bool:
        if not self.configured:
            return False
        try:
            async with _make_redacted_client(timeout=10) as c:
                r = await c.post(f"{self.base_url}/sendMessage", json={
                    "chat_id": self.chat_id,
                    "text": text[:4096],
                    "parse_mode": parse_mode,
                })
                return r.status_code == 200
        except Exception as e:
            log.error(f"Telegram send failed: {_TOKEN_RE.sub('/bot<REDACTED>', str(e))}")
            return False

    async def send_alert(self, title: str, message: str):
        text = f"🤖 <b>JARVIS — {title}</b>\n\n{message}"
        return await self.send(text)

    async def poll(self, on_message):
        if not self.configured:
            log.info("Telegram not configured, skipping poll")
            return
        self._on_message = on_message
        self._running = True
        log.info("Telegram polling started")
        while self._running:
            try:
                async with _make_redacted_client(timeout=30) as c:
                    r = await c.get(f"{self.base_url}/getUpdates", params={
                        "offset": self._offset, "timeout": 20,
                    })
                    if r.status_code == 200:
                        data = r.json()
                        for update in data.get("result", []):
                            self._offset = update["update_id"] + 1
                            msg = update.get("message", {})
                            text = msg.get("text", "")
                            chat_id = str(msg.get("chat", {}).get("id", ""))
                            if not text or not chat_id:
                                continue
                            if chat_id != self.chat_id:
                                log.warning(f"Telegram: rejected message from unauthorized chat_id={chat_id}")
                                continue
                            if self._on_message:
                                await self._on_message(text, chat_id)
            except Exception as e:
                log.error(f"Telegram poll error: {_TOKEN_RE.sub('/bot<REDACTED>', str(e))}")
                await asyncio.sleep(5)

    def stop(self):
        self._running = False


telegram = TelegramBot()
