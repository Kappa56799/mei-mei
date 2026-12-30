"""Store page parsing and listing classification."""

import unittest
from unittest.mock import patch

from meimei.models import Availability, Category, RamTier, Retailer, gpu_category
from meimei.stores import amazon, fetch, fx, paradigit, retailers
from meimei.stores.fetch import page_url

RAM, GPU = Category.RAM, Category.GPU


class ModelTests(unittest.TestCase):
    def test_ram_capacity_uses_kit_totals_and_leaves_ambiguous_sizes_unclassified(self):
        for title, specs, size in [
            ("DDR5 8GB module", "", 8),
            ("DDR5 16 GB DIMM", "", 16),
            ("DDR5 2×16 GB kit", "", 32),
            ("DDR5 DIMM 32GB", "2 x 32 GB", 64),
            ("DDR5 24GB 6000MHz CL36", "", 24),
            ("DDR5 48GB (2x24GB) 6000MHz CL30", "", 48),
            ("DDR5 96GB Kit 2 x 48GB 6400MT/s CL32", "", 96),
            ("DDR5 16 GB / 32 GB", "", None),
            ("DDR5 6000 MT/s", "", None),
        ]:
            self.assertEqual(RAM.ram_capacity(title, specs), size, title)

    def test_ram_tiers_come_from_speed_and_latency_in_the_title(self):
        expected = {
            RamTier.GOOD: [
                "DDR5 64GB 6000MHz CL30",
                "Vengeance DDR5 6000MHz C30-36-36-76",
                "FURY Beast 6400MT/s DDR5 CL32",
                "DDR5-6000 CL36 kit",
                "DDR5 64GB PC 6000 CL30",
                "DDR5 (PC5-48000) CL30",
                # Titles where the latency is only in the part number.
                "Corsair Vengeance Grey (2x16GB) 6000MTs CMK32GX5M2E6000Z36",
                "Corsair Vengeance RGB White (2x16GB) 6000MT/s CMH32GX5M2B6000C30W",
                "G.Skill Trident Z5 Silver (2x16GB) 6400MT/s F5-6400J3239G16GX2-TR5S",
            ],
            RamTier.MID: [
                "DDR5 6000MHz CL40",
                "DDR5 5600MHz CL36",
                "DDR5 5600 MHz C40",
                "Kingston Fury Beast RGB (1x16GB) 6000MTs KF560C40BBA-16",
                "Corsair Vengeance Black (2x32GB) 6000MT/s CMK64GX5M2D6000C40",
            ],
            None: [
                "DDR5 4800MHz CL40",
                "DDR5 5200MHz CL40",
                "DDR5 5600MHz CL46",
                "DDR5 6000MHz",
                "DDR5 CL30",
                "Samsung Green (1x8GB) 5600MT/s M323R1GB4DB0-CWMOL",
            ],
        }
        for tier, titles in expected.items():
            for title in titles:
                self.assertEqual(RamTier.from_title(title), tier, title)

    def test_gpu_titles_belong_to_one_card(self):
        rtx, ti = Category.RTX_5080, Category.RTX_5070_TI
        for title, card in (
            ("MSI GeForce RTX 5080 16G Ventus 3X OC", rtx),
            ("ASUS TUF RTX5080 16GB", rtx),
            ("PNY GeForce RTX™ 5080 16GB Triple Fan", rtx),
            ("MSI GeForce RTX 5070 Ti 16G Ventus 3X OC", ti),
            ("PNY GeForce RTX™ 5070Ti 16GB OC Triple Fan", ti),
        ):
            self.assertEqual([c for c in Category if c.is_gpu and c.matches(title)], [card], title)
            self.assertIs(gpu_category(title), card)
        self.assertIsNone(gpu_category("MSI GeForce RTX 5070 12G Gaming Trio OC"))
        self.assertIsNone(gpu_category("ASUS ROG Strix Gaming Laptop, RTX 5070 Ti, 32GB"))
        for title in (
            "MSI GeForce RTX 5070 Ti 16G",
            "ASUS ROG Strix G18 Gaming Laptop, RTX 5080, 32GB",
            "Radeon RX 9070 XT 16G",
        ):
            self.assertFalse(rtx.matches(title), title)
        self.assertIs(gpu_category("Sapphire Pulse Radeon RX 9070 XT"), GPU)

    def test_kits_written_without_gb_have_a_size(self):
        title = "Silicon power Xpower Zenith RGB Black (2x16) 6000MT/s SP032GXLWU60FFDF"
        self.assertEqual(RAM.ram_capacity(title), 32)

    def test_amazon_searches_ram_generally_and_by_capacity(self):
        queries = ["DDR5+RAM"] + [f"{size}GB+DDR5+RAM" for size in (8, 16, 24, 32, 48, 64, 96)]
        self.assertEqual(
            [page_url(Retailer.AMAZON_DE, RAM, page) for page in range(1, 25)],
            [
                f"https://www.amazon.de/s?k={query}&i=computers{more}"
                for query in queries
                for more in ("", "&page=2", "&page=3")
            ],
        )
        self.assertEqual(
            [page_url(Retailer.AMAZON_UK, GPU, page) for page in (1, 2, 3)],
            [
                "https://www.amazon.co.uk/s?k=Radeon+RX+9070+XT&i=computers",
                "https://www.amazon.co.uk/s?k=Radeon+RX+9070+XT&i=computers&page=2",
                "https://www.amazon.co.uk/s?k=Radeon+RX+9070+XT&i=computers&page=3",
            ],
        )
        self.assertEqual(
            [page_url(Retailer.AMAZON_IE, Category.CPU, page) for page in (1, 2)],
            [
                "https://www.amazon.ie/s?k=Ryzen+7+9850X3D&i=computers",
                "https://www.amazon.ie/s?k=Ryzen+7+9800X3D&i=computers",
            ],
        )

    def test_cpu_uses_each_existing_store_catalog(self):
        expected = {
            Retailer.PARADIGIT: "https://www.paradigit.ie/components/processors/page/2",
            Retailer.MEMORYC: (
                "https://www.memoryc.ie/computer-components/processors/desktop-processors/"
                "c-163/amd/b-289/p-2?fc=IE"
            ),
            Retailer.CASEKING: "https://www.caseking.de/en/pc-components?q=ryzen+7+x3d&page=2",
            Retailer.ELARA: "https://www.elara.ie/computer-parts/cpu-and-processors/processors/f/ryzen-7?page=2",
            Retailer.OVERCLOCKERS: "https://www.overclockers.co.uk/pc-components/processors?page=2",
            Retailer.SCAN: "https://www.scan.co.uk/shop/computer-hardware/cpu-amd-desktop/all",
        }
        for retailer, url in expected.items():
            self.assertEqual(page_url(retailer, Category.CPU, 2), url)

    def test_exchange_rate_converts_in_the_correct_direction_and_rounds(self):
        xml = (
            "<Cube><Cube time='2026-12-09'><Cube currency='USD' rate='1.125'/>"
            "<Cube currency='GBP' rate='0.8'/></Cube></Cube>"
        )
        rate = fx.parse(xml)
        self.assertEqual(rate.to_eur(10000), 12500)
        self.assertEqual(rate.to_eur(9999), 12499)
        self.assertEqual(rate.to_eur(2), 3)
        with self.assertRaises(ValueError):
            fx.parse(xml.replace("0.8", "0.00000"))


