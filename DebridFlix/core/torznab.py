"""Torznab: torrent search through the user's own Prowlarr or Jackett (e.g. a German private tracker set up there).

Torznab is Newznab for torrents, so the search, paging and caching come from usenet.Newznab; only the items
differ: <torznab:attr name="infohash"/"magneturl"/"seeders">. Results are ordinary torrents, cache-checked
on the debrid services like any other. Addresses (copy them from Prowlarr / Jackett):
  Jackett, all indexers: http://<pc>:9117/api/v2.0/indexers/all/results/torznab/api
  Prowlarr, one indexer: http://<pc>:9696/<indexer id>/api
"""
from .i18n import lang_code, name_languages
from .models import Stream, build_magnet, hash_from_magnet
from .torrentio import _channels, _codec, _quality
from .usenet import NS, Newznab

TZ = "{http://torznab.com/schemas/2015/feed}"


def parse_torznab_item(item, source):
    title = (item.findtext("title") or "").strip()
    attrs = {}
    for ns in (NS, TZ):  # Jackett / Prowlarr write torznab:attr; some indexers newznab:attr
        attrs.update((a.get("name"), a.get("value")) for a in item.findall(ns + "attr"))
    enclosure = item.find("enclosure")
    link = (enclosure.get("url") if enclosure is not None else "") or item.findtext("link") or ""
    magnet = attrs.get("magneturl") or (link if link.startswith("magnet:") else "")
    infohash = (attrs.get("infohash") or hash_from_magnet(magnet) or "").lower()
    if not title or len(infohash) != 40:
        return None  # only a .torrent download: no hash to check the debrid cache with
    try:
        size = float(attrs.get("size") or (enclosure.get("length") if enclosure is not None else 0) or 0)
        seeds = int(attrs.get("seeders") or 0)
    except (TypeError, ValueError):
        size, seeds = 0, 0
    languages = []
    for value in str(attrs.get("language") or "").replace("-", ",").split(","):
        code = lang_code(value)
        if code and code not in languages:
            languages.append(code)
    languages += [l for l in name_languages(title) if l not in languages]
    tracker = item.findtext("jackettindexer") or item.findtext("prowlarrindexer") or source
    return Stream(id=infohash[:8], name=title, hash=infohash, magnet=magnet or build_magnet(infohash, title), size=size,
                  seeds=seeds, quality=_quality(title), channels=_channels(title), languages=languages, source=tracker,
                  video_codec=_codec(title, ((("x265", "h265", "hevc"), "h265"), (("x264", "h264", "avc"), "h264"), (("av1",), "av1"))),
                  audio_codec=_codec(title, ((("atmos",), "atmos"), (("truehd",), "truehd"), (("dts",), "dts"),
                                             (("ddp", "eac3", "dd+"), "eac3"), (("ac3", "dd5", "dd51"), "ac3"), (("aac",), "aac"))))


class Torznab(Newznab):
    name = "Torznab"
    URL, KEY = "torznab_url", "torznab_key"
    SCHEME = "http://"  # Prowlarr / Jackett run on the home network

    def parse(self, item, source):
        return parse_torznab_item(item, source)
