"""Facade used by the UI: catalogue rows, stream search, playback resolving, cloud downloads."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import http
from .cache import MB, DiskCache, prune_dir
from .debrid import NotReady, Pending, ProviderError, providers
from .device import DeviceLimits, detect
from .models import StreamFilter
from . import orion
from .orion import Orion
from .torrentio import Torrentio
from . import usenet as usenet_mod
from .usenet import Newznab
from .torznab import Torznab
from .settings import Settings
from .subtitles import Subtitles
from .tmdb import Tmdb
from .trakt import Trakt
from . import i18n
from .i18n import _

LOG_PATH = "/tmp/debridflix.log"

# Size limits. cache_dir (/tmp) is RAM on the box: TMDB texts and posters are cheap to fetch again.
# Orion findings cost quota, so they go to flash (store_dir) and survive a restart.
DATA_MAX = 10 * MB      # TMDB replies, home-screen checks
POSTERS_MAX = 25 * MB   # ~1200 posters at w154 (~20 KB each)
STORE_MAX = 5 * MB      # Orion findings: ~500 searches
FLASH_HOME = "/home/root"


class NotCached(Exception):
    pass


class App(object):
    def __init__(self, settings=None):
        self.s = settings or Settings()
        self.cache = DiskCache(os.path.join(self.s.get("cache_dir"), "data"), DATA_MAX)
        self.store = DiskCache(os.path.join(self.store_dir(), "orion"), STORE_MAX)
        self.tmdb = Tmdb(self.s, self.cache)
        self.orion = Orion(self.s, self.log, self.store)
        self.usenet = Newznab(self.s, self.log, self.store)
        self.torznab = Torznab(self.s, self.log, self.store)  # the user's own Prowlarr / Jackett
        self.torrentio = Torrentio(self.s, self.log)
        self.trakt = Trakt(self.s, self.log)
        self.subs = Subtitles(self.s, self.log)
        self.browse_cached_only = False
        self.browse_audio = ""  # with browse_cached_only: a cached stream must also have this audio language ("de")
        self._detected = None
        self.tv_server = None
        self.last_hidden = {}  # reason -> count, from the last find_streams()
        self.last_usenet_error = ""
        self.last_torznab_error = ""
        self._posters_written = 0
        prune_dir(self.posters_dir(), POSTERS_MAX)

    # --- helpers --------------------------------------------------------
    def store_dir(self):
        """Folder for what should survive a restart (Orion findings): flash on the box, else the cache folder."""
        chosen = self.s.get("store_dir") or "auto"
        if chosen != "auto":
            return chosen
        if os.path.isdir(FLASH_HOME):
            return os.path.join(FLASH_HOME, ".cache", "debridflix")
        return self.s.get("cache_dir")

    def posters_dir(self):
        return os.path.join(self.s.get("cache_dir"), "posters")

    def log(self, *parts):
        if not self.s.get("debug"):
            return
        try:
            with open(LOG_PATH, "a") as fh:
                fh.write("%s %s\n" % (time.strftime("%H:%M:%S"), " | ".join(
                    p if isinstance(p, str) else json.dumps(p, default=str)[:4000] for p in parts)))
        except (IOError, OSError):
            pass

    def providers(self):
        return providers(self.s, self.log)

    def provider_keys(self):
        return [p.key for p in self.providers()]

    def provider(self, key):
        for p in providers(self.s, self.log, only_configured=False):
            if p.key == key:
                return p
        raise ProviderError(_("Unknown service %s") % key)

    def missing_setup(self):
        missing = []
        if not self.tmdb.configured():
            missing.append(_("TMDB API key"))
        if self.s.get("stream_source") == "orion" and not self.orion.configured():
            missing.append(_("Orion app + user key (or set Stream search to auto)"))
        if not self.providers():
            missing.append(_("at least one debrid service"))
        return missing

    def tv_server_sync(self):
        """Start or stop the server for the Samsung TV app to match the tv_server setting."""
        from .tvserver import TvServer
        want = bool(self.s.get("tv_server"))
        if want and self.tv_server is None:
            server = TvServer(self)
            try:
                server.start()
                self.tv_server = server
            except OSError as err:
                self.log("tvserver", "start failed", str(err))
        elif not want and self.tv_server is not None:
            self.tv_server.stop()
            self.tv_server = None
        return self.tv_server

    def apply_language(self, system_locale=""):
        """Interface language from the setting; 'auto' follows Enigma2's menu language (e.g. 'de_DE')."""
        i18n.set_language(i18n.resolve(self.s.get("ui_language"), system_locale))
        return i18n.language()

    def device_limits(self):
        """What this box/TV plays smoothly. Always the real limits: find_streams labels streams beyond them and
        hides them only while "hide_unplayable" is on."""
        if self._detected is None:
            self._detected = detect()
        return DeviceLimits.from_settings(self.s, self._detected, always=True)

    def stream_filter(self):
        return StreamFilter(bool(self.s.get("filter_cached_only")), self.s.get("filter_resolution"),
                            self.s.get("filter_audio"), self.s.get("filter_language"), self.s.list("audio_languages"))

    # --- catalogue ------------------------------------------------------
    def teen_rows(self):
        t = self.tmdb
        return [(_("Teens (10-16) - Movies"), lambda: t.teens("movie")),
                (_("Teens (10-16) - Series"), lambda: t.teens("show"))]

    def rows(self, teens_first=False):
        """Row definitions: [(title, loader)]. Loaders run in a worker thread.
        Teen rows: first in the TV app (the children's app), after the general rows on the box."""
        t = self.tmdb
        rows = self.teen_rows() if teens_first else []
        if self.trakt.usable():  # not linked, or the login was refused: no rows that could only show an error
            rows.append((_("My watchlist - Movies"), lambda: self.watchlist_items("movie")))
            rows.append((_("My watchlist - Series"), lambda: self.watchlist_items("show")))
        rows += [
            (_("Trending movies"), lambda: t.trending("movie")),
            (_("Trending series"), lambda: t.trending("show")),
            (_("Popular movies"), lambda: t.popular("movie")),
            (_("Popular series"), lambda: t.popular("show")),
            (_("Top rated movies"), lambda: t.top_rated("movie")),
            (_("Top rated series"), lambda: t.top_rated("show")),
        ]
        return rows if teens_first else rows + self.teen_rows()

    def genre_rows(self):
        rows = []
        for kind, label in (("movie", _("Movies - %s")), ("show", _("Series - %s"))):
            for genre_id, name in self.tmdb.genres(kind):
                rows.append((label % name, (lambda k=kind, g=genre_id: self.tmdb.discover(k, g))))
        return rows

    def watchlist_items(self, kind):
        entries = self.trakt.watchlist(kind)[:40]

        def enrich(entry):
            try:
                item = self.tmdb.by_id(kind, entry["tmdb"])
                item["imdb"] = item.get("imdb") or entry.get("imdb") or ""
                return item
            except Exception:
                return dict(entry, overview="", rating=0, poster="", backdrop="")

        with ThreadPoolExecutor(max_workers=6) as pool:
            return list(pool.map(i18n.run_in_context(enrich), entries))

    def load_row(self, loader):
        items = loader()
        if self.browse_cached_only:
            items = items[:18]
            audio = self.browse_audio
            with ThreadPoolExecutor(max_workers=6) as pool:
                flags = list(pool.map(i18n.run_in_context(lambda i: self.title_cached(i, audio)), items))
            items = [i for i, flag in zip(items, flags) if flag]
        return items

    def title_cached(self, item, audio=""):
        """True when at least one cached stream exists (movie, or S01E01 for a series); with audio (e.g. "de")
        that stream must also announce that audio language. One search per title, remembered 12 h for both modes."""
        # Usenet only in the dub-language step: every poster would otherwise cost an indexer search
        with_usenet = bool(audio) and self.usenet_ready()
        key = "cached3:%s:%s:%s:%s" % (item["kind"], item["tmdb"], ",".join(self.provider_keys()), int(with_usenet))
        hit = self.cache.get(key, 12 * 3600)
        if hit is None:
            try:
                season, episode = (1, 1) if item["kind"] == "show" else (None, None)
                streams = self.find_streams(item, season, episode, usenet=with_usenet)
            except Exception as err:
                self.log("titlecached", item.get("title"), str(err))
                return False
            keys = self.provider_keys()
            languages = set()
            cached = [s for s in streams if s.cached_on(keys) or s.usenet]  # Usenet: playable within minutes
            for s in cached:
                languages.update(s.languages or ["en"])  # untagged releases are almost always English only
            hit = {"cached": bool(cached), "languages": sorted(languages)}
            self.cache.set(key, hit)
        return bool(hit.get("cached")) and (not audio or audio in hit.get("languages", []))

    def full_item(self, item):
        """Adds IMDb id, genres and seasons. Returns (item, seasons)."""
        full, seasons = self.tmdb.details(item["kind"], item["tmdb"])
        return full, seasons

    # --- streams --------------------------------------------------------
    def usenet_ready(self):
        """An indexer is set and a service that downloads NZBs (Premiumize) is configured."""
        return self.usenet.configured() and any(p.usenet for p in self.providers())

    def find_streams(self, item, season=None, episode=None, limit=None, usenet=True):
        provs = self.providers()
        keys = [p.key for p in provs]
        imdb = item.get("imdb")
        indexers = (usenet and self.usenet_ready()) or self.torznab.configured()  # these search series by TVDB id
        if not imdb or (item["kind"] == "show" and "tvdb" not in item and indexers):
            full = self.tmdb.details(item["kind"], item["tmdb"])[0]
            imdb = imdb or full.get("imdb")
            item["imdb"] = imdb
            item["tvdb"] = full.get("tvdb")
        source = self.stream_source()
        limits = self.device_limits()
        hide = bool(self.s.get("hide_unplayable"))
        hidden = {}

        def playable(stream):
            """Labels streams that are too much for this box/TV; drops them only while hiding is switched on."""
            ok, reason = limits.allows(stream, item.get("runtime"), item["kind"] != "movie")
            if ok:
                return True
            stream.warning = reason
            if hide:
                hidden[reason] = hidden.get(reason, 0) + 1
            return not hide

        if source is self.orion:
            year = str(item.get("year") or "")
            old = year.isdigit() and int(year) < time.localtime().tm_year - 1
            streams = self.orion.streams(item["kind"], imdb=imdb, tmdb=None if imdb else item["tmdb"], season=season,
                                         episode=episode, limit=limit, ttl=orion.TTL_OLD if old else orion.TTL_NEW)
            streams = [s for s in streams if playable(s)]
        else:
            streams = self.torrentio.streams(item["kind"], imdb=imdb, season=season, episode=episode, limit=limit, keep=playable)
        self.last_usenet_error = ""
        if usenet and self.usenet_ready():
            year = str(item.get("year") or "")
            old = year.isdigit() and int(year) < time.localtime().tm_year - 1
            try:
                found = self.usenet.streams(item["kind"], imdb=imdb, tvdb=item.get("tvdb"), season=season, episode=episode,
                                            ttl=usenet_mod.TTL_OLD if old else usenet_mod.TTL_NEW,
                                            year=int(year) if year.isdigit() else None)
                streams += [s for s in found if playable(s)]
            except Exception as err:  # the indexer being down must not hide the torrents
                self.last_usenet_error = str(err)
                self.log("usenet", str(err))
        self.last_torznab_error = ""
        if self.torznab.configured():
            year = str(item.get("year") or "")
            old = year.isdigit() and int(year) < time.localtime().tm_year - 1
            try:
                found = self.torznab.streams(item["kind"], imdb=imdb, tvdb=item.get("tvdb"), season=season, episode=episode,
                                             ttl=usenet_mod.TTL_OLD if old else usenet_mod.TTL_NEW,
                                             year=int(year) if year.isdigit() else None)
                known = set(s.hash for s in streams if s.hash)
                streams += [s for s in found if s.hash not in known and playable(s)]  # same torrent: keep one
            except Exception as err:  # Prowlarr / Jackett being off must not hide the other results
                self.last_torznab_error = str(err)
                self.log("torznab", str(err))
        self.last_hidden = hidden
        self.mark_usenet_downloaded(streams)
        hashes = [s.hash for s in streams if s.hash]
        if source is self.orion and self.s.get("orion_fresh_lookup") and hashes:
            try:
                fresh = self.orion.lookup(hashes, keys)
            except Exception as err:
                fresh = {}
                self.log("orionlookup", str(err))
            for stream in streams:
                stream.cached.update(fresh.get(stream.hash, {}))
        for provider in provs:
            try:
                known = provider.check_cached(hashes)
            except ProviderError as err:
                self.log("cachecheck", provider.key, str(err))
                continue
            for stream in streams:
                if stream.hash in known:
                    stream.cached[provider.key] = known[stream.hash]
        for stream in streams:  # no answer from Orion or the service: None = unknown, Play will try it
            if stream.usenet:
                continue
            for key in keys:
                stream.cached.setdefault(key, None)
        return streams

    def filter_labels(self):
        """[(setting, label, active)] for the four stream filters, as shown on the coloured buttons."""
        from .models import QUALITY_LABEL
        s = self.s
        language, audio = s.get("filter_language"), s.get("filter_audio")
        return [("filter_cached_only", _("Cached only: %s") % (_("ON") if s.get("filter_cached_only") else _("off")),
                 bool(s.get("filter_cached_only"))),
                ("filter_resolution", _("Resolution: %s") % QUALITY_LABEL.get(s.get("filter_resolution"), _("Any")),
                 s.get("filter_resolution") not in ("any", None, "")),
                ("filter_audio", _("Audio: %s") % (_("Any") if audio == "any" else str(audio) + "+"), audio not in ("any", None, "")),
                ("filter_language", _("Language: %s") % (_("Any") if language == "any" else str(language).upper()),
                 language not in ("any", None, ""))]

    def empty_hint(self, total, shown, on_box=True):
        """Why a stream list is empty and what to change; '' when something is shown.
        total: streams found (after the box/TV limits), shown: after the filters."""
        if shown:
            return ""
        lines = []
        hidden = sum(self.last_hidden.values())
        active = [label for _key, label, on in self.filter_labels() if on]
        if total and active:
            lines.append(_("None of the %d streams found match your filters (%s).") % (total, ", ".join(active)))
            lines.append(_("Change or switch off the filters with the coloured buttons.") if on_box else
                         _("The filters are set in the stream list on the box (coloured buttons)."))
        elif total:
            lines.append(_("None of the %d streams found can be shown.") % total)
        if hidden:
            lines.append(_("%d streams were hidden as too much for this box/TV. Setup: \"Hide streams this box/TV cannot play well\" = no shows them.") % hidden)
        if not total and not hidden:
            lines.append(_("Nothing was found for this title."))
            if self.stream_source() is self.torrentio:
                lines.append(_("Only the free Torrentio search was used. An Orion user key (Setup) searches much more."))
        return "\n".join(lines)

    def stream_source(self):
        """Orion when chosen or (auto) when its keys are set, else the keyless Torrentio search."""
        choice = self.s.get("stream_source") or "auto"
        if choice == "orion" or (choice == "auto" and self.orion.configured()):
            return self.orion
        return self.torrentio

    def play(self, stream, season=None, episode=None, provider_key=None):
        """Returns (url, provider). Raises NotCached when no configured service has it,
        Pending while a Usenet download is still running (call again to follow it)."""
        if stream.usenet:
            return self.play_usenet(stream, season, episode)
        if provider_key:
            order = [self.provider(provider_key)]
        else:
            order = [p for p in self.providers() if stream.cached.get(p.key)]
            order += [p for p in self.providers() if p.key in stream.cached and stream.cached[p.key] is None]
        if not order:
            raise NotCached(_("Not cached on any of your services"))
        last = None
        for provider in order:
            try:
                url = provider.resolve(stream.magnet, season, episode)
                # only ever play the service's own HTTPS download: never a magnet / P2P, always encrypted
                if not str(url or "").lower().startswith("https://"):
                    raise ProviderError(_("%s returned a non-HTTPS link; refusing to play it") % provider.name)
                return url, provider
            except NotReady as err:
                stream.cached[provider.key] = False
                last = err
            except ProviderError as err:
                last = err
        raise last

    def usenet_provider(self):
        provider = next((p for p in self.providers() if p.usenet), None)
        if not provider:
            raise NotCached(_("Usenet releases need Premiumize"))
        return provider

    def mark_usenet_downloaded(self, streams):
        """Usenet releases already downloaded to the cloud (played or sent before) play at once: mark them cached."""
        provider = next((p for p in self.providers() if p.usenet), None)
        saved = [(s, self.store.get("usenet:%s:%s" % (provider.key, s.id), 30 * 86400)) for s in streams if s.usenet] if provider else []
        saved = [(s, entry["id"]) for s, entry in saved if entry]
        if not saved:
            return
        try:
            transfers = dict((t.get("id"), t) for t in provider.transfers())
        except ProviderError as err:
            self.log("usenet", "transfer list", str(err))
            return
        for stream, transfer_id in saved:
            status = (transfers.get(transfer_id) or {}).get("status")
            if status in ("finished", "seeding"):
                stream.cached[provider.key] = True

    def play_usenet(self, stream, season=None, episode=None):
        """First call: the box fetches the NZB from the indexer and hands it to Premiumize, which downloads it
        from its own Usenet servers (usually a minute or two). Later calls follow that transfer and return
        the HTTPS link once it is finished. The transfer id is remembered, so the same release plays at once
        next time (while the files are still in the Premiumize cloud)."""
        provider = self.usenet_provider()
        if not stream.id:
            raise ProviderError(_("This Usenet result has no id; search again"))
        key = "usenet:%s:%s" % (provider.key, stream.id)
        saved = self.store.get(key, 30 * 86400)
        entry = provider.transfer(saved["id"]) if saved else None
        if entry is None:
            nzb = self.usenet.download(stream)
            transfer_id = provider.usenet_start(nzb, (stream.name or "release")[:120] + ".nzb")
            self.store.set(key, {"id": transfer_id})
            raise Pending(_("%s is downloading the release from Usenet...") % provider.name, 0.0)
        status = entry.get("status")
        if status in ("finished", "seeding"):
            try:
                url = provider.transfer_link(entry, season, episode)
            except ProviderError:
                self.store.set(key, None)  # files were deleted from the cloud: download again next time
                raise
            if not str(url or "").lower().startswith("https://"):
                raise ProviderError(_("%s returned a non-HTTPS link; refusing to play it") % provider.name)
            return url, provider
        if status == "error":
            self.store.set(key, None)
            raise ProviderError(_("%s: the Usenet download failed (%s)") % (provider.name, entry.get("message") or "?"))
        # Premiumize's own line, e.g. "12% of 2779.70 MB. ETA is 0:41:06"
        raise Pending("%s: %s" % (provider.name, entry.get("message")) if entry.get("message") else
                      _("%s is downloading the release from Usenet...") % provider.name, float(entry.get("progress") or 0))

    def send(self, stream, provider_key):
        """Starts a cloud download on the chosen service."""
        if stream.usenet:
            provider = self.usenet_provider()
            provider.usenet_start(self.usenet.download(stream), (stream.name or "release")[:120] + ".nzb")
            return _("Transfer created on Premiumize")
        return self.provider(provider_key).add(stream.magnet)

    # --- subtitles / posters -------------------------------------------
    def subtitle_path(self):
        return os.path.join(self.s.get("cache_dir"), "subs", "current.srt")

    def poster_file(self, path, size="w154"):
        """Local file for a TMDB poster path; downloads when missing. Returns '' on failure."""
        if not path:
            return ""
        folder = os.path.join(self.posters_dir(), size)
        dest = os.path.join(folder, path.strip("/").replace("/", "_"))
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            return dest
        self._posters_written += 1
        if self._posters_written % 50 == 0:
            prune_dir(self.posters_dir(), POSTERS_MAX)
        try:
            content = http.request("GET", self.tmdb.image_url(path, size), raw=True, timeout=15)
            os.makedirs(folder, exist_ok=True)
            tmp = dest + ".part%d" % (int(time.time() * 1000) % 100000)
            with open(tmp, "wb") as fh:
                fh.write(content)
            os.replace(tmp, dest)
            return dest
        except (http.ApiError, IOError, OSError):
            return ""

    def poster_cached(self, path, size="w154"):
        if not path:
            return ""
        dest = os.path.join(self.posters_dir(), size, path.strip("/").replace("/", "_"))
        return dest if os.path.exists(dest) and os.path.getsize(dest) > 0 else ""

    def test_connections(self):
        lines = []
        for provider in providers(self.s, self.log, only_configured=False):
            if not provider.configured():
                lines.append(_("%s: not set") % provider.name)
                continue
            try:
                lines.append(_("%s: OK - %s") % (provider.name, provider.account()))
            except Exception as err:
                lines.append("%s" % err if str(err).startswith(provider.name) else "%s: %s" % (provider.name, err))
        if self.trakt.configured():
            try:
                lines.append(_("Trakt: OK - %s") % self.trakt.account())
            except Exception as err:
                lines.append(str(err))
        else:
            lines.append(_("Trakt: not linked"))
        lines.append(_("TMDB: %s") % (_("key set") if self.tmdb.configured() else _("not set")))
        lines.append(_("Orion: %s") % (_("keys set") if self.orion.configured() else _("not set")))
        return "\n".join(lines)
