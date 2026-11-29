"""Drives the screens against stand-in Enigma2 classes. It checks our own logic, not Enigma2 itself."""
import os, sys, tempfile, types, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

class Inst(object):
    def __init__(self): self.calls = []
    def __getattr__(self, name): return lambda *a: self.calls.append((name, a))
class Widget(object):
    def __init__(self, text=""): self.text = text; self.visible = True; self.instance = Inst()
    def setText(self, t): self.text = t
    def getText(self): return self.text
    def show(self): self.visible = True
    def hide(self): self.visible = False
class MenuList(Widget):
    def __init__(self, lst, enableWrapAround=False, content=None): Widget.__init__(self); self.list = lst; self.index = 0; self.l = Inst()
    def setList(self, lst): self.list = lst; self.index = 0
    def getCurrent(self): return self.list[self.index] if self.list else None
    def invalidateCurrent(self): pass
class Screen(dict):
    def __init__(self, session): self.session = session; self.onLayoutFinish = []; self.onClose = []; self.closed = None; self._cb = None
    def show(self): pass
    def hide(self): pass
    def close(self, *args):
        self.closed = args
        for f in self.onClose: f()
        self.session.stack.remove(self)
        if self._cb: self._cb(*args)
class Session(object):
    def __init__(self): self.stack = []; self.nav = Inst(); self.answers = []
    def open(self, cls, *a, **k): return self.openWithCallback(None, cls, *a, **k)
    def openWithCallback(self, cb, cls, *a, **k):
        if cls.__name__ in ("ChoiceBox", "VirtualKeyBoard", "MessageBox"):
            self.dialogs.append((cls.__name__, a, k))
            if cb and cls.__name__ != "MessageBox": cb(self.answers.pop(0)(k) if self.answers else None)
            return None
        dlg = cls(self, *a, **k); dlg._cb = cb; self.stack.append(dlg)
        for f in dlg.onLayoutFinish:  # like Enigma2: anything that is not a bound method of the screen is exec()'d
            if getattr(f, "__self__", None) is not dlg: raise TypeError("exec() arg 1 must be a string, bytes or code object")
            f()
        return dlg
    def instantiateDialog(self, cls, *a): return cls(self, *a)
    def deleteDialog(self, d): pass
    dialogs = []
class Deferred(object):
    def __init__(self, func, a):
        try: self.ok, self.val = True, func(*a)
        except Exception as e: self.ok, self.val = False, types.SimpleNamespace(value=e)
    def addCallbacks(self, good, bad): (good if self.ok else bad)(self.val); return self
    def addErrback(self, bad): return self
