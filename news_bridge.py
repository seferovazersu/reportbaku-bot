"""Authenticated, opt-in private transfer of administrator-approved tips.
No Instagram actions; no sender identity in envelopes; no secrets in logs.
"""
import hashlib
import hmac
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
import uuid

PREFIX = "RBNEWS1 "
VIEWER_SOURCE = "Mənbə: izləyicidən gələn məlumat"
APPROVAL_USERNAME = "@Report_baku_approve_bot"
MAX_FILE = 20 * 1024 * 1024
MAX_TEXT = 3000


class BridgeError(Exception):
    pass


def visual_text(text, multiline=False):
    """Remove glyphs that news fonts cannot render; keep Azerbaijani text."""
    text = unicodedata.normalize("NFC", str(text or ""))
    text = re.sub(r"[0-9#*]\ufe0f?\u20e3", "", text)
    text = text.replace("₼", " manat ").replace("•", "-").replace("→", " - ")
    kept = []
    for ch in text:
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if (cat in {"So", "Sk", "Cs", "Co", "Cn", "Cf"}
                or 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF
                or cp == 0x20E3 or 0x1F000 <= cp <= 0x1FAFF):
            kept.append(" ")
        elif cat == "Cc" and ch not in "\n\t":
            kept.append(" ")
        else:
            kept.append(ch)
    lines = [" ".join(line.split()) for line in "".join(kept).splitlines()]
    return ("\n" if multiline else " ").join(line for line in lines if line).strip()


def strip_viewer_label(text):
    # Credit belongs in a separate overlay field, never the spoken script.
    return re.sub(r"(?i)\bmənbə\s*:\s*izləyicidən gələn(?: məlumat)?(?!\w)[.!]?",
                  "", str(text or "")).strip()


def bot_id(token):
    value = str(token or "").split(":", 1)[0]
    return value if value.isdigit() else ""


def _sig(token, payload):
    return hmac.new(token.encode(), payload.encode(), hashlib.sha256).hexdigest()


def transfer_id(token, admin_chat, copied_message):
    return _sig(token, f"nd-approved:{admin_chat}:{copied_message}")[:24]


def payload_for(token, admin_chat, copied, text, now=None):
    clean = visual_text(strip_viewer_label(text), multiline=True)
    if len(clean) < 40:
        raise BridgeError("Xəbərin təsdiqlənmiş mətni ən azı 40 simvol olmalıdır.")
    if len(clean) > MAX_TEXT:
        raise BridgeError("Mətn 3000 simvoldan uzundur. Qısaldıb yenidən təsdiqlə.")
    media = None
    if copied.get("photo"):
        node = max(copied["photo"], key=lambda x: x.get("file_size") or x.get("width", 0) * x.get("height", 0))
        media = {"type": "photo", "file_id": node.get("file_id")}
    elif copied.get("video"):
        node = copied["video"]
        media = {"type": "video", "file_id": node.get("file_id")}
    if media:
        size = node.get("file_size") or 0
        if size > MAX_FILE:
            raise BridgeError("Media 20 MB limitini aşır. Kiçildilmiş faylı redaksiyaya göndər.")
        if not media["file_id"]:
            raise BridgeError("Media faylının Telegram identifikatoru yoxdur.")
    return {"v": 1, "id": transfer_id(token, admin_chat, copied["message_id"]),
            "ts": int(time.time() if now is None else now), "text": clean, "media": media}


def encode(token, payload):
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    wire = PREFIX + _sig(token, body) + " " + body
    if len(wire.encode("utf-16-le")) // 2 > 4096:
        raise BridgeError("Mətn Telegram ötürmə limitini aşır. Qısaldıb yenidən təsdiqlə.")
    return wire