class ParadigitTests(unittest.TestCase):
    def test_reads_gross_prices_and_filters_products(self):
        html = """
          <h3><a href="/radeon/80068211/product">Gigabyte Radeon RX 9070 XT GAMING OC</a></h3>
          <div>Expected delivery: 4 - 5 working days</div>
          <div>1,070.<sup>99</sup></div><small>870.72 excl. VAT</small>
          <a href="/patriot/80068223/product"><h3>Patriot Viper &amp; Venom 32GB</h3></a>
          <div>Expected in 1 day</div><li>DDR5</li>
          <s>599.-</s><strong>556.<sup>-</sup></strong><small>452.03 excl. VAT</small>
          <h3><a href="/gre/21973836/product">RX 9070 GRE</a></h3>
          <div>730.99</div><small>594.30 excl. VAT</small>
          <h3><a href="/aegis/21063539/product">G.Skill Aegis DDR4</a></h3>
          <div>385.-</div><small>313.01 excl. VAT</small>"""
        (gpu,) = paradigit.parse_page(html, GPU)
        self.assertEqual(gpu.delivered, 108_094)
        self.assertEqual(gpu.stock, Availability.IN_STOCK)
        self.assertIsNone(gpu.ram_gb)
        (ram,) = paradigit.parse_page(html, RAM)
        self.assertEqual(ram.title, "Patriot Viper & Venom 32GB")
        self.assertEqual(ram.delivered, 56_595)
        self.assertEqual(ram.stock, Availability.INCOMING)
        self.assertEqual(ram.ram_gb, 32)

    def test_rejects_a_blocked_page(self):
        with self.assertRaises(ValueError):
            paradigit.parse_page("<h1>Access denied</h1>", GPU)


