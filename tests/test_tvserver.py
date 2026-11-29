"""The server for the Samsung TV app, called over real HTTP on 127.0.0.1 (internet side faked)."""
import json, os, sys, tempfile, unittest, urllib.error, urllib.request
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from DebridFlix.core import http, i18n, tvserver
from DebridFlix.core.service import App
from DebridFlix.core.settings import Settings
from tests.test_core import Fake, H1, H2

VIDEO = b"0123456789" * 1000  # 10 kB "film"


class FakeUpstream(object):
    """What urllib.request.urlopen returns for the debrid CDN (records the Range it was asked for)."""
    seen = []

    def __init__(self, request):
        FakeUpstream.seen.append((request.full_url, request.get_method(), request.headers.get("Range")))
        rng = request.headers.get("Range")
        if rng:
            start, end = [int(x) for x in rng.split("=")[1].split("-")]
            self.body, self.status = VIDEO[start:end + 1], 206
            self.headers = {"Content-Type": "video/x-matroska", "Content-Length": str(end - start + 1),
                            "Content-Range": "bytes %d-%d/%d" % (start, end, len(VIDEO)), "Accept-Ranges": "bytes"}
        else:
            self.body, self.status = VIDEO, 200
            self.headers = {"Content-Type": "video/x-matroska", "Accept-Ranges": "bytes"}  # no length: chunked
            if "with-length" in request.full_url:
                self.headers["Content-Length"] = str(len(VIDEO))

    def read(self, n):
        chunk, self.body = self.body[:n], self.body[n:]
        return chunk

    def close(self):
        pass


class TvServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.s = Settings(os.path.join(tmp, "c.json"))
        self.s.update({"cache_dir": tmp, "tmdb_key": "t", "pm_key": "p", "hide_unplayable": False, "filter_cached_only": False,
                       "subtitle_languages": "de,en"})
        self.fake = f = Fake(); self._orig = http.request; http.request = f
        movies = [{"id": i, "title": "Movie %d" % i, "release_date": "2021-01-01", "poster_path": "/p%d.jpg" % i, "vote_average": 7}
                  for i in range(1, 4)]
        f.on("GET", "/trending/movie", {"results": movies})
        f.on("GET", "/genre/movie/list", {"genres": [{"id": 28, "name": "Action"}]}); f.on("GET", "/genre/tv/list", {"genres": []})
        f.on("GET", "/movie/1", {"id": 1, "title": "Movie 1", "imdb_id": "tt1", "genres": [{"name": "Drama"}], "runtime": 100})
        f.on("GET", "torrentio.strem.fun/stream/movie/tt1.json", {"streams": [
            {"name": "Torrentio\n1080p", "title": "Movie.1080p.WEB.x264\n\U0001f464 50 \U0001f4be 2 GB ⚙️ YTS", "infoHash": H1},
            {"name": "Torrentio\n720p", "title": "Movie.720p.GERMAN.WEB\n\U0001f4be 1 GB", "infoHash": H2}]})
        f.on("POST", "/cache/check", lambda u, p, d, j: {"status": "success", "response": [h == H1 for h in d["items[]"]]})
        f.on("POST", "/transfer/directdl", {"status": "success", "content": [{"path": "Movie.mkv", "size": 9, "link": "https://cdn.example/film.mkv"}]})
        f.on("GET", "opensubtitles-v3.strem.io/subtitles/movie/tt1.json", {"subtitles": [{"url": "https://subs5.strem.io/x", "lang": "ger"}]})
        f.on("GET", "subs5.strem.io/x", "1\n00:00:01,000 --> 00:00:02,500\nHallo <i>Welt</i>\n".encode("utf-8"))
        f.on("GET", "api.themoviedb.org", {"results": []})
        self.app = App(self.s)
        self.server = tvserver.TvServer(self.app, port=0)
        self.server.start()
        self.base = "http://127.0.0.1:%d/t/%s/" % (self.server.port, self.server.token)

    def tearDown(self):
        self.server.stop()
        http.request = self._orig
        i18n.set_language("en")

    def get(self, path, headers=None, method="GET"):
        req = urllib.request.Request(self.base + path, headers=headers or {}, method=method)
        with urllib.request.urlopen(req, timeout=10) as reply:
            body = reply.read()
            return reply.status, dict(reply.headers), (json.loads(body) if reply.headers.get("Content-Type", "").startswith("application/json") else body)

    def test_access_needs_token_and_lan(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen("http://127.0.0.1:%d/t/wrong/api/home" % self.server.port, timeout=10)
        self.assertEqual(ctx.exception.code, 403)
        self.assertTrue(len(self.s.get("tv_token")) >= 12)  # made once and stored
        self.assertTrue(tvserver.is_lan("192.168.1.28")); self.assertTrue(tvserver.is_lan("127.0.0.1"))
        self.assertFalse(tvserver.is_lan("77.232.87.232")); self.assertFalse(tvserver.is_lan("nonsense"))

    def test_home_row_detail(self):
        status, _h, home = self.get("api/home")
        self.assertEqual([r["title"] for r in home["rows"]][:3], ["Teens (10-16) - Movies", "Teens (10-16) - Series", "Trending movies"])
        self.assertEqual(home["rows"][-1]["title"], "Movies - Action")
        _s, _h, home_nl = self.get("api/home?lang=nl")  # the TV's language, per request
        self.assertEqual(home_nl["rows"][2]["title"], "Populaire films nu")
        _s, _h, row = self.get("api/row?i=2")
        self.assertEqual(row["items"][0]["title"], "Movie 1")
        self.assertEqual(row["items"][0]["poster"], "https://image.tmdb.org/t/p/w154/p1.jpg")
        _s, _h, detail = self.get("api/detail?kind=movie&tmdb=1")
        self.assertEqual((detail["item"]["imdb"], detail["item"]["runtime"], detail["seasons"]), ("tt1", 100, []))

    def test_streams_play_and_relay(self):
        _s, _h, res = self.get("api/streams?kind=movie&tmdb=1&imdb=tt1&title=Movie%201&runtime=100")
        self.assertEqual((res["source"], res["total"], res["cached"], res["hidden"]), ("Torrentio", 2, 1, 0))
        first, second = res["streams"]
        self.assertEqual((first["quality"], first["size"], first["badge"], first["services"]), ("1080p", "1.9 GB", "cached", "PM"))
        self.assertEqual((second["languages"], second["badge"]), ("DE", "none"))  # GERMAN tag, not cached: listed after
        self.assertEqual(res["empty_hint"], "")
        self.s.set("filter_language", "fr")   # nothing in French: the TV says which filter and where to change it
        _s, _h, res = self.get("api/streams?kind=movie&tmdb=1&imdb=tt1&title=Movie%201&runtime=100")
        self.assertEqual(res["streams"], [])
        self.assertIn("Language: FR", res["empty_hint"]); self.assertIn("stream list on the box", res["empty_hint"])
        self.s.set("filter_language", "any")
        _s, _h, played = self.get("api/play?id=" + first["id"])
        self.assertEqual(played["provider"], "Premiumize")
        self.assertTrue(played["video"].startswith("v/"))
        FakeUpstream.seen = []
        with mock.patch.object(tvserver, "_open", FakeUpstream):
            status, headers, body = self.get(played["video"], {"Range": "bytes=10-19"})
            self.assertEqual((status, body, headers["Content-Range"]), (206, VIDEO[10:20], "bytes 10-19/10000"))
            self.assertEqual(FakeUpstream.seen[-1], ("https://cdn.example/film.mkv", "GET", "bytes=10-19"))
            status, headers, body = self.get(played["video"])  # upstream without length: must still end
            self.assertEqual((status, len(body), headers.get("Connection")), (200, len(VIDEO), "close"))
            status, headers, body = self.get(played["video"], method="HEAD")
            self.assertEqual((status, body), (200, b""))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("v/unknown")
        self.assertEqual(ctx.exception.code, 404)

    def test_usenet_play_is_pending(self):
        from DebridFlix.core.debrid import Pending
        _s, _h, res = self.get("api/streams?kind=movie&tmdb=1&imdb=tt1&title=Movie%201&runtime=100")
        with mock.patch.object(self.app, "play", side_effect=Pending("downloading from Usenet", 0.5)):
            _s, _h, played = self.get("api/play?id=" + res["streams"][0]["id"])
        self.assertEqual((played["pending"], played["progress"]), (True, 50))

    def test_play_not_cached_is_reported(self):
        _s, _h, res = self.get("api/streams?kind=movie&tmdb=1&imdb=tt1")
        self.fake.routes.insert(0, ("POST", "/transfer/directdl", {"status": "error", "message": "not cached"}))
        self.fake.on("POST", "/transfer/create", {"status": "success", "id": "x"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("api/play?id=" + res["streams"][1]["id"])
        self.assertIn(ctx.exception.code, (409, 502))
        self.assertIn("error", json.loads(ctx.exception.read()))

    def test_subtitles_and_cues(self):
        _s, _h, subs = self.get("api/subtitles?imdb=tt1")
        self.assertEqual([s["language"] for s in subs["subtitles"]], ["de"])
        _s, _h, cues = self.get("api/subtitle?id=" + subs["subtitles"][0]["id"])
        self.assertEqual(cues["cues"], [[1000, 2500, "Hallo Welt"]])

    def test_strings_and_config_follow_language(self):
        _s, _h, en = self.get("api/strings")
        self.assertEqual(en["find_streams"], "Find streams")
        i18n.set_language("de")
        _s, _h, de = self.get("api/strings")
        self.assertEqual(de["find_streams"], "Streams suchen")
        self.assertEqual(set(en), set(de))
        _s, _h, config = self.get("api/config")
        self.assertEqual((config["language"], config["audio"], config["subtitles"], config["subtitle_auto"]),
                         ("de", ["de", "en"], ["de", "en"], True))

    def test_server_follows_setting(self):
        # App.tv_server_sync starts the server when tv_server is on and stops it when it is off
        started, stopped = [], []
        with mock.patch.object(tvserver.TvServer, "start", lambda srv: started.append(srv)), \
                mock.patch.object(tvserver.TvServer, "stop", lambda srv: stopped.append(srv)):
            self.assertIsNone(self.app.tv_server_sync())  # off by default
            self.s.set("tv_server", True)
            server = self.app.tv_server_sync()
            self.assertEqual(started, [server])
            self.assertIs(self.app.tv_server_sync(), server)  # already running: no second server
            self.s.set("tv_server", False)
            self.assertIsNone(self.app.tv_server_sync())
            self.assertEqual(stopped, [server])


if __name__ == "__main__":
    unittest.main()
