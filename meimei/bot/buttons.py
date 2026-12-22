"""The Fake and Block seller buttons on alert cards."""

import sys

import discord

from ..scan import fakes, settings
from .cards import read_seller_button, seller_button_id


def alert_url(content):
    """The listing URL on the last line of an alert message."""
    last = content.rsplit("\n", 1)[-1]
    if last.startswith("<http") and last.endswith(">"):
        return last[1:-1]
    return None


def card_state(message):
    """Whether a card is marked fake, and its seller button as (blocked, ID, name), if any."""
    faked, seller = False, None
    for row in getattr(message, "components", None) or []:
        for item in getattr(row, "children", []):
            custom_id = getattr(item, "custom_id", None)
            faked = faked or custom_id == "unfake"
            seller = seller or read_seller_button(custom_id)
    return faked, seller


def card_view(url, faked, seller=None):
    view = discord.ui.View(timeout=None)
    if url and len(url) <= 512:
        view.add_item(discord.ui.Button(label="Open listing", url=url))
    if faked:
        button = discord.ui.Button(
            label="Marked fake · Undo", custom_id="unfake", style=discord.ButtonStyle.secondary
        )
    else:
        button = discord.ui.Button(label="Fake", custom_id="fake", style=discord.ButtonStyle.danger)
    view.add_item(button)
    if seller is not None:
        blocked, seller_id, name = seller
        view.add_item(
            discord.ui.Button(
                label="Seller blocked · Undo" if blocked else "Block seller",
                custom_id=seller_button_id(blocked, seller_id, name),
                style=discord.ButtonStyle.secondary,
            )
        )
    return view


async def handle_button(interaction, channel_id, path, settings_path):
    """Fake a listing or block its seller, or undo either. Other interactions are ignored."""
    if interaction.type != discord.InteractionType.component:
        return
    action = interaction.data.get("custom_id")
    pressed_seller = read_seller_button(action)
    if action not in ("fake", "unfake") and pressed_seller is None:
        return
    if interaction.channel_id != channel_id:
        return
    message = interaction.message
    # Alerts posted before the card layout keep their link in the text.
    url = message.embeds[0].url if message.embeds else alert_url(message.content)
    faked, seller = card_state(message)
    try:
        if pressed_seller is None:
            if url is None:
                raise ValueError("the alert has no listing link")
            faked = action == "fake"
            fakes.set_fake(path, url, message.id, faked)
        else:
            was_blocked, seller_id, name = pressed_seller
            blocked = settings.blocked_sellers(settings_path)
            if was_blocked:
                blocked.pop(seller_id, None)
            else:
                blocked[seller_id] = name
            settings.save_blocked_sellers(settings_path, blocked)
            seller = (not was_blocked, seller_id, name)
    except (OSError, ValueError, TypeError) as error:
        print(f"Could not save that button press: {error}", file=sys.stderr, flush=True)
        await interaction.response.send_message(
            "Couldn’t save that. Check the bot log.", ephemeral=True
        )
        return
    await interaction.response.edit_message(view=card_view(url, faked, seller))