class AmazonTests(unittest.TestCase):
    def test_prices_use_the_store_currency_and_skip_reference_prices(self):
        for shop, price, old_price in [
            (Retailer.AMAZON_IE, "€1,079.99", "€1,200.99"),
            (Retailer.AMAZON_DE, "1.079,99 €", "1.200,99 €"),
            (Retailer.AMAZON_ES, "1.079,99 €", "1.200,99 €"),
            (Retailer.AMAZON_FR, "1 079,99 €", "1 200,99 €"),
            (Retailer.AMAZON_UK, "£1,079.99", "£1,200.99"),
        ]:
            html = f"""
                <div data-asin="B0DSWJL78F" data-component-type="s-search-result">
                    <a href="/dp/B0DSWJL78F"><h2><span>Gigabyte Radeon RX9070 XT Gaming OC 16G</span></h2></a>
                    <span class="a-price a-text-price"><span class="a-offscreen">{old_price}</span></span>
                    <span class="a-price"><span class="a-offscreen">{price}</span></span>
                </div>
                <div data-component-type="s-search-result" data-asin="B0FFGAM1NG">
                    <h2>Gaming PC with Radeon RX 9070 XT</h2>
                    <span class="a-price"><span class="a-offscreen">{price}</span></span>
                </div>
                <div data-component-type="s-search-result" data-asin="B0NOXT9070">
                    <h2>Radeon RX 9070 16G</h2>
                    <span class="a-price"><span class="a-offscreen">{price}</span></span>
                </div>"""
            (offer,) = amazon.parse_page(html, shop, GPU)
            self.assertEqual(offer.price, 107999)
            self.assertEqual(offer.stock, Availability.IN_STOCK)
            self.assertIsNone(offer.delivered)
            self.assertEqual(offer.url, f"{shop.base}/dp/B0DSWJL78F")

    def test_a_brand_in_its_own_heading_is_part_of_the_title(self):
        html = """<div data-asin="B0F1NJF1K4" data-component-type="s-search-result">
            <div class="a-row"><div><h2><span>MSI</span></h2></div></div>
            <a href="/dp/B0F1NJF1K4"><h2><span>GeForce RTX 5070 Ti 16G GAMING TRIO OC</span></h2></a>
            <span class="a-price"><span class="a-offscreen">£1,379.99</span></span>
            <p>Not a title</p><h2>Related searches</h2>
        </div>"""
        (offer,) = amazon.parse_page(html, Retailer.AMAZON_UK, Category.RTX_5070_TI)
        self.assertEqual(offer.title, "MSI GeForce RTX 5070 Ti 16G GAMING TRIO OC")
        self.assertEqual(offer.price, 137999)

    def test_the_seller_comes_from_the_main_offer(self):
        third_party = """<span id="productTitle">MSI RTX 5070 Ti</span>
            <input type="hidden" id="merchantID" name="merchantID" value="A7P7EAUWU945G">
            <div id="merchantInfoFeature_feature_div" class="celwidget">
              <span class="a-size-small a-color-tertiary offer-display-feature-text-message"><a
                href='/gp/help/seller/at-a-glance.html?seller=A7P7EAUWU945G' id='sellerProfileTriggerId'
                class='a-size-small a-link-normal offer-display-feature-text-message'>PROComponentes</a>
              </span></div>
            <input type="hidden" name="merchantID" value="A1AT7YVPFBWXBL">"""
        self.assertEqual(amazon.parse_seller(third_party), ("A7P7EAUWU945G", "PROComponentes"))
        sold_by_amazon = """<span id="productTitle">PNY RTX 5070 Ti</span>
            <input type="hidden" id="merchantID" name="merchantID" value="A3P5ROKL5A1OLE">
            <div id="merchantInfoFeature_feature_div"><div class="offer-display-feature-text">
            <span class="a-size-small offer-display-feature-text-message">Amazon</span></div></div>"""
        self.assertEqual(amazon.parse_seller(sold_by_amazon), ("A3P5ROKL5A1OLE", "Amazon"))
        self.assertIsNone(amazon.parse_seller('<span id="productTitle">Out of stock</span>'))
        with self.assertRaises(ValueError):
            amazon.parse_seller("<title>Robot Check</title>")

    def test_laptop_memory_is_excluded_and_blocked_pages_are_errors(self):
        html = """<div data-asin="B0FFGAM1NG" data-component-type="s-search-result">
             <h2>Crucial DDR5 32GB Laptop Memory</h2>
             <span class="a-price"><span class="a-offscreen">&euro;239.95</span></span>
        </div>"""
        self.assertEqual(amazon.parse_page(html, Retailer.AMAZON_IE, RAM), [])
        with self.assertRaises(ValueError):
            amazon.parse_page("<title>Robot Check</title>", Retailer.AMAZON_IE, GPU)

    def test_unavailable_listings_are_kept_without_a_price(self):
        for shop, message in [
            (Retailer.AMAZON_IE, "Currently unavailable."),
            (Retailer.AMAZON_UK, "Temporarily out of stock."),
            (Retailer.AMAZON_DE, "Derzeit nicht auf Lager."),
            (Retailer.AMAZON_ES, "No disponible por el momento."),
            (Retailer.AMAZON_FR, "Actuellement indisponible."),
        ]:
            html = f"""
                <div data-asin="B0DSWJL78F" data-component-type="s-search-result">
                    <h2>Radeon RX 9070 XT Gaming OC</h2><span>{message}</span>
                </div>
                <div data-asin="B0FFGAM1NG" data-component-type="s-search-result">
                    <h2>Radeon RX 9070 XT Gaming OC</h2><span>See buying options</span>
                </div>"""
            (offer,) = amazon.parse_page(html, shop, GPU)
            self.assertEqual(offer.stock, Availability.UNAVAILABLE)
            self.assertIsNone(offer.price)

    def test_cpu_listings_match_only_the_two_target_models(self):
        for retailer, price in [
            (Retailer.AMAZON_ES, "349,99 €"),
            (Retailer.AMAZON_FR, "299,99 €"),
        ]:
            title = "AMD Ryzen™ 7 9850X3D Desktop Processor"
            html = f"""<div data-asin="B0DSWJL78F" data-component-type="s-search-result">
                <h2>{title}</h2><span class="a-price"><span class="a-offscreen">{price}</span></span>
            </div>"""
            (listing,) = amazon.parse_page(html, retailer, Category.CPU)
            self.assertEqual(listing.cpu_model, "9850X3D")
            self.assertEqual(listing.price, 34999 if retailer is Retailer.AMAZON_ES else 29999)
        self.assertTrue(Category.CPU.matches("AMD Ryzen 7 9800X3D"))
        self.assertFalse(Category.CPU.matches("AMD Ryzen 7 7800X3D"))
        self.assertFalse(Category.CPU.matches("Ryzen 7 9800X3D motherboard bundle"))