def mod(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m
class Cfg(object):
    def __init__(self, default=None, **k): self.value = default
class MoviePlayer(Screen):
    def __init__(self, session, service): Screen.__init__(self, session); self.service = service; self.selected_subtitle = None; self.enabled = []
    def enableSubtitle(self, sub): self.selected_subtitle = sub; self.enabled.append(sub)  # InfoBarSubtitleSupport
class SRef(object):
    def __init__(self, t, f, path): self.type, self.path = t, path
    def setName(self, n): self.name = n
class MessageBox(object): TYPE_INFO = 1; TYPE_ERROR = 2
DESKTOP = types.SimpleNamespace(width=lambda: 1280, height=lambda: 720)  # GUI at 720p, like the real box
mod("enigma", ePoint=lambda x, y: (x, y), getDesktop=lambda i: types.SimpleNamespace(size=lambda: DESKTOP), eTimer=lambda: types.SimpleNamespace(callback=[], start=lambda *a: None, stop=lambda: None),
    eListboxPythonMultiContent=object(), gFont=lambda *a: a, RT_HALIGN_LEFT=0, RT_HALIGN_RIGHT=1, RT_VALIGN_CENTER=4, eServiceReference=SRef)
for n in ("twisted", "twisted.internet", "Components", "Screens", "Tools", "Plugins"): mod(n)
mod("twisted.internet.threads", deferToThread=lambda f, *a: Deferred(f, a)); sys.modules["twisted.internet"].threads = sys.modules["twisted.internet.threads"]
mod("Components.ActionMap", ActionMap=lambda ctx, actions, prio=0: actions)
mod("Components.Label", Label=Widget); mod("Components.Pixmap", Pixmap=Widget); mod("Components.MenuList", MenuList=MenuList)
mod("Components.MultiContent", MultiContentEntryText=lambda **k: k)
class CLS(object):
    def __init__(self, lst, session=None): self["config"] = MenuList(lst)
mod("Components.ConfigList", ConfigListScreen=CLS)
mod("Components.config", ConfigSelection=Cfg, ConfigText=Cfg, ConfigYesNo=Cfg, getConfigListEntry=lambda *a: a)
mod("Screens.Screen", Screen=Screen); mod("Screens.MessageBox", MessageBox=MessageBox)
mod("Screens.ChoiceBox", ChoiceBox=type("ChoiceBox", (), {})); mod("Screens.VirtualKeyBoard", VirtualKeyBoard=type("VirtualKeyBoard", (), {}))
mod("Screens.InfoBar", MoviePlayer=MoviePlayer); mod("Tools.LoadPixmap", LoadPixmap=lambda p: "PIX:" + p)
mod("Plugins.Plugin", PluginDescriptor=type("PluginDescriptor", (), {"WHERE_PLUGINMENU": 1, "WHERE_EXTENSIONSMENU": 2, "WHERE_SESSIONSTART": 3, "__init__": lambda self, **k: None}))

from DebridFlix.core import http
from DebridFlix.core.settings import Settings
from DebridFlix.core.service import App
from tests.test_core import Fake, orion_stream, H1, H2

class UiSmoke(unittest.TestCase):
    def test_point_scales_to_desktop(self):
        from DebridFlix.ui.common import point
        self.assertEqual(point(54, 444), (36, 296))  # 1920x1080 skin coordinates -> 1280x720 desktop pixels
        from DebridFlix.ui.common import scale
        self.assertEqual((scale(1460, 0), scale(80), scale(30)), (973, 53, 20))  # list columns, row height, font

    def setUp(self):
        tmp = tempfile.mkdtemp(); s = Settings(os.path.join(tmp, "c.json"))
        s.update({"cache_dir": tmp, "tmdb_key": "t", "orion_app_key": "a", "orion_user_key": "u", "pm_key": "p",
                  "trakt_client_id": "c", "trakt_client_secret": "s", "trakt_access": "tok", "os_api_key": "k"})
        self.fake = f = Fake(); self._orig = http.request; http.request = f
        movies = [{"id": i, "title": "Movie %d" % i, "release_date": "2021-01-01", "poster_path": "/p%d.jpg" % i, "vote_average": 7} for i in range(1, 13)]
        f.on("GET", "/sync/watchlist/movies", [{"movie": {"title": "Movie 1", "year": 2021, "ids": {"tmdb": 1}}}])
        f.on("GET", "/sync/watchlist/shows", [])
        f.on("POST", "/sync/watchlist", {}); f.on("POST", "/sync/history", {})
        f.on("GET", "/genre/movie/list", {"genres": [{"id": 28, "name": "Action"}]}); f.on("GET", "/genre/tv/list", {"genres": []})
        f.on("GET", "/trending/movie", {"results": movies}); f.on("GET", "/trending/tv", {"results": [{"id": 50, "name": "Show", "poster_path": "/s.jpg"}]})
        f.on("GET", "/search/multi", {"results": [dict(movies[2], media_type="movie"), {"id": 9, "media_type": "person"}]})
        f.on("GET", "/tv/50/season/1", {"episodes": [{"episode_number": 1, "name": "Pilot", "air_date": "2020-01-01"}, {"episode_number": 2, "name": "Two"}]})
        f.on("GET", "/tv/50", {"id": 50, "name": "Show", "external_ids": {"imdb_id": "tt50"}, "seasons": [{"season_number": 0, "name": "Specials"}, {"season_number": 1, "name": "Season 1", "episode_count": 2}]})
        f.on("GET", "/movie/", lambda u, p, d, j: {"id": 1, "title": "Movie 1", "imdb_id": "tt1", "genres": [{"name": "Action"}], "runtime": 100, "poster_path": "/p1.jpg"})
        f.on("GET", "image.tmdb.org", b"JPEG")
        f.on("GET", "api.themoviedb.org", {"results": []})
        f.on("POST", "api.orionoid.com", {"result": {"status": "success"}, "data": {"streams": [
            orion_stream(H1, "hd1080", 6, ["en"], {}, "Show.S01E02.1080p.mkv"), orion_stream(H2, "hd4k", 6, ["en"], {}, "Show.S01E02.2160p.mkv")]}})
        f.on("POST", "/cache/check", lambda u, p, d, j: {"status": "success", "response": [h == H1 for h in d["items[]"]]})
        f.on("POST", "/transfer/directdl", {"status": "success", "content": [{"path": "Show.S01E02.mkv", "size": 9, "link": "https://pm/file.mkv"}]})
        f.on("POST", "/transfer/create", {"status": "success", "id": "x"})
        f.on("GET", "/subtitles", {"data": [{"attributes": {"language": "nl", "release": "R", "download_count": 1, "files": [{"file_id": 4}]}}]})
        f.on("POST", "/download", {"link": "https://os/x.srt"}); f.on("GET", "https://os/x.srt", b"1\n00:00:01,000 --> 00:00:03,000\nHallo\n")
        self.app = App(s); self.session = Session(); Session.dialogs = []
    def tearDown(self): http.request = self._orig

    def test_full_flow(self):
        from DebridFlix import plugin
        self.assertEqual(len(plugin.Plugins()), 2)  # menu entry + TV server start hook
        from DebridFlix.ui.home import HomeScreen, COLS
        home = self.session.open(HomeScreen, self.app); act = home["actions"]
        self.assertEqual([r["title"] for r in home.rows][:3], ["My watchlist - Movies", "My watchlist - Series", "Trending movies"])
        self.assertEqual(home.rows[-1]["title"], "Movies - Action")
        self.assertEqual(home["title"].text, "Movie 1"); self.assertEqual(home["status"].text, "")
        self.assertTrue(home["p0_0"].visible); self.assertEqual(home.cells[(0, 0)], "/p1.jpg")
        act["down"](); act["down"]()
        self.assertIn("Trending movies", home["rowtitle0"].text); self.assertIn("Trending series", home["rowtitle1"].text)
        for _ in range(10): act["right"]()
        row = home.rows[home.row]; self.assertEqual((row["sel"], row["offset"]), (10, 10 - COLS + 1)); self.assertEqual(home["title"].text, "Movie 11")
        for _ in range(20): act["right"]()
        self.assertEqual(row["sel"], 11)
        self.session.answers = [lambda k: "movie"]; act["red"]()
        self.assertEqual(home.rows[0]["title"], "Search: movie"); self.assertEqual(home["title"].text, "Movie 3")
        act["green"]()  # watchlist toggle on Movie 3
        self.assertIn({"movies": [{"ids": {"tmdb": 3}}]}, [c[4] for c in self.fake.calls if c[1].endswith("/sync/watchlist")])
        act["yellow"](); self.assertTrue(self.app.browse_cached_only); act["yellow"]()  # English first: on / off only
        self.assertFalse(self.app.browse_cached_only)
        # a watchlist row whose Trakt call fails disappears instead of showing the error
        wl = [r for r in home.rows if r["watchlist"]]
        self.assertTrue(wl)
        count = len(home.rows)
        wl[0].update(items=None, loader=lambda: (_ for _ in ()).throw(Exception("Trakt: HTTP 401")))
        home.loadRow(wl[0])
        self.assertNotIn(wl[0], home.rows); self.assertEqual(len(home.rows), count - 1)
        # series: detail -> season -> episode -> streams -> play
        home.row = [r["title"] for r in home.rows].index("Trending series"); home.refresh()
        act["ok"](); detail = self.session.stack[-1]
        self.assertEqual([e[0] for e in detail["list"].list], ["Season 1   (2 episodes)", "Add to Trakt watchlist"])
        detail["actions"]["ok"](); self.assertEqual(len(detail["list"].list), 2)
        detail["list"].index = 1; detail["actions"]["ok"]()
        streams = self.session.stack[-1]
        self.assertEqual(streams["title"].text, "Show S01E02"); self.assertEqual(len(streams["list"].list), 1)
        self.assertIn("Cached only: ON", streams["key_red"].text)
        self.assertEqual(streams["empty"].text, "")
        self.app.s.set("filter_language", "fr"); streams.rebuild()   # nothing left: the screen says which filter to change
        self.assertEqual(streams["list"].list, [])
        self.assertIn("match your filters", streams["empty"].text); self.assertIn("Language: FR", streams["empty"].text)
        self.app.s.set("filter_language", "any"); streams.rebuild()
        self.assertEqual(streams["empty"].text, "")
        # Usenet: while Premiumize downloads, the status shows the progress and Play is asked again
        from DebridFlix.core.debrid import Pending
        real_play, calls = self.app.play, []
        def fake_play(stream, season=None, episode=None):
            calls.append(1)
            if len(calls) < 3:
                raise Pending("Premiumize is downloading the release from Usenet...", 0.25 * len(calls))
            return real_play(stream, season, episode)
        self.app.play = fake_play
        streams["actions"]["ok"]()
        self.assertIn("25%", streams["status"].text); self.assertTrue(streams.busy); self.assertIsNotNone(streams.waiting)
        streams.pollUsenet(); self.assertIn("50%", streams["status"].text)
        self.app.play = real_play; streams.waiting = None; streams.busy = False
        # MENU: options - switch "too much for this box" between shown (default) and hidden
        self.assertFalse(self.app.s.get("hide_unplayable"))
        self.session.answers = [lambda k: k["list"][-1]]; streams["actions"]["menu"]()
        self.assertEqual(Session.dialogs[-1][0], "ChoiceBox"); self.assertTrue(self.app.s.get("hide_unplayable"))
        self.session.answers = [lambda k: k["list"][-1]]; streams["actions"]["menu"]()
        self.assertFalse(self.app.s.get("hide_unplayable"))
        streams["actions"]["red"](); self.assertEqual(len(streams["list"].list), 2)
        streams["actions"]["green"](); self.assertEqual(len(streams["list"].list), 1); self.assertIn("4K", streams["key_green"].text)
        self.session.answers = [lambda k: k["list"][0]]; streams["actions"]["ok"]()  # 4K is not cached -> offer download
        self.assertEqual(Session.dialogs[-2][0], "ChoiceBox"); self.assertIn("Premiumize", streams["status"].text)
        for _ in range(4): streams["actions"]["green"]()
        streams["actions"]["red"](); streams["actions"]["ok"]()
        player = self.session.stack[-1]
        self.assertEqual((player.service.path, player.service.type, player.service.name), ("https://pm/file.mkv", 4097, "Show S01E02"))
        self.session.answers = [lambda k: k["list"][0], lambda k: k["list"][0]]
        player["debridflixActions"]["blue"]()
        self.assertEqual(player.track.text_at(2000), "Hallo")
        player.session.nav = types.SimpleNamespace(getCurrentService=lambda: types.SimpleNamespace(seek=lambda: types.SimpleNamespace(
            getPlayPosition=lambda: (0, 2000 * 90), getLength=lambda: (0, 2200 * 90))))
        player.subtitleTick(); self.assertEqual(player.overlay["text"].text, "Hallo")
        player.leavePlayer()
        self.assertEqual(self.fake.calls[-1][4]["shows"][0]["seasons"], [{"number": 1, "episodes": [{"number": 2}]}])
        self.assertIs(self.session.stack[-1], streams)
        streams["actions"]["cancel"](); detail["actions"]["cancel"](); detail["actions"]["cancel"]()
        self.assertIs(self.session.stack[-1], home)

    def test_german_screens_and_audio_track(self):
        from DebridFlix.core import i18n
        from DebridFlix.ui.home import HomeScreen
        from DebridFlix.ui.setup import SetupScreen
        self.app.s.set("ui_language", "auto")
        self.app.apply_language("de_DE")
        try:
            home = self.session.open(HomeScreen, self.app)
            self.assertEqual([r["title"] for r in home.rows][:3], ["Meine Watchlist - Filme", "Meine Watchlist - Serien", "Filme im Trend"])
            self.assertTrue(home.rows[0]["watchlist"])  # flag still set although the title is German
            self.assertEqual(home.rows[-1]["title"], "Filme - Action")
            self.assertIn("ROT Suche", home["hint"].text)
            # German box: YELLOW = cached only -> cached with German audio -> off
            home["actions"]["yellow"](); home["actions"]["yellow"]()
            self.assertEqual((self.app.browse_cached_only, self.app.browse_audio), (True, "de"))
            self.assertIn("Nur im Cache: AN, Ton Deutsch", home["hint"].text)
            home["actions"]["yellow"](); self.assertFalse(self.app.browse_cached_only)
            self.session.answers = [lambda k: "movie"]; home["actions"]["red"]()
            self.assertEqual(home.rows[0]["title"], "Suche: movie"); self.assertTrue(home.rows[0]["search"])
            setup = self.session.open(SetupScreen, self.app)
            self.assertEqual(setup["key_green"].text, "Speichern")
            home.row = [r["title"] for r in home.rows].index("Serien im Trend"); home.refresh()
            home["actions"]["ok"](); detail = self.session.stack[-1]
            self.assertEqual([e[0] for e in detail["list"].list][-1], "Zur Trakt-Watchlist hinzufügen")
            detail["actions"]["ok"](); detail["list"].index = 1; detail["actions"]["ok"]()
            streams = self.session.stack[-1]
            self.assertIn("Nur im Cache: AN", streams["key_red"].text)
            self.assertIn("Streams angezeigt", streams["status"].text)
            streams["actions"]["ok"](); player = self.session.stack[-1]
            # audio: tracks English, German -> German dub (index 1) is selected on a German box
            tracks = [types.SimpleNamespace(getLanguage=lambda: "eng", getDescription=lambda: "AC3"),
                      types.SimpleNamespace(getLanguage=lambda: "deu", getDescription=lambda: "AC3")]
            chosen = []
            audio = types.SimpleNamespace(getNumberOfTracks=lambda: 2, getTrackInfo=lambda i: tracks[i],
                                          getCurrentTrack=lambda: 0, selectTrack=chosen.append)
            self.session.nav = types.SimpleNamespace(getCurrentService=lambda: types.SimpleNamespace(audioTracks=lambda: audio))
            player.chooseAudio()
            self.assertEqual(chosen, [1])
        finally:
            i18n.set_language("en")

    def test_player_embedded_subtitles(self):
        from DebridFlix.ui.player import DebridFlixPlayer
        self.app.s.update({"subtitle_languages": "de,en", "subtitle_auto": True})
        de, en = (2, 3, 0, 0, "deu"), (2, 4, 0, 0, "eng")
        audio = types.SimpleNamespace(getNumberOfTracks=lambda: 1)
        sub = types.SimpleNamespace(getSubtitleList=lambda: [en, de])
        service = types.SimpleNamespace(audioTracks=lambda: audio, subtitle=lambda: sub)
        self.session.nav = types.SimpleNamespace(getCurrentService=lambda: service)
        item = {"kind": "show", "tmdb": 50, "imdb": "tt50", "title": "Show"}
        player = self.session.open(DebridFlixPlayer, SRef(4097, 0, "https://x"), self.app, item, 1, 2)
        before = len(self.fake.calls)
        player.chooseAudio()  # tracks known -> automatic subtitles
        self.assertEqual(player.enabled, [de])  # embedded German: first language, no download
        self.assertFalse([c for c in self.fake.calls[before:] if "subtitles" in c[1]])
        self.session.answers = [lambda k: k["list"][0]]; player.subtitleMenu()
        self.assertEqual([c[0] for c in Session.dialogs[-1][2]["list"]][:2], ["In the video: EN", "In the video: DE"])
        self.assertEqual(player.enabled[-1], en)
        # only English embedded, German online -> the online German subtitle wins
        sub.getSubtitleList = lambda: [en]
        self.fake.routes[:0] = [("GET", "strem.io/subtitles", {"subtitles": [{"url": "https://subs5.strem.io/de", "lang": "ger"}]}),
                                ("GET", "subs5.strem.io/de", b"1\n00:00:01,000 --> 00:00:03,000\nHallo\n")]  # before setUp's /subtitles
        self.app.s.set("os_api_key", "")
        player2 = self.session.open(DebridFlixPlayer, SRef(4097, 0, "https://x"), self.app, item, 1, 2)
        player2.chooseAudio()
        self.assertEqual(player2.track.text_at(2000), "Hallo"); self.assertEqual(player2.enabled, [])

    def test_player_no_subtitles_for_german_audio(self):
        from DebridFlix.ui.player import DebridFlixPlayer
        self.app.s.update({"audio_languages": "de,en", "subtitle_languages": "de,en", "subtitle_auto": True})
        de_sub = (2, 3, 0, 0, "deu")
        track = lambda code: types.SimpleNamespace(getLanguage=lambda: code, getDescription=lambda: "AC3")
        item = {"kind": "movie", "tmdb": 60, "imdb": "tt60", "title": "Film"}

        def play(codes):
            chosen = []
            audio = types.SimpleNamespace(getNumberOfTracks=lambda: len(codes), getTrackInfo=lambda i: track(codes[i]),
                                          getCurrentTrack=lambda: 0, selectTrack=chosen.append)
            service = types.SimpleNamespace(audioTracks=lambda: audio, subtitle=lambda: types.SimpleNamespace(getSubtitleList=lambda: [de_sub]))
            self.session.nav = types.SimpleNamespace(getCurrentService=lambda: service)
            player = self.session.open(DebridFlixPlayer, SRef(4097, 0, "https://x"), self.app, item)
            player.chooseAudio()
            return chosen, player.enabled

        self.assertEqual(play(["eng", "deu"]), ([1], []))   # German audio exists: picked, no subtitles
        self.assertEqual(play(["deu"]), ([], []))           # German only: no subtitles
        self.assertEqual(play(["eng", "fre"]), ([], [de_sub]))  # no German audio: English + German subtitles

    def test_setup(self):
        from DebridFlix.ui.setup import SetupScreen, DeviceAuthScreen
        from DebridFlix.core.settings import SETUP_FIELDS
        setup = self.session.open(SetupScreen, self.app)
        field = dict((k, e) for k, _kind, e in setup.fields)
        self.session.answers = [lambda k: " newkey "]; setup["config"].index = [k for _t, k, _kd, _c in SETUP_FIELDS].index("tmdb_key"); setup["debridflixSetupActions"]["ok"]()
        self.assertEqual(field["tmdb_key"].value, " newkey ")
        self.fake.on("GET", "/device/code", {"device_code": "D", "user_code": "ABCD", "interval": 5, "expires_in": 600, "verification_url": "https://real-debrid.com/device"})
        self.fake.on("GET", "/device/credentials", {"client_id": "cid", "client_secret": "sec"})
        self.fake.on("POST", "/oauth/v2/token", {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600})
        auth = self.session.open(DeviceAuthScreen, "RD", self.app.provider("realdebrid"), self.app.s.get("cache_dir"))
        self.assertIn("ABCD", auth["text"].text); self.assertTrue(auth["qr"].visible)  # QR opens the approval page
        self.assertTrue(os.path.exists(os.path.join(self.app.s.get("cache_dir"), "link_qr.png")))
        auth.poll()
        self.assertEqual(self.app.s.get("rd_token"), "AT"); self.assertEqual(auth.closed, (True,))
        setup.reloadForm(); self.assertEqual(field["rd_token"].value, "AT")
        self.s_trakt = self.app.s.update({"trakt_client_id": "c"})
        self.fake.on("POST", "/oauth/device/code", {"device_code": "D", "user_code": "TRK123", "interval": 5, "expires_in": 600,
                                                   "verification_url": "https://trakt.tv/activate"})
        trakt = self.session.open(DeviceAuthScreen, "Trakt", self.app.trakt, self.app.s.get("cache_dir"))
        self.assertIn("https://trakt.tv/activate/TRK123", trakt["text"].text); trakt["actions"]["cancel"]()
        setup["debridflixSetupActions"]["green"]()
        self.assertEqual(self.app.s.get("tmdb_key"), "newkey"); self.assertEqual(self.app.s.get("rd_token"), "AT")

    def test_pairing(self):
        import json, urllib.request, cv2, numpy as np
        from DebridFlix.core import qr
        from DebridFlix.ui.pair import PairScreen
        import DebridFlix.core.pairing as pairing
        pairing.local_ip = lambda: "127.0.0.1"
        screen = self.session.open(PairScreen, self.app)
        url = screen["url"].text
        self.assertTrue(url.startswith("http://127.0.0.1:")); self.assertTrue(screen["qr"].visible)
        img = cv2.imdecode(np.fromfile(os.path.join(self.app.s.get("cache_dir"), "pair_qr.png"), np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(cv2.QRCodeDetector().detectAndDecode(img)[0], url)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        page = opener.open(url, timeout=5).read().decode()
        self.assertIn("Real-Debrid API token", page); self.assertNotIn('value="p"', page); self.assertIn("saved - leave empty", page)
        self.assertEqual(opener.open(url + "logo.png", timeout=5).read()[:4], b"\x89PNG")
        with self.assertRaises(Exception): opener.open(url.replace(screen.server.token, "wrong"), timeout=5)
        body = "tb_key=TBKEY&pm_key=&subtitle_languages=de%2Cen&subtitle_auto=yes&tmdb_language=nl-NL&player_type=9999"
        reply = opener.open(urllib.request.Request(url + "save", data=body.encode()), timeout=5).read().decode()
        self.assertIn("Saved.", reply)
        s = self.app.s
        self.assertEqual((s.get("tb_key"), s.get("pm_key"), s.get("subtitle_languages"), s.get("subtitle_auto"), s.get("tmdb_language"), s.get("player_type")),
                         ("TBKEY", "p", "de,en", True, "nl-NL", "4097"))
        self.fake.on("GET", "/device/code", {"device_code": "D", "user_code": "WXYZ", "interval": 0, "expires_in": 60, "verification_url": "https://real-debrid.com/device"})
        self.fake.on("GET", "/device/credentials", {"client_id": "cid", "client_secret": "sec"})
        self.fake.on("POST", "/oauth/v2/token", {"access_token": "AT2", "refresh_token": "RT", "expires_in": 3600})
        import time as _t; real_sleep = _t.sleep; pairing.time.sleep = lambda n: real_sleep(0.05)
        try:
            opener.open(urllib.request.Request(url + "link/realdebrid", data=b""), timeout=5).read()
            for _ in range(40):
                status = json.loads(opener.open(url + "status", timeout=5).read())
                if status.get("realdebrid", {}).get("status") == "linked": break
                real_sleep(0.05)
        finally:
            pairing.time.sleep = real_sleep
        self.assertEqual(status["realdebrid"]["status"], "linked"); self.assertEqual(s.get("rd_token"), "AT2")
        screen.tick(); self.assertIn("Real-Debrid linked", screen["events"].text)
        # the step-by-step page: save one step over fetch, the key is checked right away
        def post(path, body):
            req = urllib.request.Request(url + path, data=body.encode(), headers={"X-Requested-With": "fetch"})
            return json.loads(opener.open(req, timeout=5).read())
        self.fake.on("GET", "/configuration", {"images": {}})
        res = post("save", "_group=catalog&tmdb_key=NEWKEY")
        self.assertEqual(res["check"], [{"ok": True, "text": "TMDB: the key works"}])
        self.assertEqual(s.get("tmdb_key"), "NEWKEY")
        self.assertEqual(res["state"]["groups"]["catalog"]["state"], "done")
        self.assertEqual(res["state"]["required"], [2, 2]); self.assertTrue(res["state"]["saved"]["tmdb_key"])
        self.assertNotIn("NEWKEY", json.dumps(res))  # secrets never travel back to the phone
        res = post("save", "_group=debrid")
        names = [p.name for p in self.app.providers()]
        self.assertEqual(len(res["check"]), len(names)); self.assertTrue(names)  # one line per configured service
        self.assertTrue(all(any(n in c["text"] for n in names) for c in res["check"]), res["check"])
        st = post("clear", "key=tb_key"); self.assertFalse(st["saved"]["tb_key"]); self.assertEqual(s.get("tb_key"), "")
        post("clear", "key=audio_languages"); self.assertTrue(s.get("audio_languages"))  # only secrets can be removed
        page = opener.open(url, timeout=5).read().decode()
        for text in ("Film and series catalogue", "Debrid service", "Stream search (Orion)", "Link Real-Debrid",
                     "https://www.themoviedb.org/settings/api", "Advanced", "All set!"):
            self.assertIn(text, page)
        self.assertNotIn("NEWKEY", page)
        screen.tick()
        self.assertEqual(screen["title"].text, "All set! Press OK to start browsing.")
        self.assertIn("Debrid service  -  done", screen["step1_done"].text); self.assertTrue(screen["step1_done"].visible)
        self.assertFalse(screen["step1_todo"].visible)
        screen["actions"]["cancel"](); self.assertEqual(screen.closed, (True,))
        # only looking at the page is no change: the setup form need not reload
        screen = self.session.open(PairScreen, self.app)
        opener.open(screen["url"].text, timeout=5).read(); screen.tick()
        self.assertIn("Phone connected", screen["events"].text)
        screen["actions"]["ok"](); self.assertEqual(screen.closed, (False,))

if __name__ == "__main__":
    unittest.main()
