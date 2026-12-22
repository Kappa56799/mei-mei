"""Tests for the dashboard, command replies, alert cards and the Fake button."""

import contextlib
import io
import json
import urllib.error
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from meimei.bot import buttons, cards, client, dashboard, menu
from meimei.models import Availability, Category, Offer, Retailer
from meimei.scan import fakes, settings

FIXTURE = Path(__file__).parent / "fixtures" / "scan_report.json"
REPORT = json.loads(FIXTURE.read_text(encoding="utf-8"))


class DashboardTests(unittest.TestCase):
    def test_amazon_and_other_stores_are_separate(self):
        text = dashboard.dashboard_embed(REPORT).description
        amazon, rest = text.split("### 🏬 Other stores")
        other, gpu = rest.split("### 🎮 GPU")
        self.assertNotIn("example.com/gpu", amazon + other)
        self.assertIn(
            "**RX 9070 XT**  ·  Other stores **€850** [Paradigit](https://example.com/gpu) ✅", gpu
        )

    def test_each_gpu_has_its_own_row_and_target(self):
        report = json.loads(json.dumps(REPORT))
        report["targets"]["rtx_5080_under_eur"] = 1300
        report["amazon_best"].append(
            {
                "watch": "RTX 5080",
                "title": "Gigabyte GeForce RTX 5080 Windforce",
                "url": "https://example.com/5080",
                "retailer": "Amazon DE",
                "cents": 119_900,
                "delivered": False,
                "estimated": False,
            }
        )
        text = dashboard.dashboard_embed(report).description
        self.assertIn("**RTX 5080**  ·  Amazon **€1,199** [DE](https://example.com/5080) ✅", text)
        self.assertIn("RTX 5080 under €1300", dashboard.scan_status(report)[1])

    def test_ram_tiers_share_a_line_per_size(self):
        def deal(watch, cents, retailer):
            return {
                "watch": watch,
                "cents": cents,
                "retailer": retailer,
                "url": "https://example.com/ram",
                "estimated": False,
            }

        text = dashboard.store_section(
            "📦 Amazon",
            [
                deal("32 GB DDR5 · Good", 43900, "Amazon DE"),
                deal("32 GB DDR5 · Mid", 29900, "Amazon IE"),
            ],
            ["32 GB DDR5 · Good", "32 GB DDR5 · Mid", "64 GB DDR5 · Good"],
            REPORT["targets"],
        )
        self.assertEqual(
            text,
            "### 📦 Amazon\n**RAM 32 GB**  🟢 **€439** [DE](https://example.com/ram)"
            "  ·  🟡 **€299** [IE](https://example.com/ram) ✅",
        )

    def test_before_the_first_scan(self):
        self.assertIn("Waiting", dashboard.dashboard_embed(None).description)

    def test_status_lists_every_target(self):
        _, targets = dashboard.scan_status(REPORT)
        self.assertEqual(
            targets,
            "RX 9070 XT under €850, RTX 5080 under €1300, RTX 5070 Ti under €1100, "
            "Ryzen 7 9850X3D under €350, Ryzen 7 9800X3D under €300, 16 GB DDR5 under €150, 32 GB DDR5 under €300",
        )

    def test_deals_reply_lists_gpu_deals(self):
        reply = dashboard.scan_reply(FIXTURE, "deals")
        self.assertIn("RX 9070 XT · €849.99 · Paradigit", reply)

    def test_status_reply_includes_targets(self):
        self.assertIn("Targets: RX 9070 XT under €850", dashboard.scan_reply(FIXTURE, "status"))


class MarkdownLinkTests(unittest.TestCase):
    def test_links_escape_brackets_and_spaces(self):
        self.assertEqual(
            dashboard.markdown_link("Shop", "https://e.com/a(b) c"),
            "[Shop](https://e.com/a%28b%29%20c)",
        )

    def test_missing_or_oversized_urls_fall_back_to_plain_text(self):
        self.assertEqual(dashboard.markdown_link("Shop", None), "Shop")
        self.assertEqual(dashboard.markdown_link("Shop", ""), "Shop")
        self.assertEqual(dashboard.markdown_link("Shop", "https://e.com/" + "a" * 300), "Shop")


