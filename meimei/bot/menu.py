"""The /scan-settings menu, for turning stores and parts on and off."""

import sys

import discord

from ..models import Category, Retailer
from ..scan import settings

STORES, PARTS, SELLERS = "scan_stores", "scan_parts", "blocked_sellers"
# Discord shows at most 25 options in a menu.
_MAX_OPTIONS = 25


def _shown_sellers(sellers):
    return sorted(sellers.items(), key=lambda item: (item[1].lower(), item[0]))[:_MAX_OPTIONS]


def menu_text(stores, parts, sellers=None):
    paused = settings.paused_labels(stores, parts)
    status = "Not scanning: " + ", ".join(paused) if paused else "Scanning everything."
    text = f"**What Mei Mei scans.** Ticked items are scanned from the next scan.\n{status}"
    if sellers:
        text += f"\nBlocked Amazon sellers: {len(sellers)}. Untick one to unblock it."
    return text


def menu_view(stores, parts, sellers=None):
    view = discord.ui.View(timeout=600)
    view.add_item(
        discord.ui.Select(
            custom_id=STORES,
            placeholder="Stores",
            min_values=0,
            max_values=len(Retailer),
            options=[
                discord.SelectOption(label=r.label, value=r.key, default=r not in stores)
                for r in Retailer
            ],
        )
    )
    view.add_item(
        discord.ui.Select(
            custom_id=PARTS,
            placeholder="Parts",
            min_values=0,
            max_values=len(Category),
            options=[
                discord.SelectOption(label=c.label, value=c.name, default=c not in parts)
                for c in Category
            ],
        )
    )
    shown = _shown_sellers(sellers or {})
    if shown:
        view.add_item(
            discord.ui.Select(
                custom_id=SELLERS,
                placeholder="Blocked Amazon sellers",
                min_values=0,
                max_values=len(shown),
                options=[
                    discord.SelectOption(
                        label=(f"{name} (by name)" if key.startswith("name:") else name)[:100],
                        value=key,
                        default=True,
                    )
                    for key, name in shown
                ],
            )
        )
    return view


async def handle_menu(interaction, channel_id, path):
    """Saves a change made in the menu. Other interactions are ignored."""
    if interaction.type != discord.InteractionType.component:
        return
    menu = interaction.data.get("custom_id")
    if menu not in (STORES, PARTS, SELLERS) or interaction.channel_id != channel_id:
        return
    ticked = set(interaction.data.get("values", []))
    try:
        stores, parts = settings.read(path)
        sellers = settings.blocked_sellers(path)
        if menu == SELLERS:
            for key, _ in _shown_sellers(sellers):
                if key not in ticked:
                    del sellers[key]
            settings.save_blocked_sellers(path, sellers)
        else:
            if menu == STORES:
                stores = {retailer for retailer in Retailer if retailer.key not in ticked}
            else:
                parts = {category for category in Category if category.name not in ticked}
            settings.save(path, stores, parts)
    except (OSError, ValueError) as error:
        print(f"Could not save scan settings: {error}", file=sys.stderr, flush=True)
        await interaction.response.send_message(
            "Couldn’t save that. Check the bot log.", ephemeral=True
        )
        return
    await interaction.response.edit_message(
        content=menu_text(stores, parts, sellers), view=menu_view(stores, parts, sellers)
    )