class RetailerTests(unittest.TestCase):
    def test_elara_reads_current_prices_and_applies_irish_delivery(self):
        html = """
          <a href="/productdetail.aspx?mancode=RAM123&amp;manufacturer=Kingston">Free Delivery</a>
          <a href="/productdetail.aspx?mancode=RAM123&amp;manufacturer=Kingston">Kingston DDR5 kit 32GB (2x16GB)</a>
          <span>3 Available to Ship</span><span>RRP <s>€475.99</s></span><strong>€ 199.95</strong>
          <a href="/productdetail.aspx?mancode=RAM123&amp;manufacturer=Kingston">Kingston DDR5 32GB product specifications</a>
          <a href="/productdetail.aspx?productcode=RAM456">Crucial DDR5 64GB kit 2 x 32 GB</a>
          <span>2 Available to Ship</span><strong>€ 399.95</strong>
          <a href="productdetail.aspx?productcode=RAM789">ADATA DDR5 16GB memory module</a>
          <span>0 Available to Ship</span><strong>€250.00</strong>
        """
        offers = retailers.parse_page(html, Retailer.ELARA, RAM)
        self.assertEqual([offer.delivered for offer in offers], [20590, 39995, None])
        self.assertEqual(offers[0].ram_gb, 32)
        self.assertEqual(offers[0].stock, Availability.IN_STOCK)
        self.assertEqual(offers[2].stock, Availability.UNAVAILABLE)
        self.assertEqual(
            offers[0].url,
            "https://www.elara.ie/productdetail.aspx?mancode=RAM123&manufacturer=Kingston",
        )
        self.assertEqual(retailers.parse_page("<p>0 Results Found</p>", Retailer.ELARA, GPU), [])
        with self.assertRaises(ValueError):
            retailers.parse_page("<h1>Access denied</h1>", Retailer.ELARA, GPU)

    def test_overclockers_tracks_current_pound_price_and_stock(self):
        html = """
          <a href="/radeon/GRA-XFX-05454.html">XFX Radeon RX 9070 XT Gaming Edition</a>
          <s>Price reduced from £929.99 to</s><strong>£899.99</strong><small>Incl. VAT</small>
          <span>In Stock</span>
        """
        (offer,) = retailers.parse_page(html, Retailer.OVERCLOCKERS, GPU)
        self.assertEqual(offer.id, "GRA-XFX-05454")
        self.assertEqual(offer.price, 89999)
        self.assertIsNone(offer.delivered)
        self.assertEqual(offer.stock, Availability.IN_STOCK)
        ram = """
          <a href="/ddr5-kit/MEM-KNG-09506.html">Kingston DDR5 64GB (2x32GB) Kit</a>
          £399.99 Incl. VAT In Stock
          <a href="/ddr5-filler/MEM-VCR-09635.html">V-Color DDR5 RGB Filler Kit</a>
          £35.99 Incl. VAT In Stock
        """
        (offer,) = retailers.parse_page(ram, Retailer.OVERCLOCKERS, RAM)
        self.assertEqual(offer.ram_gb, 64)

    def test_scan_excludes_refurbished_and_keeps_unpriced_out_of_stock(self):
        html = """
          <a href="/products/xfx-radeon-card">XFX Radeon RX 9070 XT Gaming Edition</a>
          LN156797 <strong>£899.99</strong> From £22.45 per month <span>In stock</span>
          <a href="/products/refurbished-asus-card">Refurbished ASUS RX 9070 XT Graphics Card</a>
          LN156798 <strong>£619.99</strong> <span>In stock</span>
          <a href="/products/asrock-radeon-card">ASRock RX 9070 XT Graphics Card</a>
          LN156799 From £19.99 per month <button>Notify me when available</button>
          <a href="/products/asus-board-bundle">ASUS RX 9070 XT and motherboard bundle</a>
          LN156800 <strong>£1,099.99</strong> <span>In stock</span>
        """
        first, second = retailers.parse_page(html, Retailer.SCAN, GPU)
        self.assertEqual(first.price, 89999)
        self.assertEqual(first.stock, Availability.IN_STOCK)
        self.assertIsNone(second.price)
        self.assertEqual(second.stock, Availability.UNAVAILABLE)

    def test_memoryc_uses_the_stated_irish_delivery_charge(self):
        html = """
          <a href="/17029-ddr5.html"><img src="photo.jpg"></a>
          <a href="/17029-ddr5.html">G.Skill DDR5 32GB Memory</a>
          €199<sup>95</sup> incl. VAT <span>1 IN STOCK</span>
          Free shipping within <a href="/country">Ireland</a>!
          <a href="/17100-ddr5.html">Kingston DDR5 8GB RAM</a>
          €90<sup>99</sup> incl. VAT <span>1 IN STOCK</span>
          Shipping within Ireland only €&nbsp;7.99 -or spend €100 to get free shipping
          <a href="/17110-ddr5.html">Kingston DDR5 16GB RAM</a>
          €209<sup>90</sup> incl. VAT <span>1 IN STOCK</span>
          <footer>Free Shipping When You Spend €100</footer>"""
        offers = retailers.parse_page(html, Retailer.MEMORYC, RAM)
        self.assertEqual([offer.delivered for offer in offers], [19995, 9898, None])
        self.assertEqual(offers[0].stock, Availability.IN_STOCK)

    def test_caseking_reads_the_discounted_price(self):
        html = """
          <a href="/en/radeon/GCAR-029.html">ASRock Radeon RX 9070 XT Taichi OC</a>
          <a href="/en/radeon/GCAR-029.html#reviews">(5)</a>
          <del>Price reduced from 1.099,00 € to</del> 999,00 €
          Incl. VAT, add. delivery costs <div>Out of Stock</div>
          <a href="/en/radeon/GCAR-029.html">See Details</a>"""
        offer = retailers.parse_page(html, Retailer.CASEKING, GPU)[0]
        self.assertEqual(offer.price, 99900)
        self.assertIsNone(offer.delivered)
        self.assertEqual(offer.stock, Availability.UNAVAILABLE)
        in_stock = retailers.parse_page(
            html.replace("Out of Stock", "Auf Lager"), Retailer.CASEKING, GPU
        )[0]
        self.assertEqual(in_stock.stock, Availability.IN_STOCK)