class FakeListingTests(unittest.TestCase):
    def test_reads_the_link_from_an_alert(self):
        content = "**Deal · Elara**\nSome RAM\n<https://example.com/ram>"
        self.assertEqual(buttons.alert_url(content), "https://example.com/ram")
        self.assertIsNone(buttons.alert_url("no link here"))

    def test_blocking_and_undo_are_saved(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "blocked.json"
            fakes.set_fake(path, "https://example.com/a", 1, True)
            fakes.set_fake(path, "https://example.com/b", 2, True)
            fakes.set_fake(path, "https://example.com/a", 1, False)
            blocked, pending = fakes.read(path)
            self.assertEqual(blocked, {"https://example.com/b"})
            self.assertEqual(set(pending), {2})

    def test_existing_blocked_url_lists_are_migrated(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "blocked.json"
            path.write_text(json.dumps(["https://example.com/a"]))
            fakes.set_fake(path, "https://example.com/b", 2, True)
            blocked, pending = fakes.read(path)
            self.assertEqual(blocked, {"https://example.com/a", "https://example.com/b"})
            self.assertEqual(set(pending), {2})


class ButtonTests(unittest.IsolatedAsyncioTestCase):
    async def test_fake_button_blocks_the_listing(self):
        interaction = SimpleNamespace(
            type=discord.InteractionType.component,
            data={"custom_id": "fake"},
            channel_id=1,
            message=SimpleNamespace(
                id=123,
                content="",
                embeds=[SimpleNamespace(url="https://example.com/ram")],
            ),
            response=SimpleNamespace(edit_message=AsyncMock()),
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "blocked.json"
            await buttons.handle_button(interaction, 1, path, Path(directory) / "s.json")
            blocked, pending = fakes.read(path)
            self.assertEqual(blocked, {"https://example.com/ram"})
            self.assertEqual(set(pending), {123})
        view = interaction.response.edit_message.await_args.kwargs["view"]
        self.assertEqual(view.children[0].url, "https://example.com/ram")
        self.assertEqual(view.children[1].custom_id, "unfake")

    async def test_unfake_cancels_the_queued_deletion(self):
        interaction = SimpleNamespace(
            type=discord.InteractionType.component,
            data={"custom_id": "unfake"},
            channel_id=1,
            message=SimpleNamespace(
                id=123,
                content="",
                embeds=[SimpleNamespace(url="https://example.com/ram")],
            ),
            response=SimpleNamespace(edit_message=AsyncMock()),
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "blocked.json"
            fakes.set_fake(path, "https://example.com/ram", 123, True)
            await buttons.handle_button(interaction, 1, path, Path(directory) / "s.json")
            blocked, pending = fakes.read(path)
            self.assertEqual(blocked, set())
            self.assertEqual(pending, {})


class SellerButtonTests(unittest.IsolatedAsyncioTestCase):
    def interaction(self, custom_id, components):
        return SimpleNamespace(
            type=discord.InteractionType.component,
            data={"custom_id": custom_id},
            channel_id=1,
            message=SimpleNamespace(
                id=123,
                content="",
                embeds=[SimpleNamespace(url="https://www.amazon.de/dp/B0SCAM0001")],
                components=[SimpleNamespace(children=components)],
            ),
            response=SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock()),
        )

    async def test_block_seller_saves_it_and_keeps_the_fake_state(self):
        block = cards.seller_button_id(False, "A1SCAMMER", "Cheap Cards")
        card = [SimpleNamespace(custom_id="unfake"), SimpleNamespace(custom_id=block)]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            blocked_path = Path(directory) / "blocked.json"
            settings.save(path, {Retailer.SCAN}, set())
            interaction = self.interaction(block, card)
            await buttons.handle_button(interaction, 1, blocked_path, path)
            self.assertEqual(settings.blocked_sellers(path), {"A1SCAMMER": "Cheap Cards"})
            self.assertEqual(settings.read(path), ({Retailer.SCAN}, set()))
            view = interaction.response.edit_message.await_args.kwargs["view"]
            ids = [item.custom_id for item in view.children[1:]]
            self.assertEqual(ids, ["unfake", "unblock_seller:A1SCAMMER:Cheap Cards"])
            self.assertEqual(view.children[2].label, "Seller blocked · Undo")

            undo = self.interaction(ids[1], card[:1] + [SimpleNamespace(custom_id=ids[1])])
            await buttons.handle_button(undo, 1, blocked_path, path)
            self.assertEqual(settings.blocked_sellers(path), {})
            self.assertFalse(blocked_path.exists())

    def test_seller_names_cannot_break_the_card(self):
        name = "**Best** [deals](http://x) @everyone: " + "x" * 200
        custom_id = cards.seller_button_id(False, "A1SCAMMER", name)
        self.assertLessEqual(len(custom_id), 100)
        blocked, seller_id, shown = cards.read_seller_button(custom_id)
        self.assertEqual((blocked, seller_id), (False, "A1SCAMMER"))
        self.assertTrue(shown.startswith("Best dealshttp//x everyone xxx"))
        self.assertIsNone(cards.read_seller_button("fake"))


class AlertCardTests(unittest.TestCase):
    def test_amazon_cards_name_the_seller_with_a_block_button(self):
        offer = Offer(
            id="B0SCAM0001",
            title="Radeon RX 9070 XT",
            url="https://www.amazon.de/dp/B0SCAM0001",
            price=70_000,
            stock=Availability.IN_STOCK,
            retailer=Retailer.AMAZON_DE,
        )
        seller = SimpleNamespace(id="A1SCAMMER", name="Cheap_Cards")
        message = cards.payload(offer, 70_000, False, 85_000, seller=seller)
        self.assertIn("\nSold by **CheapCards**", message["embeds"][0]["description"])
        button = message["components"][0]["components"][2]
        self.assertEqual(
            (button["label"], button["custom_id"]),
            ("Block seller", "block_seller:A1SCAMMER:CheapCards"),
        )
        plain = cards.payload(offer, 70_000, False, 85_000)
        self.assertNotIn("Sold by", plain["embeds"][0]["description"])
        self.assertEqual(len(plain["components"][0]["components"]), 2)

    def test_cards_show_the_price_basis_link_and_disable_mentions(self):
        offer = Offer(
            id="1",
            title="Test DDR5 @everyone",
            url="https://www.amazon.co.uk/dp/B0DSWJL78F",
            price=19999,
            stock=Availability.IN_STOCK,
            retailer=Retailer.AMAZON_UK,
            ram_gb=16,
        )
        message = cards.payload(offer, 23499, False, 30000)
        card = message["embeds"][0]
        self.assertEqual(card["title"], "🎮 RX 9070 XT · ≈€234.99")
        offer.title = "Gigabyte GeForce RTX 5080 Gaming OC"
        rtx = cards.payload(offer, 119_900, False, 130_000)["embeds"][0]
        self.assertTrue(rtx["title"].startswith("🎮 RTX 5080 · "))
        offer.title = "PNY GeForce RTX™ 5070Ti 16GB OC Triple Fan"
        ti = cards.payload(offer, 105_000, False, 110_000)["embeds"][0]
        self.assertTrue(ti["title"].startswith("🎮 RTX 5070 Ti · "))
        self.assertEqual(card["url"], offer.url)
        self.assertIn("**Amazon UK** · check delivery at checkout", card["description"])
        self.assertTrue(card["description"].endswith("€65.01 under your €300.00 target"))
        self.assertEqual(message["allowed_mentions"]["parse"], [])
        link, fake = message["components"][0]["components"]
        self.assertEqual(link["url"], offer.url)
        self.assertEqual(fake["custom_id"], "fake")

        offer.title, offer.retailer = "Test DDR5 6000MHz CL30", Retailer.ELARA
        card = cards.payload(offer, 23499, True, None)["embeds"][0]
        self.assertEqual(card["title"], "🟢 16 GB Good RAM · €234.99")
        self.assertTrue(card["description"].endswith("**Elara** · delivered"))

    def test_short_rate_limits_retry_and_long_ones_wait_for_the_next_scan(self):
        self.assertEqual(cards.retry_delay(b'{"retry_after":0.5}'), 0.5)
        self.assertIsNone(cards.retry_delay(b'{"retry_after":120}'))
        self.assertIsNone(cards.retry_delay(b'{"retry_after":-1}'))


class FakeOpener:
    """Replays HTTP statuses in order instead of calling Discord."""

    def __init__(self, *statuses, retry_after=0):
        self.statuses = list(statuses)
        self.retry_after = retry_after
        self.methods = []

    def open(self, request, timeout):
        self.methods.append(request.get_method())
        status = self.statuses.pop(0)
        if status < 300:
            return contextlib.nullcontext(SimpleNamespace(status=status))
        body = io.BytesIO(json.dumps({"retry_after": self.retry_after}).encode())
        raise urllib.error.HTTPError(request.full_url, status, "", {}, body)


class PosterTests(unittest.TestCase):
    def poster(self, opener):
        poster = cards.Poster("token", 1)
        poster._opener = opener
        return poster

    def offer(self):
        return Offer("1", "Radeon RX 9070 XT", "https://e.com", 100, Availability.IN_STOCK)

    def test_alerts_retry_once_after_a_short_rate_limit(self):
        opener = FakeOpener(429, 200)
        self.poster(opener).notify(self.offer(), 100, False, None)
        self.assertEqual(opener.methods, ["POST", "POST"])

    def test_long_rate_limits_and_errors_are_reported(self):
        with self.assertRaisesRegex(RuntimeError, "rate limit"):
            self.poster(FakeOpener(429, retry_after=60)).notify(self.offer(), 100, False, None)
        with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            self.poster(FakeOpener(403)).notify(self.offer(), 100, False, None)

    def test_deleting_a_message_that_is_already_gone_is_fine(self):
        opener = FakeOpener(429, 404)
        self.poster(opener).delete_message(5)
        self.assertEqual(opener.methods, ["DELETE", "DELETE"])
        with self.assertRaisesRegex(RuntimeError, "rate limit"):
            self.poster(FakeOpener(429, 429)).delete_message(5)
        with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
            self.poster(FakeOpener(500)).delete_message(5)


class BlockSellerCommandTests(unittest.TestCase):
    def test_typed_sellers_are_saved_and_confirmed(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            reply = client.block_seller(path, "Realphone")
            self.assertIn("Blocked **Realphone**", reply)
            self.assertIn("seller name, ignoring case", reply)
            reply = client.block_seller(path, "https://www.amazon.fr/sp?seller=A9B1VBHEHY161")
            self.assertIn("matched by the seller ID", reply)
            self.assertEqual(
                settings.blocked_sellers(path),
                {"name:realphone": "Realphone", "A9B1VBHEHY161": "A9B1VBHEHY161"},
            )
            self.assertIn("Couldn’t block that", client.block_seller(path, "***"))
            labels = [
                o.label
                for o in menu.menu_view(set(), set(), settings.blocked_sellers(path))
                .children[2]
                .options
            ]
            self.assertEqual(labels, ["A9B1VBHEHY161", "Realphone (by name)"])

    def test_the_command_is_registered_with_its_option(self):
        self.assertEqual(client._OPTIONS["block-seller"][0]["name"], "seller")
        self.assertIn("block-seller", client.COMMANDS)


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_discord_client_can_be_created(self):
        created = client.create_client("token", 1)
        self.assertEqual(created.intents, discord.Intents.none())
        await created.close()


class ScanSettingsMenuTests(unittest.IsolatedAsyncioTestCase):
    def interaction(self, menu_id, values, channel_id=1):
        return SimpleNamespace(
            type=discord.InteractionType.component,
            data={"custom_id": menu_id, "values": values},
            channel_id=channel_id,
            response=SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock()),
        )

    async def test_unticking_a_store_turns_it_off(self):
        ticked = [retailer.key for retailer in Retailer if retailer is not Retailer.SCAN]
        interaction = self.interaction(menu.STORES, ticked)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            await menu.handle_menu(interaction, 1, path)
            self.assertEqual(settings.read(path), ({Retailer.SCAN}, set()))
            await menu.handle_menu(
                self.interaction(menu.PARTS, ["RAM", "GPU", "CPU", "RTX_5070_TI"]), 1, path
            )
            self.assertEqual(settings.read(path), ({Retailer.SCAN}, {Category.RTX_5080}))
            await menu.handle_menu(self.interaction(menu.STORES, ticked, channel_id=2), 1, path)
        edited = interaction.response.edit_message.await_args.kwargs
        self.assertIn("Not scanning: Scan UK", edited["content"])
        stores = edited["view"].children[0]
        self.assertEqual(
            [o.default for o in stores.options], [r is not Retailer.SCAN for r in Retailer]
        )

    async def test_unticking_a_blocked_seller_unblocks_it(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            sellers = {"A1SCAMMER": "Cheap Cards", "A2OTHER": "Other"}
            settings.save_blocked_sellers(path, sellers)
            view = menu.menu_view(set(), set(), sellers)
            self.assertEqual([o.label for o in view.children[2].options], ["Cheap Cards", "Other"])
            interaction = self.interaction(menu.SELLERS, ["A2OTHER"])
            await menu.handle_menu(interaction, 1, path)
            self.assertEqual(settings.blocked_sellers(path), {"A2OTHER": "Other"})
        self.assertIn(
            "Blocked Amazon sellers: 1",
            interaction.response.edit_message.await_args.kwargs["content"],
        )
        self.assertEqual(len(menu.menu_view(set(), set(), {}).children), 2)

    def test_the_dashboard_says_what_is_paused(self):
        report = {**REPORT, "paused": ["Scan UK", "RTX 5080"]}
        self.assertIn(
            "⏸️ Not scanning: Scan UK, RTX 5080", dashboard.dashboard_embed(report).description
        )
        self.assertNotIn("Not scanning", dashboard.dashboard_embed(REPORT).description)
        report = {**REPORT, "blocked_sellers": 2}
        self.assertIn(
            "🚫 Hiding 2 blocked Amazon sellers", dashboard.dashboard_embed(report).description
        )


if __name__ == "__main__":
    unittest.main()
