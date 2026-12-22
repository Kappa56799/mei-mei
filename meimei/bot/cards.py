"""Posting alert cards to Discord."""

import json
import re
import time
import urllib.error
import urllib.request

from ..models import Category, RamTier, gpu_category

_USER_AGENT = "DiscordBot (https://github.com/discord/discord-api-docs, ram-gpu-watch/0.1)"
_RATE_LIMITED = "Discord rate limit reached. Remaining alerts will retry on the next check"
_ERRORS = {
    401: "Discord rejected the bot token (HTTP 401)",
    403: "Discord bot needs View Channel, Send Messages and Embed Links permissions (HTTP 403)",
    404: "Discord alert channel was not found or the bot cannot view it (HTTP 404)",
    429: _RATE_LIMITED,
}


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    # Following a redirect would send the bot token somewhere else.
    def redirect_request(self, *args, **kwargs):
        return None


_NOT_IN_NAMES = re.compile(r"[\\*_~`|<>\[\]()#@:]")


def seller_name(name):
    """A seller name that is safe to show in Discord and to put in a button ID."""
    return " ".join(_NOT_IN_NAMES.sub("", name).split())[:60]


def seller_button_id(blocked, seller_id, name):
    """The ID of a card's seller button. `blocked` means the button undoes a block."""
    return f"{'unblock_seller' if blocked else 'block_seller'}:{seller_id}:{seller_name(name)}"


def read_seller_button(custom_id):
    """(blocked, seller ID, name) from a seller button ID, or None for other buttons."""
    action, _, rest = (custom_id or "").partition(":")
    seller_id, _, name = rest.partition(":")
    if action not in ("block_seller", "unblock_seller") or not seller_id:
        return None
    return action == "unblock_seller", seller_id, name or seller_id


def money(cents):
    return f"€{cents // 100}.{cents % 100:02d}"


def payload(offer, cents, delivered, target, restock=False, seller=None):
    price = ("≈" if offer.retailer.currency == "£" else "") + money(cents)
    basis = "delivered" if delivered else "check delivery at checkout"
    tier = RamTier.from_title(offer.title) if offer.ram_gb is not None else None
    if offer.cpu_model is not None:
        name, color = f"🧠 Ryzen 7 {offer.cpu_model}", 0x8E44AD
    elif tier is RamTier.GOOD:
        name, color = f"🟢 {offer.ram_gb} GB Good RAM", 0x2ECC71
    elif tier is RamTier.MID:
        name, color = f"🟡 {offer.ram_gb} GB Mid RAM", 0xF1C40F
    elif (card := gpu_category(offer.title)) in (Category.RTX_5080, Category.RTX_5070_TI):
        name, color = f"🎮 {card.label}", 0x76B900
    else:
        name, color = "🎮 RX 9070 XT", 0x3273D5
    if restock:
        name = f"🔔 {name.split(' ', 1)[1]} back in stock"
    title = " ".join(offer.title.split())[:120]
    description = f"{title}\n**{offer.retailer.label}** · {basis}"
    if seller is not None:
        description += f"\nSold by **{seller_name(seller.name) or seller.id}**"
    if target is not None and target > cents:
        description += f"\n{money(target - cents)} under your {money(target)} target"
    buttons = []
    # Discord rejects link buttons with longer URLs. The card title still links.
    if len(offer.url) <= 512:
        buttons.append({"type": 2, "style": 5, "label": "Open listing", "url": offer.url})
    buttons.append({"type": 2, "style": 4, "label": "Fake", "custom_id": "fake"})
    if seller is not None:
        custom_id = seller_button_id(False, seller.id, seller.name)
        buttons.append({"type": 2, "style": 2, "label": "Block seller", "custom_id": custom_id})
    return {
        "embeds": [
            {
                "title": f"{name} · {price}",
                "url": offer.url,
                "description": description,
                "color": color,
            }
        ],
        "components": [{"type": 1, "components": buttons}],
        "allowed_mentions": {"parse": []},
    }


def retry_delay(body):
    """Seconds to wait after a rate limit, if it's short enough to be worth it."""
    try:
        seconds = float(json.loads(body)["retry_after"])
    except (ValueError, KeyError, TypeError):
        return None
    return seconds if 0 <= seconds <= 15 else None


class Poster:
    def __init__(self, token, channel_id):
        self.channel_id = channel_id
        self._token = token
        self._opener = urllib.request.build_opener(_NoRedirects)

    def _send(self, method, path, body=None):
        """Sends a request, retrying once after a short rate limit. Returns the status."""
        headers = {"Authorization": f"Bot {self._token}", "User-Agent": _USER_AGENT}
        if body is not None:
            headers["Content-Type"] = "application/json"
        url = f"https://discord.com/api/v10/channels/{self.channel_id}/messages{path}"
        request = urllib.request.Request(url, body, headers, method=method)
        for attempt in range(2):
            try:
                with self._opener.open(request, timeout=10) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                status, reply = error.code, error.read()
            except OSError:
                raise RuntimeError("could not reach the Discord API") from None
            wait = retry_delay(reply) if status == 429 and attempt == 0 else None
            if wait is None:
                return status
            time.sleep(wait)
        return status

    def notify(self, offer, cents, delivered, target, restock=False, seller=None):
        body = json.dumps(payload(offer, cents, delivered, target, restock, seller)).encode()
        status = self._send("POST", "", body)
        if not 200 <= status < 300:
            raise RuntimeError(
                _ERRORS.get(status, f"Discord create-message request failed (HTTP {status})")
            )

    def delete_message(self, message_id):
        status = self._send("DELETE", f"/{message_id}")
        if status == 429:
            raise RuntimeError(_RATE_LIMITED)
        # 404 means the message is already gone.
        if status != 404 and not 200 <= status < 300:
            raise RuntimeError(f"Discord delete-message request failed (HTTP {status})")