class FetchTests(unittest.TestCase):
    def fetch(self, *pages):
        bodies = iter(pages)
        with patch.object(fetch, "download", lambda *args: next(bodies)):
            return fetch.fetch(Retailer.CASEKING, Category.GPU, 3)

    def page(self, product):
        return (
            f'<a href="/en/graphics-cards/{product}.html">Radeon RX 9070 XT 16GB card</a>'
            "<span>649,00 € incl. VAT</span>"
        )

    def test_an_empty_later_page_ends_the_catalog_without_a_warning(self):
        catalog = self.fetch(self.page("GCAA-001"), "<html>nothing here</html>")
        self.assertEqual([offer.id for offer in catalog.offers], ["GCAA-001"])
        self.assertIsNone(catalog.warning)

    def test_an_empty_first_page_still_fails(self):
        with self.assertRaisesRegex(RuntimeError, "catalog page 1"):
            self.fetch("<html>nothing here</html>")


def amazon_gpu(asin, title="Radeon RX 9070 XT 16G"):
    return (
        f'<div data-asin="{asin}" data-component-type="s-search-result">'
        f"<h2>{title}</h2>"
        '<span class="a-price"><span class="a-offscreen">€699.00</span></span></div>'
    )


class AmazonCardTests(unittest.TestCase):
    def test_gpu_parts_and_implausible_prices_are_skipped(self):
        html = (
            amazon_gpu("B0WATERBLK", "Alphacool Core RX 9070 XT Taichi inkl. Backplate (14752)")
            + amazon_gpu("B0WASSERKH", "Alphacool Core RX 9070 XT Mercury GPU-Wasserkühler")
            + amazon_gpu("B0REALCARD")
        ).replace("€699.00", "€270.83")
        self.assertEqual(amazon.parse_page(html, Retailer.AMAZON_IE, GPU), [])
        (offer,) = amazon.parse_page(html.replace("€270.83", "€899.00"), Retailer.AMAZON_IE, GPU)
        self.assertEqual(offer.id, "B0REALCARD")

    def test_the_last_card_stops_at_the_next_results_item(self):
        card = (
            '<div data-index="5" data-asin="B0LASTCARD" data-component-type="s-search-result">'
            "<h2>Radeon RX 9070 XT 16G</h2>Add to basket</div>"
        )
        carousel = (
            '<div data-asin="" data-index="6" class="s-widget">Sponsored '
            '<span class="a-price"><span class="a-offscreen">€1,495.28</span></span>'
            "Availability Include Out of Stock</div>"
        )
        self.assertEqual(amazon.parse_page(card + carousel, Retailer.AMAZON_IE, GPU), [])
        priced = card.replace(
            "Add to basket",
            '<span class="a-price"><span class="a-offscreen">€899.00</span></span>Add to basket',
        )
        (offer,) = amazon.parse_page(priced + carousel, Retailer.AMAZON_IE, GPU)
        self.assertEqual((offer.price, offer.stock), (89_900, Availability.IN_STOCK))


