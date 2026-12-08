import unittest

from bot.services.link_validator import is_valid_soundcloud_url


class SoundCloudLinkValidatorTests(unittest.TestCase):
    def test_accepts_valid_http_and_https_track_links(self):
        self.assertTrue(is_valid_soundcloud_url("https://soundcloud.com/artist/track"))
        self.assertTrue(is_valid_soundcloud_url("http://www.soundcloud.com/artist/track"))

    def test_accepts_share_links_with_query_string(self):
        self.assertTrue(
            is_valid_soundcloud_url(
                "https://soundcloud.com/artist/track?si=abc123&utm_source=copy"
            )
        )

    def test_rejects_empty_and_non_string_values(self):
        for value in ("", "   ", None, 123):
            with self.subTest(value=value):
                self.assertFalse(is_valid_soundcloud_url(value))

    def test_rejects_other_domains_and_lookalike_domains(self):
        invalid = (
            "https://google.com/artist/track",
            "https://soundcloud.com.evil.example/artist/track",
            "https://evil-soundcloud.com/artist/track",
            "https://snd.sc/abc123",
        )
        for url in invalid:
            with self.subTest(url=url):
                self.assertFalse(is_valid_soundcloud_url(url))

    def test_rejects_invalid_schemes_and_ports(self):
        invalid = (
            "ftp://soundcloud.com/artist/track",
            "javascript://soundcloud.com/artist/track",
            "https://soundcloud.com:8080/artist/track",
        )
        for url in invalid:
            with self.subTest(url=url):
                self.assertFalse(is_valid_soundcloud_url(url))

    def test_rejects_profiles_playlists_and_incomplete_paths(self):
        invalid = (
            "https://soundcloud.com/artist",
            "https://soundcloud.com/artist/sets",
            "https://soundcloud.com/artist/track/extra",
            "https://soundcloud.com/discover/sets",
            "https://soundcloud.com/stream",
        )
        for url in invalid:
            with self.subTest(url=url):
                self.assertFalse(is_valid_soundcloud_url(url))

    def test_rejects_urls_with_embedded_credentials(self):
        self.assertFalse(
            is_valid_soundcloud_url(
                "https://user:password@soundcloud.com/artist/track"
            )
        )


if __name__ == "__main__":
    unittest.main()
