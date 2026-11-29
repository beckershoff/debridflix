"""Usenet search: any Newznab indexer (e.g. a German one such as SceneNZBs).

German dubbed releases are rare on public torrent sites; they are posted to Usenet. The indexer
finds the NZB for a title by IMDb / TVDB id; Premiumize then downloads it from its own Usenet
servers and gives an HTTPS link (App.play_usenet). The box never connects to Usenet itself.

Newznab API: GET <indexer>/api?t=movie&imdbid=0816692&apikey=KEY  (or t=tvsearch&season=1&ep=2)
Reply: RSS with <item><title/><link/><guid/><enclosure url length/><newznab:attr name value/></item>,
errors as <error code="100" description="..."/>.
"""
import hashlib
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET

from . import http
from .i18n import _, lang_code, name_languages
from .models import Stream, stream_from_dict, stream_to_dict
from .torrentio import _channels, _codec, _quality

NS = "{http://www.newznab.com/DTD/2010/feeds/attributes/}"
MOVIES, TV = "2000", "5000"  # Newznab categories
TTL_NEW, TTL_OLD, TTL_EMPTY = 86400, 7 * 86400, 6 * 3600
PAGE, MAX_PAGES = 100, 4  # indexers list the newest first: older German releases are often on page 2 or 3
# single files of a post (quoted subjects, "[072/119] - "x.part068.rar""), not a whole release
PART = re.compile(r"\[\d+/\d+\]|^\"|\.(part\d+\.rar|r\d\d|rar|par2|7z|zip|nzb|jpg|png|nfo|sfv|txt)\b", re.I)
YEAR = re.compile(r"(?<!\d)(19\d\d|20\d\d)(?!\d)")


def wrong_year(title, year):
    """True when the release names only years far from the title's (indexers mis-tag IMDb ids now and then)."""
    years = [int(y) for y in YEAR.findall(title)]
    return bool(year and years) and all(abs(y - year) > 1 for y in years)


class UsenetError(Exception):
    pass


def parse_item(item, source):
    title = (item.findtext("title") or "").strip()
    enclosure = item.find("enclosure")
    link = (enclosure.get("url") if enclosure is not None else "") or item.findtext("link") or ""
    if not title or not link or PART.search(title):
        return None
    attrs = dict((a.get("name"), a.get("value")) for a in item.findall(NS + "attr"))
    try:
        size = float(attrs.get("size") or (enclosure.get("length") if enclosure is not None else 0) or 0)
    except (TypeError, ValueError):
        size = 0
    languages = []
    for value in str(attrs.get("language") or "").replace("-", ",").split(","):  # e.g. "German - English"
        code = lang_code(value)
        if code and code not in languages:
            languages.append(code)
    languages += [l for l in name_languages(title) if l not in languages]
    guid = item.findtext("guid") or link
    try:
        grabs = int(attrs.get("grabs") or 0)
    except ValueError:
        grabs = 0
    return Stream(id="nzb" + hashlib.sha1(guid.encode("utf-8")).hexdigest()[:8], name=title, size=size, seeds=grabs,
                  quality=_quality(title), channels=_channels(title), languages=languages, source=source,
                  video_codec=_codec(title, ((("x265", "h265", "hevc"), "h265"), (("x264", "h264", "avc"), "h264"), (("av1",), "av1"))),
                  audio_codec=_codec(title, ((("atmos",), "atmos"), (("truehd",), "truehd"), (("dts",), "dts"),
                                             (("ddp", "eac3", "dd+"), "eac3"), (("ac3", "dd5", "dd51"), "ac3"), (("aac",), "aac"))),
                  kind="usenet", link=link)


class Newznab(object):
    name = "Usenet"
    URL, KEY = "nzb_url", "nzb_key"   # settings
    SCHEME = "https://"               # when the address is typed without one (indexers are public websites)

    def __init__(self, settings, log=None, cache=None):
        self.s = settings
        self.log = log or (lambda *a: None)
        self.cache = cache

    def configured(self):
        return bool(self.s.get(self.URL) and self.s.get(self.KEY))

    def parse(self, item, source):
        return parse_item(item, source)

    def base(self):
        url = str(self.s.get(self.URL) or "").strip().rstrip("/")
        if url and "://" not in url:
            url = self.SCHEME + url
        return url[:-4] if url.endswith("/api") else url

    def host(self):
        return urllib.parse.urlsplit(self.base()).netloc or "Usenet"

    def _get(self, **params):
        params["apikey"] = self.s.get(self.KEY)
        try:
            content = http.request("GET", self.base() + "/api", params=params, raw=True, timeout=30)
        except http.ApiError as err:
            raise UsenetError("%s: %s" % (self.host(), err))
        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            raise UsenetError(_("%s: the answer is not a Newznab reply - check the address") % self.host())
        if root.tag == "error":
            raise UsenetError("%s: %s" % (self.host(), root.get("description") or root.get("code")))
        return root

    def check(self):
        """Setup check: t=caps needs no search quota on most indexers."""
        root = self._get(t="caps")
        server = root.find("server")
        return (server.get("title") if server is not None else "") or self.host()

    def streams(self, kind, imdb=None, tvdb=None, season=None, episode=None, ttl=TTL_NEW, year=None):
        if not imdb and not tvdb:
            return []
        params = {"limit": PAGE, "extended": 1}
        if kind == "movie":
            params.update(t="movie", cat=MOVIES, imdbid=str(imdb).replace("tt", ""))
        else:
            params.update(t="tvsearch", cat=TV, season=season, ep=episode)
            if tvdb:
                params["tvdbid"] = tvdb
            if imdb:
                params["imdbid"] = str(imdb).replace("tt", "")
        key = "%s:%s:%s" % (self.URL, self.base(), sorted(params.items()))
        if self.cache:
            age, found = self.cache.entry(key)
            if age is not None and age <= (ttl if found else TTL_EMPTY):
                return [stream_from_dict(d) for d in found]
        root = self._get(**params)
        items = list(root.iter("item"))
        reply = root.find(".//" + NS + "response")
        try:
            total = int(reply.get("total")) if reply is not None else 0
        except (TypeError, ValueError):
            total = 0
        offsets = list(range(PAGE, min(total, PAGE * MAX_PAGES), PAGE)) if len(items) >= PAGE else []
        if offsets:
            def page(offset):
                try:
                    return list(self._get(**dict(params, offset=offset)).iter("item"))
                except UsenetError as err:  # a later page failing still leaves the first one
                    self.log(self.name, "page", offset, str(err))
                    return []
            with ThreadPoolExecutor(max_workers=3) as pool:
                for found in pool.map(page, offsets):
                    items += found
        source, out, seen = self.host(), [], set()
        for stream in (self.parse(item, source) for item in items):
            if not stream or (kind == "movie" and wrong_year(stream.name, year)):
                continue
            ident = stream.hash or (stream.name.lower(), int(stream.size // 1e6))
            if ident not in seen:  # the same post listed twice
                seen.add(ident)
                out.append(stream)
        self.log(self.name, params.get("t"), "%d of %d results, %d pages" % (len(out), total or len(items), 1 + len(offsets)))
        if self.cache:
            self.cache.set(key, [stream_to_dict(s) for s in out])
        return out

    def download(self, stream):
        """The NZB file itself (counts as one 'grab' at the indexer)."""
        try:
            content = http.request("GET", stream.link, raw=True, timeout=30)
        except http.ApiError as err:
            raise UsenetError("%s: %s" % (self.host(), err))
        if b"<nzb" not in content[:2000]:
            raise UsenetError(_("%s: did not return an NZB file (download limit reached?)") % self.host())
        return content