class AmazonFetchTests(unittest.TestCase):
    def fetch(self, pages, category=GPU):
        """Fetches with `pages` mapping page numbers to bodies, or to an error to raise."""
        requested = []

        def download(retailer, category, page):
            requested.append(page)
            body = pages[page]
            if isinstance(body, Exception):
                raise body
            return body

        with (
            patch.object(fetch, "download", download),
            patch.object(fetch.time, "sleep"),
            patch.object(fetch, "WATCHED", {}),
        ):
            catalog = fetch.fetch(Retailer.AMAZON_IE, category, 3)
        return catalog, requested

    def test_reads_three_results_pages_per_search(self):
        catalog, requested = self.fetch(
            {1: amazon_gpu("B0000000A1"), 2: amazon_gpu("B0000000A2"), 3: amazon_gpu("B0000000A3")}
        )
        self.assertEqual(requested, [1, 2, 3])
        self.assertEqual(len(catalog.offers), 3)
        self.assertIsNone(catalog.warning)

    def test_a_blocked_page_skips_only_the_rest_of_its_search(self):
        blocked = ValueError("Amazon search results unavailable")
        ram = "Corsair 32GB DDR5 RAM 6000MHz CL30"
        pages = {page: amazon_gpu(f"B00000{page:04d}", ram) for page in range(1, 25)}
        pages[2] = blocked  # the general RAM search, page 2
        pages[7] = blocked  # the 16 GB search, page 1
        catalog, requested = self.fetch(pages, RAM)
        self.assertEqual(requested, [1, 2, 4, 5, 6, 7] + list(range(10, 25)))
        self.assertIn("catalog page 2", catalog.warning)
        self.assertIn("and 1 more", catalog.warning)

    def test_an_empty_page_ends_its_search(self):
        empty = '<div class="s-no-results"></div>'
        catalog, requested = self.fetch({1: amazon_gpu("B0000000A1"), 2: empty})
        self.assertEqual(requested, [1, 2])
        self.assertIsNone(catalog.warning)

    def test_fails_only_when_nothing_could_be_read(self):
        blocked = ValueError("Amazon search results unavailable")
        with self.assertRaisesRegex(RuntimeError, "catalog page 1"):
            self.fetch({1: blocked})