def decode(token, wire, now=None):
    if not isinstance(wire, str) or not wire.startswith(PREFIX) or len(wire) > 4096:
        raise BridgeError("Invalid bridge message")
    mac, sep, body = wire[len(PREFIX):].partition(" ")
    if not sep or not hmac.compare_digest(mac, _sig(token, body)):
        raise BridgeError("Invalid signature")
    try:
        p = json.loads(body)
        if (not isinstance(p, dict) or set(p) != {"v", "id", "ts", "text", "media"}
                or p["v"] != 1 or not isinstance(p["id"], str)
                or not re.fullmatch(r"[0-9a-f]{24}", p["id"])
                or not isinstance(p["ts"], int)
                or not isinstance(p["text"], str)
                or not 40 <= len(p["text"]) <= MAX_TEXT):
            raise ValueError
        current = int(time.time() if now is None else now)
        if not current - 86400 <= p["ts"] <= current + 300:
            raise ValueError
        m = p["media"]
        if m is not None:
            if (not isinstance(m, dict) or set(m) != {"type", "file_id"}
                    or m["type"] not in {"photo", "video"}
                    or not isinstance(m["file_id"], str)
                    or not re.fullmatch(r"[A-Za-z0-9_=-]{1,512}", m["file_id"])):
                raise ValueError
        return p
    except (ValueError, TypeError, KeyError):
        raise BridgeError("Invalid or expired bridge message") from None


def from_expected_bot(message, new_token, old_token):
    sender = message.get("from") or {}
    chat = message.get("chat") or {}
    new_id = bot_id(new_token)
    return bool(new_id and new_id != bot_id(old_token)
                and sender.get("is_bot") is True and str(sender.get("id")) == new_id
                and chat.get("type") == "private" and str(chat.get("id")) == new_id)


def _api_json(token, method, data):
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=json.dumps(data).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=25) as result:
            response = json.load(result)
        if response.get("ok") and isinstance(response.get("result"), dict):
            return response["result"]
    except Exception:
        pass
    raise BridgeError(f"Telegram {method} failed")


def _read_media(token, file_id):
    info = _api_json(token, "getFile", {"file_id": file_id})
    path = str(info.get("file_path") or "")
    # Resolve only a Telegram-provided relative file path, not arbitrary URLs.
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", path) or path.startswith("/") or ".." in path.split("/"):
        raise BridgeError("Invalid Telegram file path")
    if (info.get("file_size") or 0) > MAX_FILE:
        raise BridgeError("Telegram 20 MB media limit")
    try:
        url = f"https://api.telegram.org/file/bot{token}/{urllib.parse.quote(path, safe='/')}"
        with urllib.request.urlopen(url, timeout=70) as r:
            data = r.read(MAX_FILE + 1)
        if not data or len(data) > MAX_FILE:
            raise BridgeError("Telegram 20 MB media limit")
        return data
    except BridgeError:
        raise
    except Exception:
        raise BridgeError("Telegram media download failed") from None


def transfer_media(new_token, old_token, admin, media, entry_id, label="İzləyici xəbəri (təsdiqlənmiş)"):
    """Read the file with the new bot, upload only to the old bot's private
    admin chat, and return its old-bot-scoped file_id. No files on GitHub."""
    data = _read_media(new_token, media["file_id"])
    typ = media["type"]
    field, filename, mime = ("photo", "tip.jpg", "image/jpeg") if typ == "photo" else ("video", "tip.mp4", "video/mp4")
    method = "sendPhoto" if typ == "photo" else "sendVideo"
    boundary = uuid.uuid4().hex
    parts = []
    for k, value in {"chat_id": str(admin), "caption": "📎 " + label + " | " + entry_id}.items():
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{value}\r\n".encode())
    parts.extend([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n".encode(),
        data, f"\r\n--{boundary}--\r\n".encode()])
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{old_token}/{method}", data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=100) as r:
            res = json.load(r)
        message = res.get("result") or {}
        if not res.get("ok"):
            raise ValueError
        node = (message.get("photo") or [{}])[-1] if typ == "photo" else message.get("video") or {}
        fid = node.get("file_id")
        if not isinstance(fid, str) or not fid:
            raise ValueError
        return {"file_id": fid, "type": typ}
    except Exception:
        # Never leak a token, media content or a raw request/response.
        raise BridgeError("Old bot media upload failed") from None
