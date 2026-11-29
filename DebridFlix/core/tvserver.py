"""Serves the Samsung TV app (tv-app/): a small JSON API plus a video relay, on the home network.

Why: 2015 Samsung TVs (Tizen 2.3) cannot open TLS connections to ECDSA-only servers such as
Torrentio, Premiumize and Premiumize's CDN. The box can, so the TV app asks the box for
everything except TMDB images (which it loads itself) and the box streams the video through.
The box <-> internet leg stays HTTPS; only the box <-> TV leg inside the home network is plain HTTP.

Access: every request needs /t/<tv_token>/ in the path and must come from a private (LAN) address.
"""
import ipaddress
import json
import secrets
import ssl
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import i18n
from .trakt import TraktError
from .debrid import NotReady, Pending
from .i18n import _
from .models import QUALITY_LABEL, channels_label, human_size
from .subtitles import decode, parse_srt

PORT = 8766
VIDEO_TTL = 12 * 3600
KEEP_STREAMS = 400  # Stream objects kept for api/play (newest searches win)
RELAY_HEADERS = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified", "ETag")


def tv_strings():
    """Texts the TV app shows, in the current language (the app has no translations of its own)."""
    return {
        "search": _("Search movies and series"),
        "search_row": _("Search: %s"),
        "loading": _("Loading..."),
        "nothing": _("   (nothing here)"),
        "setup_needed": _("Setup needed:\n"),
        "home_hint": _("OK Details    RED Search    GREEN Language    RETURN Exit"),
        "language": _("Language"),
        "movie": _("Movie"),
        "series": _("Series"),
        "rating": _("Rating %.1f"),
        "minutes": _("%s min"),
        "find_streams": _("Find streams"),
        "episodes": _("%s   (%d episodes)"),
        "season_hint": _("Season %d - RETURN goes back to the seasons"),
        "searching": _("Searching for streams..."),
        "streams_status": _("%s: %d of %d streams shown   |   %d cached on your services"),
        "hidden": _("   |   %d hidden: too much for this box/TV (%s)"),
        "streams_hint": _("OK Play    RETURN Back"),
        "cached": _("Cached: "),
        "maybe": _("Maybe: "),
        "not_cached": _("Not cached"),
        "usenet": _("Usenet: download first"),
        "seeds": _("%s seeds"),
        "getting_link": _("Getting the link..."),
        "not_cached_play": _("Not cached on your services"),
        "player_hint": _("BLUE Subtitles    LEFT/RIGHT 10 s    REW/FF 1 min    RETURN Back"),
        "subtitles": _("Subtitles"),
        "subtitles_off": _("Subtitles off"),
        "no_subtitles": _("No subtitles found."),
        "in_video": _("In the video: %s"),
        "track": _("track %d"),
        "box_unreachable": _("The DebridFlix server does not answer. Is the sat box or router switched on (not in deep standby)?"),
    }


def _open(request):
    """Upstream request for the relay (the debrid CDN, HTTPS with certificate checks). Patched in tests."""
    return urllib.request.urlopen(request, timeout=30, context=ssl.create_default_context())