def product_page(title, price=None):
    buy = (
        '<div id="corePrice_feature_div"><span class="a-price">'
        f'<span class="a-offscreen">{price}</span></span></div>'
        '<input id="add-to-cart-button">'
        if price
        else '<div id="outOfStock">Currently unavailable.</div>'
    )
    carousel = '<span class="a-price"><span class="a-offscreen">€559.99</span></span>'
    return f'<span id="productTitle"> {title} </span>{buy}{carousel}'


class AmazonProductTests(unittest.TestCase):
    TITLE = "XFX Swift AMD Radeon RX 9070XT White Triple Fan Gaming Edition with 16GB GDDR6"

    def test_out_of_stock_products_have_no_price(self):
        page = product_page(self.TITLE)
        offer = amazon.parse_product(page, Retailer.AMAZON_IE, GPU, "B0GVFW17D8")
        self.assertEqual((offer.price, offer.stock), (None, Availability.UNAVAILABLE))
        self.assertEqual(offer.url, "https://www.amazon.ie/dp/B0GVFW17D8")

    def test_in_stock_products_use_the_buy_box_price(self):
        page = product_page(self.TITLE, "€1,099.00")
        offer = amazon.parse_product(page, Retailer.AMAZON_IE, GPU, "B0GVFW17D8")
        self.assertEqual((offer.price, offer.stock), (109_900, Availability.IN_STOCK))
        page = product_page(self.TITLE, "1.049,99\xa0€")
        offer = amazon.parse_product(page, Retailer.AMAZON_IT, GPU, "B0GVFW17D8")
        self.assertEqual(offer.price, 104_999)

    def test_a_blocked_product_page_is_an_error(self):
        with self.assertRaises(ValueError):
            amazon.parse_product("<html>bm-verify</html>", Retailer.AMAZON_IE, GPU, "B0GVFW17D8")

    def test_watched_products_are_read_after_the_searches(self):
        search = amazon_gpu("B0GVFW17D8", "XFX Swift Radeon RX 9070 XT")
        urls = []

        def get(retailer, url):
            urls.append(url)
            return product_page(self.TITLE)

        with (
            patch.object(fetch, "download", lambda *args: search),
            patch.object(fetch, "_get", get),
            patch.object(fetch.time, "sleep"),
        ):
            catalog = fetch.fetch(Retailer.AMAZON_IE, GPU, 3)
            fetch.fetch(Retailer.AMAZON_DE, GPU, 3)  # only watched at Amazon IE
        (offer,) = catalog.offers
        self.assertEqual(urls, ["https://www.amazon.ie/dp/B0GVFW17D8"])
        self.assertEqual((offer.title, offer.stock), (self.TITLE, Availability.UNAVAILABLE))
        self.assertTrue(fetch.is_watched(GPU, offer))
        self.assertFalse(fetch.is_watched(Category.RTX_5080, offer))


if __name__ == "__main__":
    unittest.main()
