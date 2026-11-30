"""A display tag synced into the creative library reaches GAM as a third-party creative.

AdCP puts a creative's size on its format option, so a tag creative carries no
width/height asset and no media asset: its ``tag_url`` is what gets served.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from src.adapters.gam.managers.creatives import GAMCreativesManager
from src.adapters.gam.utils.macros import drop_unresolved_macro_params
from src.core.helpers.creative_helpers import (
    build_adapter_asset_from_stored_creative,
    complete_creative_delivery,
)

TAG_URL = "https://cdn.example.com/assets/tag.html"
TRACKER_URL = (
    "https://ping.example.com/imp?cid=c1&axem={AXEM}&pkgid=&cb={CACHEBUSTER}&bundle={APP_BUNDLE}&domain={DOMAIN}"
)
TAG_ASSETS: dict[str, Any] = {
    "tag_url": {"url": TAG_URL, "asset_type": "url"},
    "backup_image": {"url": "https://cdn.example.com/backup.png", "width": 300, "height": 250, "asset_type": "image"},
    "impression_tracker": {"url": TRACKER_URL, "url_type": "tracker_pixel", "asset_type": "url"},
}
IMAGE_ASSETS: dict[str, Any] = {
    "image_main": {"url": "https://cdn.example.com/banner.png", "width": 300, "height": 250, "asset_type": "image"},
}


class TestCompleteCreativeDelivery:
    def test_tag_creative_takes_its_url_from_the_tag_and_its_size_from_the_format(self):
        url, width, height, snippet = complete_creative_delivery(
            {"assets": TAG_ASSETS}, {"width": 120, "height": 600}, None, None, None
        )

        assert (url, width, height) == (TAG_URL, 120, 600)
        assert snippet is not None
        assert f'src="{TAG_URL}"' in snippet
        assert 'width="120" height="600"' in snippet

    def test_tag_creative_without_a_format_size_has_no_snippet(self):
        url, width, height, snippet = complete_creative_delivery({"assets": TAG_ASSETS}, {}, None, None, None)

        assert url == TAG_URL
        assert (width, height, snippet) == (None, None, None)

    def test_non_tag_creative_falls_back_to_the_format_size(self):
        """An HTML5 bundle has no width/height asset either."""
        bundle = {"assets": {"html5_bundle": {"url": "https://cdn.example.com/ad.zip", "asset_type": "zip"}}}

        assert complete_creative_delivery(bundle, {"width": 728, "height": 90}, None, None, None) == (
            None,
            728,
            90,
            None,
        )

    def test_image_creative_keeps_what_its_asset_declares(self):
        result = complete_creative_delivery(
            {"assets": IMAGE_ASSETS}, {"width": 728, "height": 90}, "https://cdn.example.com/banner.png", 300, 250
        )

        assert result == ("https://cdn.example.com/banner.png", 300, 250, None)

    def test_format_parameters_that_are_not_a_mapping_are_ignored(self):
        assert complete_creative_delivery({"assets": IMAGE_ASSETS}, None, "u", 300, 250) == ("u", 300, 250, None)


class TestDropUnresolvedMacroParams:
    def test_parameter_whose_value_is_an_unfilled_macro_is_removed(self):
        assert drop_unresolved_macro_params("https://t.example/i?a=1&bundle={APP_BUNDLE}&b=2") == (
            "https://t.example/i?a=1&b=2"
        )

    def test_gam_macros_and_empty_values_are_kept(self):
        url = "https://t.example/i?cb=%%CACHEBUSTER%%&pkgid=&site=%%SITE%%"

        assert drop_unresolved_macro_params(url) == url

    def test_url_without_a_query_is_unchanged(self):
        assert drop_unresolved_macro_params("https://t.example/i") == "https://t.example/i"

    def test_fragment_is_kept(self):
        assert drop_unresolved_macro_params("https://t.example/i?x={OS}&y=1#top") == "https://t.example/i?y=1#top"


def _stored_tag_creative() -> SimpleNamespace:
    return SimpleNamespace(
        creative_id="cr_tag",
        name="Tag creative",
        format="display_js",
        agent_url="https://creative.adcontextprotocol.org",
        status="approved",
        format_parameters={"width": 120, "height": 600},
        data={"assets": TAG_ASSETS},
    )


def _gam_creative(asset: dict[str, Any]) -> dict[str, Any]:
    manager = GAMCreativesManager.__new__(GAMCreativesManager)
    manager.advertiser_id = "12345"
    manager.adapter = None
    creative = manager._create_gam_creative(asset, manager._get_creative_type(asset))
    assert creative is not None
    return creative


class TestTagCreativeInGam:
    def test_stored_tag_creative_becomes_a_third_party_creative_of_the_format_size(self):
        asset = build_adapter_asset_from_stored_creative(_stored_tag_creative(), package_id="pkg_1", format_spec=None)
        creative = _gam_creative(asset)

        assert creative["xsi_type"] == "ThirdPartyCreative"
        assert creative["size"] == {"width": 120, "height": 600}
        assert creative["snippet"].startswith(f'<iframe src="{TAG_URL}"')

    def test_tracker_rides_in_the_snippet_with_gam_macros(self):
        asset = build_adapter_asset_from_stored_creative(_stored_tag_creative(), package_id="pkg_1", format_spec=None)
        creative = _gam_creative(asset)

        assert "thirdPartyImpressionTrackingUrls" not in creative
        assert "<img src=" in creative["snippet"]
        assert "cb=%%CACHEBUSTER%%" in creative["snippet"]
        assert "domain=%%SITE%%" in creative["snippet"]
        # No GAM equivalent: the parameter is left out, not sent as literal text.
        assert "APP_BUNDLE" not in creative["snippet"]

    def test_third_party_creative_without_the_flag_keeps_the_tracking_url_field(self):
        """Existing inline tag creatives are trafficked as before."""
        asset = {
            "creative_id": "cr_inline",
            "name": "Inline tag",
            "width": 300,
            "height": 250,
            "snippet": "<script src='https://cdn.example.com/tag.js'></script>",
            "snippet_type": "javascript",
            "delivery_settings": {"tracking_urls": {"impression": ["https://t.example/i"]}},
        }
        creative = _gam_creative(asset)

        assert creative["thirdPartyImpressionTrackingUrls"] == ["https://t.example/i"]
        assert "<img" not in creative["snippet"]


def _zip_bytes(files: dict[str, str]) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


BUNDLE_URL = "https://cdn.example.com/assets/ad.zip"
HTML5_ASSETS: dict[str, Any] = {
    "html5_bundle": {"url": BUNDLE_URL, "asset_type": "zip", "entry_point": "index.html"},
    "landing_page_url": {
        "url": "https://ping.example.com/clk?cid=c1&bundle={APP_BUNDLE}",
        "url_type": "clickthrough",
        "asset_type": "url",
    },
    "impression_tracker": {"url": TRACKER_URL, "url_type": "tracker_pixel", "asset_type": "url"},
}


def _stored_html5_creative() -> SimpleNamespace:
    return SimpleNamespace(
        creative_id="cr_html5",
        name="HTML5 creative",
        format="display_html",
        agent_url="https://creative.adcontextprotocol.org",
        status="approved",
        format_parameters={"width": 300, "height": 250},
        # sync_creatives stores the bundle URL at the root; the bundle has no size.
        data={"url": BUNDLE_URL, "width": None, "height": None, "assets": HTML5_ASSETS},
    )


class TestHtml5BundleInGam:
    def _creative(self, monkeypatch) -> dict[str, Any]:
        from src.adapters.gam.managers import creatives as creatives_module

        bundle = _zip_bytes({"index.html": "<html><body>ad</body></html>"})
        monkeypatch.setattr(creatives_module, "fetch_html5_bundle", lambda url: bundle)
        asset = build_adapter_asset_from_stored_creative(_stored_html5_creative(), package_id="pkg_1", format_spec=None)
        manager = GAMCreativesManager.__new__(GAMCreativesManager)
        manager.advertiser_id = "12345"
        manager.adapter = None
        manager.dry_run = False
        creative = manager._create_gam_creative(asset, manager._get_creative_type(asset))
        assert creative is not None
        return {**creative, "_bundle": bundle}

    def test_zip_bundle_is_uploaded_as_an_html5_creative_of_the_format_size(self, monkeypatch):
        creative = self._creative(monkeypatch)

        assert creative["xsi_type"] == "Html5Creative"
        assert creative["size"] == {"width": 300, "height": 250}
        assert creative["html5Asset"]["fileName"] == "cr_html5.zip"
        assert creative["html5Asset"]["assetByteArray"] == creative["_bundle"]

    def test_trackers_use_gam_macros_and_drop_parameters_gam_cannot_fill(self, monkeypatch):
        creative = self._creative(monkeypatch)

        (tracker,) = creative["thirdPartyImpressionTrackingUrls"]
        assert "cb=%%CACHEBUSTER%%" in tracker
        assert "{" not in tracker
        assert creative["thirdPartyClickTrackingUrl"] == "https://ping.example.com/clk?cid=c1"

    def test_logged_creative_shows_the_bundle_size_not_its_bytes(self, monkeypatch):
        from src.adapters.gam.managers.creatives import _loggable_creative

        creative = self._creative(monkeypatch)
        logged = _loggable_creative(creative)

        assert logged["html5Asset"]["assetByteArray"] == f"<{len(creative['_bundle'])} bytes>"
        assert creative["html5Asset"]["assetByteArray"] == creative["_bundle"]


class TestFetchHtml5Bundle:
    def test_non_https_bundle_url_is_refused_before_any_request(self):
        import pytest

        from src.adapters.gam.managers.creatives import fetch_html5_bundle

        with pytest.raises(ValueError, match="refused"):
            fetch_html5_bundle("http://cdn.example.com/ad.zip")

    def test_private_address_is_refused_before_any_request(self):
        import pytest

        from src.adapters.gam.managers.creatives import fetch_html5_bundle

        with pytest.raises(ValueError, match="refused"):
            fetch_html5_bundle("https://169.254.169.254/ad.zip")