def is_lan(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def make_token(settings):
    token = settings.get("tv_token")
    if not token:
        token = secrets.token_urlsafe(9)
        settings.set("tv_token", token)
    return token


class TvServer(object):
    def __init__(self, app, port=PORT):
        self.app = app
        self.port = port
        self.httpd = None
        self.lock = threading.Lock()
        self._rows = {}                # language -> [(title, loader)]
        self.streams = OrderedDict()   # id -> (Stream, season, episode)
        self.videos = {}               # id -> (https url, expires)
        self.subtitles = OrderedDict()  # id -> search result

    # --- lifecycle --------------------------------------------------------
    @property
    def token(self):
        return make_token(self.app.s)

    def start(self):
        if self.httpd:
            return
        self.httpd = ThreadingHTTPServer(("0.0.0.0", self.port), self._handler())
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        thread = threading.Thread(target=self.httpd.serve_forever, name="debridflix-tvserver")
        thread.daemon = True
        thread.start()

    def stop(self):
        httpd, self.httpd = self.httpd, None
        if httpd:
            threading.Thread(target=lambda: (httpd.shutdown(), httpd.server_close())).start()

    # --- helpers ------------------------------------------------------------
    def rows(self):
        """Per language: genre names (and so their order) differ, and the TV's row index must match."""
        lang = i18n.language()
        with self.lock:
            if lang not in self._rows:
                rows = list(self.app.rows(teens_first=True))
                try:
                    rows += self.app.genre_rows()
                except Exception as err:
                    self.app.log("tvserver", "genres", str(err))
                self._rows[lang] = rows
            return self._rows[lang]

    @staticmethod
    def item_json(item):
        from .tmdb import Tmdb
        return {"kind": item.get("kind"), "tmdb": item.get("tmdb"), "imdb": item.get("imdb") or "",
                "title": item.get("title") or "?", "year": item.get("year") or "", "overview": item.get("overview") or "",
                "rating": item.get("rating") or 0, "poster": Tmdb.image_url(item.get("poster"), "w154"),
                "poster_large": Tmdb.image_url(item.get("poster"), "w342"),
                "genres": item.get("genres") or [], "runtime": item.get("runtime") or 0}

    def _keep(self, table, value, limit):
        key = secrets.token_urlsafe(6)
        with self.lock:
            table[key] = value
            while len(table) > limit:
                table.popitem(last=False)
        return key

    # --- API ------------------------------------------------------------------
    def api(self, route, q):
        app = self.app
        arg = lambda name, default="": (q.get(name) or [default])[0]
        num = lambda name: int(arg(name)) if arg(name).isdigit() else None
        if route == "home":
            return {"rows": [{"id": i, "title": title} for i, (title, _loader) in enumerate(self.rows())],
                    "missing": app.missing_setup()}
        if route == "row":
            rows = self.rows()
            index = num("i")
            if index is None or index >= len(rows):
                raise LookupError("no such row")
            try:
                items = app.load_row(rows[index][1])
            except TraktError:  # watchlist row while Trakt is not reachable / not linked: the TV app hides it
                return {"items": [], "hide": True}
            return {"items": [self.item_json(i) for i in items]}
        if route == "search":
            return {"items": [self.item_json(i) for i in app.tmdb.search(arg("q"))]}
        if route == "detail":
            item, seasons = app.full_item({"kind": arg("kind"), "tmdb": num("tmdb")})
            return {"item": self.item_json(item),
                    "seasons": [{"n": n, "name": name, "count": count} for n, name, count in seasons]}
        if route == "season":
            return {"episodes": [{"n": n, "name": name, "overview": overview, "date": date}
                                 for n, name, overview, date in app.tmdb.season(num("tmdb"), num("n")) if n]}
        if route == "streams":
            return self.find_streams(q)
        if route == "play":
            return self.play(arg("id"))
        if route == "subtitles":
            results = app.subs.search(arg("imdb"), num("season"), num("episode"))
            return {"subtitles": [{"id": self._keep(self.subtitles, r, 200), "language": r["language"],
                                   "label": "%s   %s" % (r["language"].upper(), (r.get("release") or "")[:60])}
                                  for r in results[:30]]}
        if route == "subtitle":
            result = self.subtitles.get(arg("id"))
            if not result:
                raise LookupError("unknown subtitle")
            path = app.subs.download(result, app.subtitle_path() + ".tv")
            with open(path, "rb") as fh:
                return {"cues": parse_srt(decode(fh.read()))}
        if route == "strings":
            return tv_strings()
        if route == "config":
            return {"language": i18n.language(), "audio": app.s.list("audio_languages"),
                    "subtitles": app.s.list("subtitle_languages"), "subtitle_auto": bool(app.s.get("subtitle_auto"))}
        raise LookupError("unknown route")

    def find_streams(self, q):
        app = self.app
        arg = lambda name, default="": (q.get(name) or [default])[0]
        season = int(arg("season")) if arg("season").isdigit() else None
        episode = int(arg("episode")) if arg("episode").isdigit() else None
        item = {"kind": arg("kind", "movie"), "tmdb": int(arg("tmdb") or 0), "imdb": arg("imdb"), "title": arg("title"),
                "runtime": int(arg("runtime")) if arg("runtime").isdigit() else 0}
        streams = app.find_streams(item, season, episode)
        providers = app.providers()
        keys = [p.key for p in providers]
        shorts = dict((p.key, p.short) for p in providers)
        out = []
        for s in app.stream_filter().apply(streams, keys):
            on, maybe = s.cached_on(keys), s.maybe_on(keys)
            out.append({"id": self._keep(self.streams, (s, season, episode), KEEP_STREAMS),
                        "quality": QUALITY_LABEL.get(s.quality, (s.quality or "?").upper()), "size": human_size(s.size),
                        "audio": channels_label(s.channels) + (" " + s.audio_codec.upper() if s.audio_codec else ""),
                        "languages": " ".join(l.upper() for l in s.languages[:6]) or "-",
                        "codec": (s.video_codec or "").upper(), "seeds": s.seeds or 0, "source": s.source or "",
                        "badge": "usenet" if s.usenet and not on else "cached" if on else "maybe" if maybe else "none",
                        "services": " ".join(shorts[k] for k in (on or maybe)), "name": s.name,
                        "warning": _("Too much for this box: %s") % _(s.warning) if s.warning else ""})
        hidden = app.last_hidden
        return {"source": app.stream_source().name, "total": len(streams), "cached": len([s for s in streams if s.cached_on(keys)]),
                "streams": out, "hidden": sum(hidden.values()), "hidden_reasons": sorted(_(r) for r in hidden),
                "empty_hint": app.empty_hint(len(streams), len(out), on_box=False)}

    def play(self, stream_id):
        entry = self.streams.get(stream_id)
        if not entry:
            raise LookupError("unknown stream, search again")
        stream, season, episode = entry
        try:
            url, provider = self.app.play(stream, season, episode)
        except Pending as err:  # Usenet download running in the cloud: the TV asks again in a few seconds
            return {"pending": True, "message": str(err), "progress": int(err.progress * 100)}
        vid = secrets.token_urlsafe(9)
        with self.lock:
            now = time.time()
            for key in [k for k, (_u, exp) in self.videos.items() if exp < now]:
                del self.videos[key]
            self.videos[vid] = (url, now + VIDEO_TTL)
        return {"video": "v/%s" % vid, "provider": provider.name}

    # --- HTTP -------------------------------------------------------------------
    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _json(self, code, data):
                body = json.dumps(data).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _route(self):
                """('api'|'v', rest, query) or None when the token or the client address is wrong."""
                if not is_lan(self.client_address[0]):
                    return None
                parts = urllib.parse.urlparse(self.path)
                prefix = "/t/%s/" % server.token
                if not parts.path.startswith(prefix):
                    return None
                rest = parts.path[len(prefix):]
                kind, _sep, name = rest.partition("/")
                return kind, name, urllib.parse.parse_qs(parts.query)

            def do_GET(self):
                self._serve(head=False)

            def do_HEAD(self):
                self._serve(head=True)

            def _serve(self, head):
                route = self._route()
                if route is None:
                    self._json(403, {"error": "forbidden"})
                    return
                kind, name, query = route
                if kind == "v":
                    self._relay(name, head)
                    return
                if kind != "api":
                    self._json(404, {"error": "not found"})
                    return
                try:
                    with i18n.use_language((query.get("lang") or [""])[0]):  # the TV's choice, not the box's
                        self._json(200, server.api(name, query))
                except LookupError as err:
                    self._json(404, {"error": str(err)})
                except NotReady as err:
                    self._json(409, {"error": str(err), "kind": "not_ready"})
                except Exception as err:  # NotCached, provider and network errors: show them on the TV
                    server.app.log("tvserver", name, repr(err))
                    kind_name = err.__class__.__name__
                    self._json(502, {"error": str(err) or kind_name, "kind": "not_cached" if kind_name == "NotCached" else "error"})

            def _relay(self, vid, head):
                entry = server.videos.get(vid)
                if not entry or entry[1] < time.time():
                    self._json(404, {"error": "video expired, press play again"})
                    return
                request = urllib.request.Request(entry[0], method="HEAD" if head else "GET",
                                                 headers={"User-Agent": "DebridFlix"})
                if self.headers.get("Range"):
                    request.add_header("Range", self.headers["Range"])
                try:
                    upstream = _open(request)
                except urllib.error.HTTPError as err:
                    upstream = err
                except Exception as err:
                    self._json(502, {"error": str(err)})
                    return
                self.send_response(getattr(upstream, "status", None) or upstream.code)
                for header in RELAY_HEADERS:
                    if upstream.headers.get(header):
                        self.send_header(header, upstream.headers[header])
                self.send_header("Access-Control-Allow-Origin", "*")
                if not upstream.headers.get("Content-Length"):
                    self.send_header("Connection", "close")  # unknown length: the end of the body is the close
                    self.close_connection = True
                self.end_headers()
                if head:
                    return
                try:
                    while True:
                        chunk = upstream.read(256 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass  # the player seeked or stopped
                finally:
                    upstream.close()

        return Handler


def main(argv=None):
    """Standalone server without Enigma2, e.g. on an OpenWrt router (see router/README.md):

        python3 -m DebridFlix.core.tvserver --config /etc/debridflix.json
    """
    import argparse
    from .service import App
    from .settings import Settings
    parser = argparse.ArgumentParser(prog="debridflix-tvserver", description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="settings JSON (default: $DEBRIDFLIX_CONFIG or /etc/enigma2/debridflix.json)")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    app = App(Settings(args.config))
    app.apply_language()  # ui_language 'auto' has no box language to follow here: set 'de' or 'en' in the JSON
    server = TvServer(app, args.port)
    server.start()
    print("DebridFlix TV server on port %d (language %s)" % (server.port, i18n.language()), flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
