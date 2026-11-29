import json, os, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from DebridFlix.core import http, models, subtitles
from DebridFlix.core.settings import Settings
from DebridFlix.core.service import App, NotCached
from DebridFlix.core.debrid import NotReady, Pending, ProviderError

H1 = "a" * 40; H2 = "b" * 40; H3 = "c" * 40

def orion_stream(h, quality, channels, langs, access, name, size=5e9):
    return {"id": h[:6], "links": ["magnet:?xt=urn:btih:" + h], "file": {"hash": h, "name": name, "size": size},
            "video": {"quality": quality, "codec": "h265"}, "audio": {"channels": channels, "languages": langs, "codec": "eac3"},
            "stream": {"type": "torrent", "seeds": 10, "source": "x"}, "access": access}

class Fake(object):
    def __init__(self): self.calls = []; self.routes = []
    def on(self, method, fragment, reply): self.routes.append((method, fragment, reply))
    def __call__(self, method, url, params=None, data=None, json_body=None, headers=None, timeout=25, raw=False, files=None):
        self.calls.append((method, url, params, data, json_body, headers, files))
        for m, frag, reply in self.routes:
            if m == method and frag in url:
                r = reply(url, params, data, json_body) if callable(reply) else reply
                if isinstance(r, Exception): raise r
                return r
        raise AssertionError("unexpected %s %s" % (method, url))

class CoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.s = Settings(os.path.join(self.tmp, "cfg.json"))
        self.s.update({"cache_dir": self.tmp, "store_dir": os.path.join(self.tmp, "flash"), "tmdb_key": "t",
                       "orion_app_key": "a", "orion_user_key": "u", "hide_unplayable": False,
                       "max_bitrate": "any"})  # device limits have their own tests
        self.fake = Fake(); self._orig = http.request; http.request = self.fake
        self.app = App(self.s)
        self.item = {"kind": "movie", "tmdb": 1, "imdb": "tt0063350", "title": "X"}
    def tearDown(self): http.request = self._orig

    def orion(self):
        self.fake.on("POST", "api.orionoid.com", {"result": {"status": "success"}, "data": {"streams": [
            orion_stream(H1, "hd1080", 6, ["en", "nl"], {"premiumize": False, "realdebrid": True}, "Movie.1080p.mkv"),
            orion_stream(H2, "hd4k", 8, ["en"], {"premiumize": False, "realdebrid": False}, "Movie.2160p.mkv", 2e10),
            orion_stream(H3, "hd720", 2, ["de"], {}, "Movie.720p.mkv", 1e9),
            {"id": "h", "links": ["https://hoster/x"], "file": {"name": "hoster"}}]}})

    def test_magnet_helpers(self):
        self.assertEqual(models.hash_from_magnet("magnet:?xt=urn:btih:" + H1.upper() + "&dn=x"), H1)
        import base64
        b32 = base64.b32encode(bytes.fromhex(H2)).decode()
        self.assertEqual(models.hash_from_magnet("magnet:?xt=urn:btih:" + b32), H2)

    def test_pick_file(self):
        files = [{"name": "Show.S01E01.mkv", "size": 5}, {"name": "Show.S01E02.mkv", "size": 6}, {"name": "Show.S01E12.mkv", "size": 9},
                 {"name": "sample.mkv", "size": 99}, {"name": "x.nfo", "size": 1}]
        self.assertEqual(models.pick_file(files, 1, 2)["name"], "Show.S01E02.mkv")
        self.assertEqual(models.pick_file(files, 1, 1)["name"], "Show.S01E01.mkv")
        self.assertIsNone(models.pick_file(files, 2, 1))
        self.assertEqual(models.pick_file(files)["name"], "Show.S01E12.mkv")
        self.assertEqual(models.pick_file([{"name": "a/1x03 title.mp4", "size": 1}, {"name": "a/1x04.mp4", "size": 2}], 1, 3)["name"], "a/1x03 title.mp4")

    def test_find_streams_merges_cache_and_filters(self):
        self.s.update({"pm_key": "p", "rd_token": "r", "tb_key": "t"})
        self.orion()
        self.fake.on("POST", "/cache/check", lambda u, p, d, j: {"status": "success", "response": [h == H2 for h in d["items[]"]]})
        self.fake.on("GET", "/torrents/checkcached", {"success": True, "data": [{"hash": H3}]})
        streams = self.app.find_streams(self.item)
        self.assertEqual(len(streams), 3)
        by = dict((s.hash, s) for s in streams)
        self.assertEqual(by[H1].cached_on(self.app.provider_keys()), ["realdebrid"])
        self.assertEqual(by[H2].cached_on(self.app.provider_keys()), ["premiumize"])
        self.assertEqual(by[H3].cached_on(self.app.provider_keys()), ["torbox"])
        body = self.fake.calls[0][3]
        self.assertEqual(body["idimdb"], "0063350"); self.assertEqual(body["type"], "movie")
        keys = self.app.provider_keys()
        f = models.StreamFilter(True, "any", "any", "any")
        self.assertEqual([s.hash for s in f.apply(streams, keys)], [H2, H1, H3])
        self.assertEqual([s.hash for s in models.StreamFilter(True, "hd1080", "any", "any").apply(streams, keys)], [H1])
        self.assertEqual([s.hash for s in models.StreamFilter(True, "any", "5.1", "any").apply(streams, keys)], [H2, H1])
        self.assertEqual([s.hash for s in models.StreamFilter(True, "any", "any", "nl").apply(streams, keys)], [H1])
        self.assertEqual([s.hash for s in models.StreamFilter(True, "any", "any", "any").apply(streams, ["torbox"])], [H3])
        self.assertEqual(len(models.StreamFilter(False, "any", "any", "any").apply(streams, [])), 3)

    def test_orion_no_streams(self):
        self.s.update({"pm_key": "p"})
        self.fake.on("POST", "api.orionoid.com", {"result": {"status": "error", "type": "streammissing", "message": "none"}})
        self.assertEqual(self.app.find_streams(self.item), [])

    def test_play_premiumize_and_not_cached(self):
        self.s.update({"pm_key": "p"})
        s = models.Stream(hash=H1, magnet="magnet:?xt=urn:btih:" + H1, cached={"premiumize": True})
        self.fake.on("POST", "/transfer/directdl", {"status": "success", "content": [
            {"path": "M/sample.mkv", "size": 1, "link": "https://x/s"}, {"path": "M/movie.mkv", "size": 100, "link": "https://x/m"}]})
        url, prov = self.app.play(s)
        self.assertEqual((url, prov.key), ("https://x/m", "premiumize"))
        with self.assertRaises(NotCached):
            self.app.play(models.Stream(hash=H2, magnet="m", cached={"premiumize": False}))

    def test_realdebrid_resolve_and_notready(self):
        self.s.update({"rd_token": "r"})
        state = {"status": "waiting_files_selection"}
        self.fake.on("POST", "/torrents/addMagnet", {"id": "T1"})
        def info(u, p, d, j):
            return {"status": state["status"], "progress": 3, "files": [{"id": 1, "path": "/S01E01.mkv", "bytes": 5, "selected": 0},
                    {"id": 2, "path": "/S01E02.mkv", "bytes": 5, "selected": 1}], "links": ["https://rd/l"] if state["status"] == "downloaded" else []}
        self.fake.on("GET", "/torrents/info/T1", info)
        def select(u, p, d, j):
            self.assertEqual(d["files"], "2"); state["status"] = state["next"]; return None
        self.fake.on("POST", "/torrents/selectFiles/T1", select)
        self.fake.on("POST", "/unrestrict/link", {"download": "https://dl/file.mkv"})
        state["next"] = "downloaded"
        s = models.Stream(hash=H1, magnet="magnet:?xt=urn:btih:" + H1, cached={"realdebrid": True})
        self.assertEqual(self.app.play(s, 1, 2)[0], "https://dl/file.mkv")
        state.update(status="waiting_files_selection", next="queued")
        with self.assertRaises(NotReady):
            self.app.play(s, 1, 2)
        self.assertFalse(s.cached["realdebrid"])

    def test_torbox_alldebrid_debridlink(self):
        self.s.update({"tb_key": "t", "ad_key": "a", "dl_key": "d"})
        self.fake.on("POST", "/torrents/createtorrent", {"success": True, "data": {"torrent_id": 7}})
        self.fake.on("GET", "/torrents/mylist", {"success": True, "data": {"download_finished": True, "files": [{"id": 3, "name": "m.mkv", "size": 9}]}})
        self.fake.on("GET", "/torrents/requestdl", lambda u, p, d, j: {"success": True, "data": "https://tb/%s/%s" % (p["torrent_id"], p["file_id"])})
        self.fake.on("POST", "/magnet/upload", {"status": "success", "data": {"magnets": [{"id": 5, "ready": True}]}})
        self.fake.on("POST", "/magnet/files", {"status": "success", "data": {"magnets": [{"id": "5", "files": [
            {"n": "Pack", "e": [{"n": "a.S02E03.mkv", "s": 4, "l": "https://ad/a"}, {"n": "a.S02E04.mkv", "s": 4, "l": "https://ad/b"}]}]}]}})
        self.fake.on("GET", "/link/unlock", lambda u, p, d, j: {"status": "success", "data": {"link": p["link"] + "/unlocked"}})
        self.fake.on("POST", "/seedbox/add", {"success": True, "value": {"id": "x", "downloadPercent": 100, "files": [
            {"name": "m.mkv", "size": 5, "downloadUrl": "https://dl/m", "downloadPercent": 100}]}})
        s = models.Stream(hash=H1, magnet="magnet:?xt=urn:btih:" + H1)
        self.assertEqual(self.app.play(s, provider_key="torbox")[0], "https://tb/7/3")
        self.assertEqual(self.app.play(s, 2, 4, provider_key="alldebrid")[0], "https://ad/b/unlocked")
        self.assertEqual(self.app.play(s, provider_key="debridlink")[0], "https://dl/m")
        self.assertIn("TorBox", self.app.send(s, "torbox"))

    def test_provider_priority(self):
        self.s.update({"pm_key": "p", "rd_token": "r", "tb_key": "t", "provider_priority": "torbox,realdebrid"})
        self.assertEqual(self.app.provider_keys(), ["torbox", "realdebrid", "premiumize"])

    def test_trakt_watchlist(self):
        self.s.update({"trakt_client_id": "c", "trakt_client_secret": "s", "trakt_access": "tok"})
        self.fake.on("GET", "/sync/watchlist/movies", [{"movie": {"title": "A", "year": 2020, "ids": {"tmdb": 11, "imdb": "tt1"}}}])
        self.fake.on("GET", "/sync/watchlist/shows", [])
        self.fake.on("POST", "/sync/watchlist/remove", {})
        self.fake.on("POST", "/sync/watchlist", {})
        self.fake.on("POST", "/sync/history", {})
        t = self.app.trakt
        self.assertTrue(t.in_watchlist({"kind": "movie", "tmdb": 11}))
        show = {"kind": "show", "tmdb": 22}
        self.assertFalse(t.in_watchlist(show))
        t.set_watchlist(show, True); self.assertTrue(t.in_watchlist(show))
        self.assertEqual(self.fake.calls[-1][4], {"shows": [{"ids": {"tmdb": 22}}]})
        t.set_watchlist(show, False); self.assertFalse(t.in_watchlist(show))
        t.mark_watched(show, 2, 5)
        self.assertEqual(self.fake.calls[-1][4]["shows"][0]["seasons"], [{"number": 2, "episodes": [{"number": 5}]}])
        self.assertEqual(self.fake.calls[-1][5]["Authorization"], "Bearer tok")

    def test_trakt_link_without_secret(self):
        # Trakt apps created since Oct 2026 have only a client ID (PKCE); device login must not need a secret
        self.s.update({"trakt_client_id": "c"})
        t = self.app.trakt
        self.assertTrue(t.has_app())
        self.fake.on("POST", "/oauth/device/code", {"device_code": "dev", "user_code": "ABCD1234",
                                                     "verification_url": "https://trakt.tv/activate", "interval": 5, "expires_in": 600})
        self.fake.on("POST", "/oauth/device/token", {"access_token": "acc", "refresh_token": "ref", "created_at": 1, "expires_in": 10})
        self.fake.on("POST", "/oauth/token", {"access_token": "acc2", "refresh_token": "ref2", "created_at": 9e9, "expires_in": 10})
        state = t.auth_start()
        self.assertEqual(state["code"], "ABCD1234")
        self.assertTrue(t.auth_poll(state))
        self.assertEqual(self.fake.calls[-1][4], {"code": "dev", "client_id": "c"})
        self.assertTrue(t.configured())
        t._headers()  # token expired -> refresh, still without a secret
        self.assertEqual(self.fake.calls[-1][4], {"refresh_token": "ref", "redirect_uri": "urn:ietf:wg:oauth:2.0:oob",
                                                  "grant_type": "refresh_token", "client_id": "c"})
        self.assertEqual(self.s.get("trakt_access"), "acc2")

    def test_torrentio_fallback_maybe_and_https_only(self):
        # no Orion keys -> auto uses Torrentio; RD has no cache check -> "maybe", and Play tries it
        self.s.update({"orion_app_key": "", "orion_user_key": "", "rd_token": "r"})
        self.assertEqual(self.app.missing_setup(), [])
        self.assertIs(self.app.stream_source(), self.app.torrentio)
        self.fake.on("GET", "torrentio.strem.fun/stream/movie/tt0063350.json", {"streams": [
            {"name": "Torrentio\n4k HDR", "title": "Movie 1994 2160p BluRay x265 DDP5.1\n\U0001f464 100 \U0001f4be 6.91 GB \u2699\ufe0f YTS\n\U0001f1ec\U0001f1e7 / \U0001f1f3\U0001f1f1",
             "infoHash": H1.upper(), "fileIdx": 0, "behaviorHints": {"filename": "Movie.2160p.mkv"}},
            {"name": "Torrentio\n1080p", "title": "Movie.1994.1080p.WEB.h264\n\U0001f464 0 \U0001f4be 900 MB \u2699\ufe0f 1337x",
             "infoHash": H2, "fileIdx": 1},
            {"name": "Torrentio\nhoster", "title": "no hash"}]})
        streams = self.app.find_streams(self.item)
        self.assertEqual([s.hash for s in streams], [H1, H2])
        a, b = streams
        self.assertEqual((a.quality, a.seeds, a.size, a.source, a.languages, a.video_codec, a.channels, a.audio_codec),
                         ("hd4k", 100, 6.91e9, "YTS", ["en", "nl"], "h265", 6, "eac3"))
        self.assertEqual((b.quality, b.size, b.video_codec), ("hd1080", 9e8, "h264"))
        self.assertTrue(a.magnet.startswith("magnet:?xt=urn:btih:" + H1))
        keys = self.app.provider_keys()
        self.assertEqual(a.maybe_on(keys), ["realdebrid"])
        self.assertEqual(len(models.StreamFilter(True, "any", "any", "any").apply(streams, keys)), 2)  # cached-only keeps "maybe"
        # Play: RD resolves to an https link -> played; a plain http link would be refused
        from unittest import mock
        from DebridFlix.core.debrid import RealDebrid
        with mock.patch.object(RealDebrid, "resolve", lambda self, magnet, s=None, e=None: "https://rd/file.mkv"):
            url, prov = self.app.play(a)
            self.assertEqual((url, prov.key), ("https://rd/file.mkv", "realdebrid"))
        for bad in ("http://rd/file.mkv", a.magnet):
            with mock.patch.object(RealDebrid, "resolve", lambda self, magnet, s=None, e=None, bad=bad: bad):
                with self.assertRaises(ProviderError):
                    self.app.play(a)

    def test_torrentio_subtitle_flag_lists_are_not_audio(self):
        from DebridFlix.core.torrentio import parse_torrentio_stream
        many = " / ".join(["🇬🇧", "🇯🇵", "🇮🇹", "🇪🇸", "🇫🇷", "🇩🇪", "🇳🇱", "🇵🇱"])  # real reply: 20+ subtitle flags
        s = parse_torrentio_stream({"infoHash": H1, "title": "Movie 2026 576p WEBRip x265-SSN\n💾 1.7 GB\n" + many})
        self.assertEqual(s.languages, [])  # unknown -> counts as English, not as German audio
        s = parse_torrentio_stream({"infoHash": H1, "title": "Movie.2026.German.DL.1080p\n💾 4 GB\n" + many})
        self.assertEqual(s.languages, ["de", "en"])  # the release name still counts
        s = parse_torrentio_stream({"infoHash": H1, "title": "Movie 2026 1080p\n💾 4 GB\n🇩🇪 / 🇬🇧"})
        self.assertEqual(sorted(s.languages), ["de", "en"])  # a short list is the audio

    def test_torrentio_balance_and_series_path(self):
        from DebridFlix.core import torrentio
        mk = lambda q, i: models.Stream(hash="%040d" % i, quality=q)
        out = torrentio.balance([mk("hd4k", i) for i in range(5)] + [mk("hd1080", 10 + i) for i in range(3)] + [mk("hd720", 20)], 4)
        self.assertEqual([s.quality for s in out], ["hd4k", "hd1080", "hd720", "hd4k"])
        self.fake.on("GET", "torrentio.strem.fun", {"streams": []})
        self.assertEqual(torrentio.Torrentio(self.s).streams("show", "tt0903747", 1, 2), [])
        self.assertIn("/stream/series/tt0903747:1:2.json", self.fake.calls[-1][1])
        self.s.set("stream_source", "orion")
        self.s.update({"orion_app_key": "", "orion_user_key": ""})
        self.assertTrue(any("Orion" in m for m in self.app.missing_setup()))

    def test_device_detect_from_proc(self):
        # the user's box: sf8008 (Hi3798MV200) can output 2160p, the Full HD TV reports up to 1080p
        from DebridFlix.core import device
        files = {device.PREFERRED: "1080p 1080p50 720p 720p50 1080i 1080i50 480p 576p 1080p24 1080p25 1080p30 480i 576i",
                 device.CHOICES: "pal ntsc 480i 480p 576i 576p 720p50 720p 1080i50 1080i 1080p50 1080p 2160p25 2160p50 2160p",
                 device.CHIPSET: "3798mv200"}
        from unittest import mock
        with mock.patch.object(device, "_read", lambda p: files.get(p, "")):
            d = device.detect()
        self.assertEqual(d, {"max_quality": "hd1080", "av1": False, "dv": False, "chipset": "3798mv200"})
        files[device.PREFERRED] = "2160p 1080p"
        with mock.patch.object(device, "_read", lambda p: files.get(p, "")):
            self.assertEqual(device.detect()["max_quality"], "hd4k")
        self.assertEqual(device.detect()["max_quality"], "")  # off-box: unknown = no limit

    def test_device_codec_override(self):
        # router relay: no /proc/stb, so detection says "anything goes"; the TV's limits come from the settings
        from DebridFlix.core.device import DeviceLimits
        off_box = {"max_quality": "", "av1": True, "dv": True}
        self.s.update({"hide_unplayable": True, "max_resolution": "hd1080", "allow_av1": "no", "allow_dv": "no"})
        lim = DeviceLimits.from_settings(self.s, off_box)
        self.assertEqual((lim.max_quality, lim.av1, lim.dv), ("hd1080", False, False))
        self.s.update({"allow_av1": "yes", "allow_dv": "auto"})
        lim = DeviceLimits.from_settings(self.s, {"av1": False, "dv": False})
        self.assertEqual((lim.av1, lim.dv), (True, False))

    def test_device_limits_hide_unplayable(self):
        from DebridFlix.core.device import DeviceLimits
        self.s.update({"hide_unplayable": True, "max_resolution": "auto", "max_bitrate": "15"})
        box = {"max_quality": "hd1080", "av1": False, "dv": False}
        lim = DeviceLimits.from_settings(self.s, box)
        S = lambda name, q="hd1080", size=4e9, codec="": models.Stream(name=name, quality=q, size=size, video_codec=codec)
        self.assertEqual(lim.allows(S("Movie.1080p.WEB-DL.x264.mkv"), 120), (True, ""))
        self.assertEqual(lim.allows(S("Movie.2160p.WEB.mkv", "hd4k"), 120), (False, "resolution"))
        self.assertEqual(lim.allows(S("Movie.1080p.AV1.mkv", codec="av1"), 120), (False, "AV1"))
        self.assertEqual(lim.allows(S("Movie.1080p.DV.mkv"), 120), (False, "Dolby Vision"))
        self.assertEqual(lim.allows(S("Movie.1080p.DV.HDR10.mkv"), 120), (True, ""))  # hybrid: HDR10 fallback
        self.assertEqual(lim.allows(S("Movie.1080p.DVDRip.mkv"), 120), (True, ""))  # "DVD" is not Dolby Vision
        self.assertEqual(lim.allows(S("Movie.1080p.Remux.mkv", size=3e10), 120), (False, "bitrate"))  # ~33 Mbit/s
        self.assertEqual(lim.allows(S("Show.S01E02.1080p.mkv", size=2e9), 45, True), (True, ""))   # ~6 Mbit/s
        self.assertEqual(lim.allows(S("Show.S01.1080p.Pack", size=5e10), 45, True), (True, ""))  # pack: size not per episode
        self.s.update({"max_resolution": "hd4k", "max_bitrate": "any"})
        self.assertEqual(DeviceLimits.from_settings(self.s, box).allows(S("x.2160p", "hd4k", 6e10), 120), (True, ""))
        self.s.set("hide_unplayable", False)
        self.assertEqual(DeviceLimits.from_settings(self.s, box).allows(S("x.AV1", "hd8k", 1e12, "av1")), (True, ""))

    def test_find_streams_drops_unplayable_before_balancing(self):
        self.s.update({"orion_app_key": "", "orion_user_key": "", "rd_token": "r",
                       "hide_unplayable": True, "max_resolution": "hd1080", "max_bitrate": "15"})
        self.app._detected = {"max_quality": "hd1080", "av1": False, "dv": False}
        raw = lambda h, title: {"name": "Torrentio", "title": title, "infoHash": h}
        self.fake.on("GET", "torrentio.strem.fun", {"streams": [
            raw(H1, "Movie.2160p.Remux\n\U0001f4be 60 GB"), raw(H2, "Movie.1080p.BluRay.x264\n\U0001f4be 9 GB"),
            raw(H3, "Movie.1080p.AV1\n\U0001f4be 2 GB"), raw("d" * 40, "Movie.720p.WEB\n\U0001f4be 1.5 GB")]})
        item = dict(self.item, runtime=120)
        streams = self.app.find_streams(item)
        self.assertEqual([s.hash for s in streams], [H2, "d" * 40])
        self.assertEqual(self.app.last_hidden, {"resolution": 1, "AV1": 1})
        # default: everything is listed, labelled with the reason, and smooth streams sort first
        self.s.set("hide_unplayable", False)
        streams = self.app.find_streams(dict(item))
        self.assertEqual(dict((s.hash, s.warning) for s in streams),
                         {H1: "resolution", H2: "", H3: "AV1", "d" * 40: ""})
        self.assertEqual(self.app.last_hidden, {})
        shown = models.StreamFilter(False).apply(streams, ["realdebrid"])
        self.assertEqual([s.warning for s in shown][:2], ["", ""])

    def test_german_translation_complete(self):
        # every _("...") literal, setup label, choice label and hint has a German and a Dutch text with the same placeholders
        import ast, glob, re
        from DebridFlix.core.i18n_de import DE
        from DebridFlix.core.i18n_nl import NL
        from DebridFlix.core.settings import SETUP_FIELDS, CHOICE_LABELS
        from DebridFlix.core.pairing import GROUPS, HELP, PHONE_LABELS, STATE_LABELS
        root = os.path.join(os.path.dirname(__file__), "..", "DebridFlix")
        wanted = set()
        for path in glob.glob(os.path.join(root, "**", "*.py"), recursive=True):
            for n in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_" and n.args:
                    if isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                        wanted.add(n.args[0].value)
        wanted |= set(f[0] for f in SETUP_FIELDS) | set(CHOICE_LABELS.values())
        wanted |= set(how for _url, how in HELP.values() if how)
        wanted |= set(g[1] for g in GROUPS) | set(g[2] for g in GROUPS if g[2]) | set(STATE_LABELS.values()) | set(PHONE_LABELS.values()) | {"Advanced"}
        wanted |= {"resolution", "AV1", "Dolby Vision", "bitrate"}
        spec = re.compile(r"%[-#0 +]*\d*(?:\.\d+)?[sdif%]")
        for table in (DE, NL):
            self.assertEqual(sorted(w for w in wanted if w not in table), [])
            for en, text in table.items():
                self.assertEqual(spec.findall(en), spec.findall(text), en)
            self.assertEqual(sorted(k for k in table if k not in wanted), [])  # no stale entries

    def test_language_switch_and_helpers(self):
        from DebridFlix.core import i18n
        self.assertEqual(i18n.resolve("auto", "de_DE"), "de")
        self.assertEqual(i18n.resolve("auto", "nl_NL"), "nl")
        self.assertEqual(i18n.resolve("auto", "fr_FR"), "en")
        self.assertEqual(i18n.resolve("en", "de_DE"), "en")
        self.s.set("ui_language", "auto")
        try:
            self.assertEqual(self.app.apply_language("de_DE"), "de")
            self.assertEqual(i18n._("Trending movies"), "Filme im Trend")
            self.assertEqual(i18n.tmdb_locale("auto"), "de-DE")
            self.assertEqual(i18n.tmdb_locale("en-US"), "en-US")
            self.assertEqual(self.app.rows()[0][0], "Filme im Trend")
            self.fake.on("GET", "themoviedb.org", {"results": []})
            self.app.tmdb.trending("movie")
            self.assertEqual(self.fake.calls[-1][2]["language"], "de-DE")
        finally:
            i18n.set_language("en")
        self.assertEqual(i18n._("Trending movies"), "Trending movies")

    def test_teen_rows(self):
        # ages 10-16: only titles rated <= 12 in BOTH the Netherlands and Germany, in the Dutch popularity order
        def discover(url, params, data, body):
            if params["certification_country"] == "NL":
                return {"total_pages": 1, "results": [{"id": 1, "title": "Harry"}, {"id": 2, "title": "Westworld"},
                                                      {"id": 3, "title": "Spider-Man"}]}
            return {"total_pages": 1, "results": [{"id": 3, "title": "Spider-Man"}, {"id": 1, "title": "Harry"}]}
        self.fake.on("GET", "/discover/movie", discover)
        self.assertEqual([i["title"] for i in self.app.tmdb.teens("movie")], ["Harry", "Spider-Man"])
        nl = [c[2] for c in self.fake.calls if c[2].get("certification_country") == "NL"][0]
        self.assertEqual((nl["certification"], nl["include_adult"]), ("9|12", "false"))
        self.assertIn("27", nl["without_genres"].split("|"))  # no horror
        titles = [t for t, _l in self.app.rows()]
        self.assertEqual(titles[-2:], ["Teens (10-16) - Movies", "Teens (10-16) - Series"])  # box: after the general rows
        self.assertEqual(self.app.rows(teens_first=True)[0][0], "Teens (10-16) - Movies")  # TV app: first

    def test_request_language_dutch(self):
        # the TV server answers in the TV's language; the box keeps its own, worker threads follow the request
        from DebridFlix.core import i18n
        i18n.set_language("de")
        try:
            with i18n.use_language("nl"):
                self.assertEqual(i18n._("Trending movies"), "Populaire films nu")
                self.assertEqual(i18n.tmdb_locale("auto"), "nl-NL")
                self.assertEqual(self.s.list("audio_languages"), ["nl", "en"])
                self.assertEqual(self.s.list("subtitle_languages"), ["nl", "en"])
                self.fake.on("GET", "themoviedb.org", {"id": 1, "title": "X"})
                self.fake.on("GET", "api.trakt.tv", [{"movie": {"title": "X", "ids": {"tmdb": 1, "imdb": "tt1"}}}])
                self.s.update({"trakt_client_id": "c", "trakt_access": "a", "trakt_expires": 2 ** 40})
                self.app.watchlist_items("movie")   # TMDB lookups run in a thread pool
                tmdb = [c for c in self.fake.calls if "themoviedb" in c[1]]
                self.assertEqual(tmdb[-1][2]["language"], "nl-NL")
                self.s.set("audio_languages", "nl")  # edited while Dutch: changes the Dutch value only
            with i18n.use_language("xx"):           # unknown: the box language
                self.assertEqual(i18n._("Trending movies"), "Filme im Trend")
            self.assertEqual(self.s.list("audio_languages"), ["de", "en"])  # German box: German dub first
            with i18n.use_language("nl"):
                self.assertEqual(self.s.list("audio_languages"), ["nl"])
        finally:
            i18n.set_language("en")

    def test_audio_languages_and_tracks(self):
        from DebridFlix.core.i18n import name_languages, audio_score, pick_track, lang_code
        self.assertEqual(name_languages("Movie.2020.German.DL.1080p.BluRay.x264"), ["de", "en"])
        self.assertEqual(name_languages("Movie.2020.GERMAN.1080p.WEB"), ["de"])
        self.assertEqual(name_languages("Movie.2020.1080p.WEB-DL.DDP5.1"), [])  # "WEB-DL" is not dual language
        self.assertEqual(name_languages("Movie 2020 ENG 1080p"), ["en"])
        self.assertEqual([lang_code(x) for x in ("eng", "ger", "deu", "English", "Deutsch", "en-US", "und")], ["en", "de", "de", "en", "de", "en", ""])
        self.assertEqual(audio_score([], ["en", "de"]), 0)        # untagged = English
        self.assertEqual(audio_score(["de"], ["en", "de"]), 1)
        self.assertEqual(audio_score(["fr"], ["en", "de"]), 2)
        self.assertEqual(pick_track(["deu", "eng"], ["en", "de"]), 1)
        self.assertEqual(pick_track(["ger", "fra"], ["en", "de"]), 0)
        self.assertIsNone(pick_track(["fra", "ita"], ["en", "de"]))
        # sorting: same tier -> English before German before others, even at lower quality
        mk = lambda h, q, langs: models.Stream(hash=h, quality=q, languages=langs, cached={"realdebrid": True})
        streams = [mk("g", "hd1080", ["de"]), mk("e", "hd720", []), mk("f", "hd1080", ["fr"]), mk("d", "hd720", ["de", "en"])]
        order = models.StreamFilter(True, "any", "any", "any", ["en", "de"]).apply(streams, ["realdebrid"])
        self.assertEqual([s.hash for s in order], ["e", "d", "g", "f"])  # e/d both have English (tie keeps order), then German

    def test_settings_save_only_changes_and_drop_legacy_defaults(self):
        import json as _json
        from DebridFlix.core.settings import Settings, DEFAULTS
        path = os.path.join(self.tmp, "legacy.json")
        with open(path, "w") as fh:  # what older versions wrote: every value, incl. the old defaults
            _json.dump(dict(DEFAULTS, subtitle_languages="nl,en", tmdb_language="en-US", subtitle_auto=False, tmdb_key="k"), fh)
        st = Settings(path)
        self.assertEqual(st.get("subtitle_languages"), "de,en")
        self.assertEqual(st.get("tmdb_language"), "auto")
        self.assertTrue(st.get("subtitle_auto"))  # old files said False only because it was the default then
        st.set("audio_languages", "de,en")
        stored = _json.load(open(path))
        self.assertEqual(stored, {"tmdb_key": "k", "audio_languages": "de,en", "version": 2})
        # after the update a user turns automatic subtitles off: that choice is kept
        st.set("subtitle_auto", False)
        self.assertFalse(Settings(path).get("subtitle_auto"))

    def test_tmdb_and_cached_browse(self):
        # home "cached only": one Orion search per poster, shared with opening the title later
        self.s.update({"pm_key": "p"})
        self.fake.on("GET", "/trending/movie/week", {"results": [{"id": 1, "title": "One", "release_date": "2020-01-01", "poster_path": "/a.jpg"},
                                                                 {"id": 2, "title": "Two"}, {"id": 3, "title": "Three"}]})
        for n in (1, 2, 3):
            self.fake.on("GET", "/movie/%d" % n, {"id": n, "title": "x", "imdb_id": "tt%d" % n})
        found = {"1": (H1, "One.2020.1080p.WEB.x264", []), "2": (H2, "Two.2020.German.DL.1080p.WEB.x264", []),
                 "3": (H3, "Three.2020.1080p.WEB.x264", ["de"])}
        self.fake.on("POST", "api.orionoid.com", lambda u, p, d, j: {"result": {"status": "success"}, "data": {"streams": [
            orion_stream(found[d["idimdb"]][0], "hd1080", 2, found[d["idimdb"]][2], {}, found[d["idimdb"]][1])]}})
        self.fake.on("POST", "/cache/check", lambda u, p, d, j: {"status": "success", "response": [h != H3 for h in d["items[]"]]})
        loader = self.app.rows()[0][1]
        self.assertEqual([i["title"] for i in self.app.load_row(loader)], ["One", "Two", "Three"])
        self.app.browse_cached_only = True
        self.assertEqual([i["title"] for i in self.app.load_row(loader)], ["One", "Two"])
        self.assertFalse([c for c in self.fake.calls if "torrentio" in c[1]])
        orion_calls = lambda: len([c for c in self.fake.calls if "orionoid" in c[1]])
        self.assertEqual(orion_calls(), 3)
        n = len(self.fake.calls)
        self.app.browse_audio = "de"   # German dub only: Two (German.DL, cached); Three is German but not cached
        self.assertEqual([i["title"] for i in self.app.load_row(loader)], ["Two"])
        self.app.browse_audio = ""
        self.app.load_row(loader)  # both modes served from the same disk cache
        self.assertEqual(len(self.fake.calls), n)
        self.app.find_streams({"kind": "movie", "tmdb": 2, "imdb": "tt2"})  # opening a title: no new Orion search
        self.assertEqual(orion_calls(), 3)

    def test_orion_findings_persist_compact_and_expire(self):
        from DebridFlix.core import orion as orion_mod
        self.s.update({"pm_key": "p"})
        self.fake.on("POST", "/cache/check", {"status": "success", "response": [True]})
        reply = {"result": {"status": "success"}, "data": {"streams": [
            orion_stream(H1, "hd1080", 6, ["de"], {"realdebrid": True}, "Movie.German.1080p.mkv")]}}
        self.fake.on("POST", "api.orionoid.com", reply)
        orion_calls = lambda: len([c for c in self.fake.calls if "orionoid" in c[1]])
        old = dict(self.item, year="2001")
        first = self.app.find_streams(dict(old))
        app2 = App(self.s)   # after a restart (new process): findings come from flash, not from Orion
        again = app2.find_streams(dict(old))
        self.assertEqual(orion_calls(), 1)
        self.assertEqual([(s.hash, s.languages, s.quality, s.channels, s.cached) for s in again],
                         [(s.hash, s.languages, s.quality, s.channels, s.cached) for s in first])
        self.assertTrue(again[0].magnet.startswith("magnet:?xt=urn:btih:" + H1))
        files = [os.path.join(b, f) for b, _d, fs in os.walk(os.path.join(self.tmp, "flash")) for f in fs]
        self.assertEqual(len(files), 1); self.assertLess(os.path.getsize(files[0]), 600)  # compact
        # lifetimes: old titles a week, new ones a day, "nothing found" 6 hours
        def age(path, seconds):
            data = json.load(open(path)); data["t"] -= seconds; json.dump(data, open(path, "w"))
        age(files[0], 3 * 86400)
        app2.find_streams(dict(old)); self.assertEqual(orion_calls(), 1)          # old title: still fresh
        app2.find_streams(dict(self.item, year=str(time.localtime().tm_year)))   # new title, 3 days: asked again
        self.assertEqual(orion_calls(), 2)
        self.assertEqual((orion_mod.TTL_OLD, orion_mod.TTL_NEW, orion_mod.TTL_EMPTY), (7 * 86400, 86400, 6 * 3600))

    def test_cache_size_limit(self):
        from DebridFlix.core.cache import DiskCache
        folder = os.path.join(self.tmp, "limited")
        cache = DiskCache(folder, max_bytes=3000)
        cache.PRUNE_EVERY = 1
        for n in range(20):
            cache.set("k%d" % n, "x" * 400)
            os.utime(cache._path("k%d" % n), (1000 + n, 1000 + n))  # distinct ages
        total = sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder))
        self.assertLessEqual(total, 3000)
        self.assertIsNotNone(cache.get("k19", 10 ** 10)); self.assertIsNone(cache.get("k0", 10 ** 10))  # oldest went first

    def test_trakt_rows_hidden_without_working_login(self):
        titles = lambda: [t for t, _l in self.app.rows()]
        self.assertNotIn("My watchlist - Movies", titles())            # not linked
        self.s.update({"trakt_client_id": "c", "trakt_access": "old", "trakt_expires": 2 ** 40})
        self.assertIn("My watchlist - Movies", titles())
        self.fake.on("GET", "api.trakt.tv", lambda u, p, d, j: (_ for _ in ()).throw(http.ApiError("HTTP 401", status=401)))
        with self.assertRaises(Exception):
            self.app.watchlist_items("movie")
        self.assertNotIn("My watchlist - Movies", titles())            # refused: hidden from now on

    def test_empty_list_explains_filters(self):
        self.s.update({"pm_key": "p", "filter_cached_only": True, "filter_language": "fr"})
        self.orion()
        self.fake.on("POST", "/cache/check", {"status": "success", "response": [True, False, False]})
        streams = self.app.find_streams(dict(self.item))
        shown = self.app.stream_filter().apply(streams, self.app.provider_keys())
        self.assertEqual(shown, [])
        hint = self.app.empty_hint(len(streams), len(shown))
        self.assertIn("None of the 3 streams found match your filters (Cached only: ON, Language: FR).", hint)
        self.assertIn("coloured buttons", hint)
        self.assertEqual(self.app.empty_hint(3, 1), "")                      # something shown: no hint
        self.app.last_hidden = {"bitrate": 4}
        self.assertIn("4 streams were hidden as too much for this box/TV", self.app.empty_hint(0, 0))
        self.app.last_hidden = {}
        self.s.update({"orion_user_key": ""})                                # nothing found, Torrentio only
        hint = self.app.empty_hint(0, 0)
        self.assertIn("Nothing was found for this title.", hint); self.assertIn("Orion user key", hint)

    NZB_FEED = (b'<?xml version="1.0"?><rss xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel>'
                b'<item><title>Movie.2020.German.DL.1080p.BluRay.x264-GRP</title><guid>g1</guid>'
                b'<enclosure url="https://idx.example/getnzb/1?apikey=K" length="8000000000" type="application/x-nzb"/>'
                b'<newznab:attr name="language" value="German - English"/><newznab:attr name="grabs" value="42"/></item>'
                b'<item><title>Movie.2020.2160p.WEB.DDP5.1.x265-GRP</title><guid>g2</guid>'
                b'<enclosure url="https://idx.example/getnzb/2?apikey=K" length="20000000000" type="application/x-nzb"/></item>'
                b'</channel></rss>')

    def test_usenet_search_sort_and_play(self):
        self.s.update({"pm_key": "p", "nzb_url": "idx.example/api", "nzb_key": "K", "filter_cached_only": True})
        self.orion()
        self.fake.on("POST", "/cache/check", {"status": "success", "response": [True, False, False]})
        self.fake.on("GET", "idx.example/api", self.NZB_FEED)
        streams = self.app.find_streams(dict(self.item, year="2020"))
        nzb = [x for x in streams if x.usenet]
        self.assertEqual([(x.quality, x.languages, x.seeds) for x in nzb], [("hd1080", ["de", "en"], 42), ("hd4k", [], 0)])
        search = [c for c in self.fake.calls if "idx.example/api" in c[1]][0]
        self.assertEqual((search[1], search[2]["t"], search[2]["imdbid"], search[2]["apikey"]), ("https://idx.example/api", "movie", "0063350", "K"))
        # German Usenet release first, then the cached English torrent; "cached only" keeps Usenet releases
        shown = models.StreamFilter(True, audio_preference=["de", "en"]).apply(streams, ["premiumize"])
        self.assertEqual(shown[0].name, "Movie.2020.German.DL.1080p.BluRay.x264-GRP")
        self.assertTrue(shown[1].cached_on(["premiumize"]))
        n = len(self.fake.calls); cached = self.app.find_streams(dict(self.item, year="2020"))   # indexer answer cached
        self.assertEqual(len([c for c in self.fake.calls[n:] if "idx.example" in c[1]]), 0)
        self.assertEqual([x.id for x in cached if x.usenet], [x.id for x in nzb])   # ids survive the cache (one per release)
        self.assertEqual(len(set(x.id for x in nzb)), 2)
        # play: the box fetches the NZB and uploads it to Premiumize, then follows the transfer
        german = shown[0]
        self.fake.on("GET", "idx.example/getnzb/1", b'<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"></nzb>')
        self.fake.on("POST", "/transfer/create", {"status": "success", "id": "T1", "name": "x"})
        state = {"status": "running", "progress": 0.4}
        self.fake.on("GET", "/transfer/list", lambda u, p, d, j: {"status": "success", "transfers": [
            dict(state, id="T1", folder_id="F1" if state["status"] == "finished" else None, file_id=None)]})
        with self.assertRaises(Pending) as ctx:
            self.app.play(german)
        upload = [c for c in self.fake.calls if c[1].endswith("/transfer/create")][-1]
        self.assertIn("src", upload[6]); self.assertTrue(upload[6]["src"][1].startswith(b"<?xml"))
        self.assertEqual(upload[2], {"apikey": "p"})
        self.assertEqual(ctx.exception.progress, 0.0)
        with self.assertRaises(Pending) as ctx:
            self.app.play(german)
        self.assertEqual(ctx.exception.progress, 0.4)
        state.update(status="finished", progress=1)
        self.fake.on("GET", "/folder/list", lambda u, p, d, j: {"status": "success", "content": (
            [{"type": "folder", "id": "F2", "name": "Movie"}, {"type": "file", "name": "info.nfo", "link": "https://x/nfo"}]
            if p["id"] == "F1" else
            [{"type": "file", "name": "movie.mkv", "size": 8e9, "link": "https://dl.premiumize.me/movie.mkv"},
             {"type": "file", "name": "sample.mkv", "size": 5e7, "link": "https://dl.premiumize.me/sample.mkv"}])})
        url, provider = self.app.play(german)
        self.assertEqual((url, provider.key), ("https://dl.premiumize.me/movie.mkv", "premiumize"))
        self.assertEqual(len([c for c in self.fake.calls if c[1].endswith("/transfer/create")]), 1)  # no second upload
        again = [x for x in self.app.find_streams(dict(self.item, year="2020")) if x.usenet]   # downloaded: plays at once
        self.assertEqual([x.cached.get("premiumize") for x in again], [True, None])

    def test_usenet_pages_and_junk(self):
        # newest first: the German release sits on page 3; part posts and mis-tagged titles are dropped
        self.s.update({"nzb_url": "https://idx.example", "nzb_key": "K"})
        def item(title, size=4e9):
            return ('<item><title>%s</title><guid>%s</guid><enclosure url="https://idx.example/nzb/%s" length="%d"/></item>'
                    % (title, title, abs(hash(title)), size))
        pages = {0: [item("Movie.2014.1080p.WEB.x264-A%d" % i) for i in range(100)],
                 100: [item('Movie - 2014 - German - [072/119] - "Movie.part068.rar"'), item("Other.Film.1987.German.DL.720p")]
                      + [item("Movie.2014.720p.WEB.x264-B%d" % i) for i in range(98)],
                 200: [item("Movie.2014.German.DL.1080p.BluRay.x264-GRP"), item("Movie.2014.German.DL.1080p.BluRay.x264-GRP")]}
        def api(url, params, data, json_body):
            body = "".join(pages[int(params.get("offset") or 0)])
            return ('<?xml version="1.0"?><rss xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel>'
                    '<newznab:response offset="%s" total="202"/>%s</channel></rss>' % (params.get("offset") or 0, body)).encode()
        self.fake.on("GET", "idx.example/api", api)
        found = self.app.usenet.streams("movie", imdb="tt1", year=2014)
        names = [x.name for x in found]
        self.assertEqual(names.count("Movie.2014.German.DL.1080p.BluRay.x264-GRP"), 1)   # page 3 reached, duplicate gone
        self.assertFalse([n for n in names if "part068" in n or "Other.Film" in n])
        self.assertEqual(len(found), 199)
        self.assertEqual(sorted(int(c[2].get("offset") or 0) for c in self.fake.calls if "idx.example/api" in c[1]), [0, 100, 200])

    def test_torznab_prowlarr_jackett(self):
        from DebridFlix.core.torznab import parse_torznab_item
        self.s.update({"pm_key": "p", "torznab_url": "192.168.1.5:9117/api/v2.0/indexers/all/results/torznab/api", "torznab_key": "J"})
        H4 = "d" * 40
        feed = ('<?xml version="1.0"?><rss xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel>'
                '<item><title>Movie.2020.German.DL.1080p.BluRay.x264-GRP</title><jackettindexer>GermanTracker</jackettindexer>'
                '<enclosure url="http://192.168.1.5:9117/dl/1.torrent" length="9000000000"/>'
                '<torznab:attr name="infohash" value="%s"/><torznab:attr name="seeders" value="12"/></item>'
                '<item><title>Movie.2020.1080p.WEB.x264</title><torznab:attr name="magneturl" value="magnet:?xt=urn:btih:%s&amp;dn=x"/></item>'
                '<item><title>Movie.2020.720p.only.a.torrent.file</title><link>http://192.168.1.5:9117/dl/3.torrent</link></item>'
                '</channel></rss>' % (H4, H1)).encode()
        self.fake.on("GET", "192.168.1.5:9117", feed)
        self.orion()
        self.fake.on("POST", "/cache/check", lambda u, p, d, j: {"status": "success", "response": [h == H4 for h in d["items[]"]]})
        streams = self.app.find_streams(dict(self.item, year="2020"))
        call = [c for c in self.fake.calls if "9117" in c[1]][0]
        self.assertEqual((call[1], call[2]["apikey"], call[2]["t"]), ("http://192.168.1.5:9117/api/v2.0/indexers/all/results/torznab/api", "J", "movie"))
        german = [x for x in streams if x.hash == H4][0]
        self.assertEqual((german.languages, german.seeds, german.source, german.cached["premiumize"]), (["de", "en"], 12, "GermanTracker", True))
        self.assertEqual([x.hash for x in streams].count(H1), 1)        # already found by Orion: listed once
        self.assertFalse([x for x in streams if "only.a.torrent" in x.name])  # no hash, no cache check: skipped
        self.assertTrue(german.magnet.startswith("magnet:?xt=urn:btih:" + H4))
        self.fake.routes = [r for r in self.fake.routes if "9117" not in r[1]]
        self.fake.on("GET", "192.168.1.5:9117", http.ApiError("Network error: refused"))
        self.s.update({"torznab_url": "192.168.1.5:9117/other/api"})
        streams = self.app.find_streams(dict(self.item, year="2020"))  # Jackett off: the rest still listed
        self.assertEqual(len(streams), 3); self.assertIn("refused", self.app.last_torznab_error)

    def test_usenet_errors_and_multipart(self):
        from DebridFlix.core.usenet import UsenetError
        self.s.update({"pm_key": "p", "nzb_url": "https://idx.example", "nzb_key": "bad"})
        self.fake.on("GET", "idx.example/api", b'<?xml version="1.0"?><error code="100" description="Incorrect user credentials"/>')
        with self.assertRaises(UsenetError) as ctx:
            self.app.usenet.check()
        self.assertIn("Incorrect user credentials", str(ctx.exception))
        self.orion()
        self.fake.on("POST", "/cache/check", {"status": "success", "response": [True, False, False]})
        streams = self.app.find_streams(dict(self.item))   # a broken indexer never hides the torrents
        self.assertEqual(len(streams), 3); self.assertIn("Incorrect user credentials", self.app.last_usenet_error)
        self.s.update({"pm_key": ""})                       # no Premiumize: no Usenet search at all
        self.assertFalse(self.app.usenet_ready())
        body, ctype = http.multipart({"folder_id": "7"}, {"src": ("a.nzb", b"<nzb/>", "application/x-nzb")})
        boundary = ctype.split("boundary=")[1]
        self.assertTrue(ctype.startswith("multipart/form-data"))
        self.assertIn(b'name="folder_id"\r\n\r\n7\r\n', body)
        self.assertIn(b'name="src"; filename="a.nzb"\r\nContent-Type: application/x-nzb\r\n\r\n<nzb/>\r\n', body)
        self.assertTrue(body.endswith(("--%s--\r\n" % boundary).encode()))

    def test_orion_phone_login(self):
        # replies as Orion sent them on 2026-11-29 (start, pending, invalid); the approved reply is a guess
        from DebridFlix.core.orion import OrionError, find_user_key
        self.s.update({"orion_user_key": ""})
        replies = {"start": {"result": {"status": "success", "type": "userauthinitialize"}, "data": {
                       "code": "HAN-8BH", "interval": 5, "expiration": 2 ** 40, "link": "https://auth.orionoid.com",
                       "direct": "https://auth.orionoid.com/HAN8BH"}},
                   "HAN-8BH": {"result": {"status": "success", "type": "userauthpending"}}}
        self.fake.on("POST", "api.orionoid.com", lambda u, p, d, j: replies[d.get("code", "start")])
        state = self.app.orion.auth_start()
        self.assertEqual((state["url"], state["code"], state["interval"], state["expires"]),
                         ("https://auth.orionoid.com/HAN8BH", "HAN-8BH", 5, 600))
        self.assertNotIn("keyuser", self.fake.calls[-1][3])   # no user key yet: only the app key is sent
        self.assertFalse(self.app.orion.auth_poll(state))
        # approved (shape seen live): a 128-char token; the user key comes from mode=user action=retrieve with that token
        replies["HAN-8BH"] = {"result": {"status": "success", "type": "userauthapprove"},
                              "data": {"user": {"id": "UID"}, "app": {"name": "DebridFlix"}, "token": "T" * 128}}
        replies["retrieve"] = {"result": {"status": "success"}, "data": {"key": "K" * 32, "type": "user", "requests": {
            "streams": {"daily": {"limit": 5000, "used": 10, "remaining": 4990}}}, "subscription": {"package": {"name": "Beginner"}}}}
        self.fake.on("POST", "api.orionoid.com", lambda u, p, d, j: replies["retrieve"] if d.get("action") == "retrieve"
                     else replies[d.get("code", "start")])
        self.fake.routes.insert(0, self.fake.routes.pop())
        self.assertTrue(self.app.orion.auth_poll(state))
        lookup = [c[3] for c in self.fake.calls if c[3] and c[3].get("action") == "retrieve"][-1]
        self.assertEqual((lookup["token"], "keyuser" in lookup), ("T" * 128, False))
        self.assertEqual(self.s.get("orion_user_key"), "K" * 32); self.assertTrue(self.app.orion.configured())
        self.assertEqual(self.app.orion.account(), "Beginner, 4990 of 5000 streams left today")
        replies["HAN-8BH"] = {"result": {"status": "error", "type": "userauthinvalid", "message": "The authentication code is invalid."}}
        with self.assertRaises(OrionError):
            self.app.orion.auth_poll(state)
        self.assertEqual(find_user_key({"user": {"key": "K" * 32}}), "K" * 32)
        self.assertEqual(find_user_key({"message": "x"}), "")
        from DebridFlix.core.pairing import code_in_url
        self.assertTrue(code_in_url("HAN-8BH", "https://auth.orionoid.com/HAN8BH"))

    def test_camera_copies_sort_last(self):
        german_cam = models.Stream(name="Avatar.2.2022.German.AC3.LD.TSRip.x264", kind="usenet", languages=["de"], quality="sd")
        german_tc = models.Stream(name="Avatar.2.2022.German.MD.HDTC.x264-MEGA", kind="usenet", languages=["de"])
        orion_cam = models.Stream(name="Hexed.2026.1080p.mkv", hash=H2, quality="cam1080", languages=["de"], cached={"premiumize": True})
        english = models.Stream(name="Avatar.2.2022.1080p.BluRay.x265", hash=H1, quality="hd1080", languages=["en"], cached={"premiumize": True})
        german = models.Stream(name="Avatar.2.2022.German.DL.720p.BluRay.x264", kind="usenet", languages=["de", "en"], quality="hd720")
        shown = models.StreamFilter(False, audio_preference=["de", "en"]).apply([german_cam, german_tc, orion_cam, english, german], ["premiumize"])
        self.assertEqual(shown[:2], [german, english])
        self.assertTrue(all(x.screener for x in shown[2:]))

    def test_hide_unplayable_is_opt_in(self):
        from DebridFlix.core.settings import DEFAULTS
        self.assertFalse(DEFAULTS["hide_unplayable"])

    def test_srt(self):
        text = "1\r\n00:00:01,000 --> 00:00:02,500\r\n<i>Hello</i>\r\nworld\r\n\r\n2\r\n00:00:05,000 --> 00:00:06,000\r\n{\\an8}Bye\r\n"
        track = subtitles.SubtitleTrack(subtitles.parse_srt(text))
        self.assertEqual(track.text_at(1500), "Hello\nworld"); self.assertEqual(track.text_at(3000), ""); self.assertEqual(track.text_at(5500), "Bye")
        track.delay_ms = 1000; self.assertEqual(track.text_at(6500), "Bye")
        self.assertEqual(subtitles.decode("caf\xe9".encode("cp1252")), "caf\xe9")

    def test_opensubtitles(self):
        self.s.update({"os_api_key": "k", "subtitle_languages": "nl,en"})
        self.fake.on("GET", "/subtitles", {"data": [
            {"attributes": {"language": "en", "release": "R1", "download_count": 50, "files": [{"file_id": 1}]}},
            {"attributes": {"language": "nl", "release": "R2", "download_count": 5, "files": [{"file_id": 2}]}}]})
        self.fake.on("POST", "/download", {"link": "https://os/file.srt"})
        self.fake.on("GET", "https://os/file.srt", b"1\n00:00:01,000 --> 00:00:02,000\nHoi\n")
        res = self.app.subs.search("tt0063350", 1, 2)
        self.assertEqual([r["file_id"] for r in res], [2, 1])
        self.assertEqual(self.fake.calls[0][2]["parent_imdb_id"], "63350")
        path = self.app.subs.download(res[0], self.app.subtitle_path())
        self.assertEqual(subtitles.SubtitleTrack.from_file(path).text_at(1500), "Hoi")
        self.assertFalse(any("strem.io" in c[1] for c in self.fake.calls))  # API had the first language: no backup call

    def test_subtitle_backup_without_key(self):
        # no OpenSubtitles key: the keyless Stremio add-on, German before English, other languages dropped
        self.s.update({"os_api_key": "", "subtitle_languages": "de,en"})
        self.fake.on("GET", "opensubtitles-v3.strem.io/subtitles/series/tt0903747:1:2.json", {"subtitles": [
            {"url": "https://subs5.strem.io/en/download/a", "lang": "eng", "subtitleFileName": "BB.S01E02.en.srt"},
            {"url": "https://subs5.strem.io/en/download/b", "lang": "spa"},
            {"url": "https://subs5.strem.io/en/download/c", "lang": "ger", "subtitleFileName": "BB.S01E02.de.srt"}]})
        self.fake.on("GET", "subs5.strem.io/en/download/c", "1\r\n00:00:05,590 --> 00:00:07,799\r\nBisher bei \"Breaking Bad\".\r\n".encode("utf-8"))
        self.assertTrue(self.app.subs.configured())
        res = self.app.subs.search("tt0903747", 1, 2)
        self.assertEqual([(r["language"], r["source"]) for r in res], [("de", "stremio"), ("en", "stremio")])
        path = self.app.subs.download(res[0], self.app.subtitle_path())
        self.assertEqual(subtitles.SubtitleTrack.from_file(path).text_at(6000), 'Bisher bei "Breaking Bad".')
        # with a key that fails (quota, outage): still the backup
        self.s.set("os_api_key", "k")
        self.fake.on("GET", "api.opensubtitles.com", http.ApiError("down", 503))
        self.assertEqual(self.app.subs.search("tt0903747", 1, 2)[0]["source"], "stremio")

    def test_settings_roundtrip(self):
        self.s.set("pm_key", "zzz")
        self.assertEqual(Settings(self.s.path).get("pm_key"), "zzz")
        self.assertEqual(oct(os.stat(self.s.path).st_mode & 0o777), "0o600")

if __name__ == "__main__":
    unittest.main()
