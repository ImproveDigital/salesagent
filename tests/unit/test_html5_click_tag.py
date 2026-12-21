"""A click on an HTML5 bundle in GAM goes to the buyer's click URL.

GAM has no destination field on ``Html5Creative``: a click opens whatever the
bundle's ``clickTag`` holds. The buyer's click URL is therefore written into
the bundle before it is uploaded.
"""

import io
import zipfile
from typing import Any

from src.adapters.gam.managers import creatives as creatives_module
from src.adapters.gam.managers.creatives import GAMCreativesManager, point_click_tag_at

CLICK_URL = "https://ping.example.com/clk?cid=c1&rurl=https%3A%2F%2Fbuyer.example%2F"
BUNDLE_URL = "https://cdn.example.com/ad.zip"

CERTIFICATION_INDEX = (
    "<!DOCTYPE html><html><head>"
    '<script>var clickTag = "https://buyer.example/";</script>'
    "</head><body>"
    '<div class="ad" onclick="window.open(clickTag)">ad</div>'
    "</body></html>"
)


def _zip_bytes(files: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _files(bundle: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


class TestPointClickTagAt:
    def test_click_tag_value_becomes_the_click_url(self):
        bundle, replaced = point_click_tag_at(_zip_bytes({"index.html": CERTIFICATION_INDEX}), CLICK_URL)

        assert replaced is True
        index = _files(bundle)["index.html"].decode()
        assert f'var clickTag = "{CLICK_URL}";' in index
        assert "https://buyer.example/" not in index
        # The exit that reads the click tag is left alone.
        assert 'onclick="window.open(clickTag)"' in index

    def test_upper_case_and_single_quoted_click_tags_are_rewritten(self):
        source = "<script>var clickTAG = 'https://buyer.example/';</script>"

        bundle, replaced = point_click_tag_at(_zip_bytes({"index.html": source}), CLICK_URL)

        assert replaced is True
        assert _files(bundle)["index.html"].decode() == f"<script>var clickTAG = '{CLICK_URL}';</script>"

    def test_click_tag_in_a_script_file_is_rewritten(self):
        files = {"index.html": "<script src='ad.js'></script>", "js/ad.js": 'var clickTag="https://buyer.example/";'}

        bundle, replaced = point_click_tag_at(_zip_bytes(files), CLICK_URL)

        assert replaced is True
        assert _files(bundle)["js/ad.js"].decode() == f'var clickTag="{CLICK_URL}";'
        assert _files(bundle)["index.html"] == b"<script src='ad.js'></script>"

    def test_other_files_are_kept_byte_for_byte(self):
        image = bytes(range(256)) * 4
        files = {"index.html": CERTIFICATION_INDEX, "img/bg.png": image, "style.css": "body{margin:0}"}

        bundle, _ = point_click_tag_at(_zip_bytes(files), CLICK_URL)

        after = _files(bundle)
        assert set(after) == set(files)
        assert after["img/bg.png"] == image
        assert after["style.css"] == b"body{margin:0}"

    def test_bundle_without_a_click_tag_is_returned_unchanged(self):
        original = _zip_bytes({"index.html": "<html><body><a href='https://buyer.example/'>ad</a></body></html>"})

        bundle, replaced = point_click_tag_at(original, CLICK_URL)

        assert replaced is False
        assert bundle == original

    def test_comparison_with_a_click_tag_is_not_an_assignment(self):
        original = _zip_bytes({"index.html": '<script>if (clickTag == "x") {}</script>'})

        assert point_click_tag_at(original, CLICK_URL) == (original, False)

    def test_click_url_cannot_break_out_of_the_script(self):
        hostile = "https://ping.example.com/clk?a=\"';</script><script>alert(1)//\\"

        bundle, replaced = point_click_tag_at(_zip_bytes({"index.html": CERTIFICATION_INDEX}), hostile)

        assert replaced is True
        index = _files(bundle)["index.html"].decode()
        assert index.count("<script>") == 1
        assert "alert(1)" in index  # still there, but only as URL text inside the string
        assert 'var clickTag = "https://ping.example.com/clk?a=%22%27;%3C/script%3E%3Cscript%3Ealert(1)//%5C";' in index


class TestHtml5BundleClickInGam:
    def _creative(self, monkeypatch, index_html: str, click_url: str = CLICK_URL) -> dict[str, Any]:
        bundle = _zip_bytes({"index.html": index_html})
        monkeypatch.setattr(creatives_module, "fetch_html5_bundle", lambda url: bundle)
        manager = GAMCreativesManager.__new__(GAMCreativesManager)
        manager.advertiser_id = "12345"
        manager.adapter = None
        manager.dry_run = False
        asset = {"creative_id": "cr_html5", "name": "HTML5 creative", "url": BUNDLE_URL, "click_url": click_url}
        return manager._create_html5_bundle_creative(asset, BUNDLE_URL, 300, 250)

    def test_uploaded_bundle_opens_the_buyers_click_url(self, monkeypatch):
        creative = self._creative(monkeypatch, CERTIFICATION_INDEX)

        index = _files(creative["html5Asset"]["assetByteArray"])["index.html"].decode()
        assert f'var clickTag = "{CLICK_URL}";' in index

    def test_click_is_not_also_pinged_when_the_bundle_opens_the_click_url(self, monkeypatch):
        """The navigation already reaches the buyer's tracker; a ping would count it twice."""
        creative = self._creative(monkeypatch, CERTIFICATION_INDEX)

        assert "thirdPartyClickTrackingUrl" not in creative

    def test_macros_gam_cannot_fill_inside_a_bundle_are_left_out(self, monkeypatch):
        click_url = "https://ping.example.com/clk?cid=c1&cb={CACHEBUSTER}&bundle={APP_BUNDLE}"

        creative = self._creative(monkeypatch, CERTIFICATION_INDEX, click_url)

        index = _files(creative["html5Asset"]["assetByteArray"])["index.html"].decode()
        assert 'var clickTag = "https://ping.example.com/clk?cid=c1";' in index

    def test_macros_already_mapped_to_gam_are_left_out_too(self, monkeypatch):
        """The click URL reaches the adapter with its macros already in GAM's form."""
        click_url = "https://ping.example.com/clk?cid=c1&cb=%%CACHEBUSTER%%&rurl=https%3A%2F%2Fbuyer.example%2F"

        creative = self._creative(monkeypatch, CERTIFICATION_INDEX, click_url)

        index = _files(creative["html5Asset"]["assetByteArray"])["index.html"].decode()
        assert 'var clickTag = "https://ping.example.com/clk?cid=c1&rurl=https%3A%2F%2Fbuyer.example%2F";' in index

    def test_bundle_without_a_click_tag_keeps_the_click_tracker(self, monkeypatch):
        creative = self._creative(monkeypatch, "<html><body>ad</body></html>")

        assert creative["thirdPartyClickTrackingUrl"] == CLICK_URL
        assert _files(creative["html5Asset"]["assetByteArray"])["index.html"] == b"<html><body>ad</body></html>"
