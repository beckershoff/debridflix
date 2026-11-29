"""Settings stored as JSON so they can also be edited over SSH/FTP."""
import json
import os

try:  # DebridFlix's Orion app key: kept out of git (public repo), present in the built package only
    from .appkeys import ORION_APP_KEY
except ImportError:
    ORION_APP_KEY = ""

CONFIG_PATH = os.environ.get("DEBRIDFLIX_CONFIG", "/etc/enigma2/debridflix.json")

DEFAULTS = {
    # language: auto = follow the box's menu language (German or English)
    "ui_language": "auto",
    "audio_languages": "en,de",      # preferred audio, in order: sorts streams and picks the track in the player
    # metadata
    "tmdb_key": "",
    "tmdb_language": "auto",         # auto = German titles/descriptions when the interface is German
    # Orion
    "stream_source": "auto",  # auto = Orion when its keys are set, else Torrentio
    # DebridFlix's own Orion app key (core/appkeys.py, git-ignored); identifies the addon, not a person.
    # Every user still enters their own Orion user key, which is what the daily quota is counted against.
    "orion_app_key": ORION_APP_KEY,
    "orion_user_key": "",
    "orion_limit": "50",
    "orion_fresh_lookup": False,
    # Usenet (German dubs): a Newznab indexer finds the NZB, Premiumize downloads it (core/usenet.py)
    "nzb_url": "",
    "nzb_key": "",
    # more torrent sources: the user's own Prowlarr or Jackett (Torznab address + API key), core/torznab.py
    "torznab_url": "",
    "torznab_key": "",
    # debrid services
    "pm_key": "",
    "rd_token": "", "rd_refresh": "", "rd_client_id": "", "rd_client_secret": "", "rd_expires": 0,
    "tb_key": "",
    "ad_key": "",
    "dl_key": "",
    "provider_priority": "premiumize,realdebrid,torbox,alldebrid,debridlink",
    # Trakt
    "trakt_client_id": "", "trakt_client_secret": "",
    "trakt_access": "", "trakt_refresh": "", "trakt_expires": 0,
    # subtitles
    "os_api_key": "", "os_username": "", "os_password": "",
    "subtitle_languages": "de,en",   # first language that has subtitles wins
    "subtitle_auto": True,
    # per interface language ("<key>@<lang>" wins over "<key>"): the TV app in Dutch is mostly used by children
    "audio_languages@de": "de,en",             # German dub first, then the English original
    "audio_languages@nl": "nl,en",
    "subtitle_languages@nl": "nl,en",          # embedded German, else online German, else English
    # filters (remembered between sessions)
    "filter_cached_only": True,
    # what this box + TV can play (core/device.py); auto = highest mode the TV reports over HDMI
    "hide_unplayable": False,  # off: show everything; on for a box that stalls on big files (the sf8008 on Wi-Fi)
    "max_resolution": "auto",
    "max_bitrate": "15",  # Mbit/s, estimated from file size and runtime; ~17 measured over this box's Wi-Fi
    # auto = detected from the box's chipset; "no"/"yes" when the server runs elsewhere (router) and the TV decodes
    "allow_av1": "auto",
    "allow_dv": "auto",
    "filter_resolution": "any",
    "filter_audio": "any",
    "filter_language": "any",
    "language_choices": "any,en,nl,de,fr,es,it,tr,sv",
    # misc
    "player_type": "4097",
    # Samsung TV app (tv-app/): the box serves it on the LAN, see core/tvserver.py
    "tv_server": False,
    "tv_token": "",
    "cache_dir": "/tmp/debridflix",  # RAM on the box: TMDB texts + posters (size-limited, see service.py)
    "store_dir": "auto",             # Orion findings, kept over restarts; auto = /home/root/.cache/debridflix (flash)
    "debug": False,
}

PER_LANGUAGE = ("audio_languages", "subtitle_languages")

# (label, key, kind, choices) - drives the on-box setup screen.
SETUP_FIELDS = [
    ("Language / Sprache / Taal", "ui_language", "choice", ["auto", "en", "de", "nl"]),
    ("Preferred audio languages", "audio_languages", "text", None),
    ("TMDB API key (v3)", "tmdb_key", "text", None),
    ("Metadata language", "tmdb_language", "choice", ["auto", "en-US", "de-DE", "nl-NL", "fr-FR", "es-ES", "it-IT", "tr-TR", "sv-SE"]),
    ("Stream search (auto = Orion if keys set, else Torrentio)", "stream_source", "choice", ["auto", "orion", "torrentio"]),
    ("Orion app key", "orion_app_key", "text", None),
    ("Orion user key", "orion_user_key", "text", None),
    ("Results per search", "orion_limit", "choice", ["20", "50", "100", "200"]),
    ("Orion fresh cache lookup (uses quota)", "orion_fresh_lookup", "bool", None),
    ("Usenet indexer address (Newznab)", "nzb_url", "text", None),
    ("Usenet indexer API key", "nzb_key", "text", None),
    ("Prowlarr / Jackett Torznab address", "torznab_url", "text", None),
    ("Prowlarr / Jackett API key", "torznab_key", "text", None),
    ("Hide streams this box/TV cannot play well", "hide_unplayable", "bool", None),
    ("Samsung TV app server (port 8766)", "tv_server", "bool", None),
    ("Max resolution (auto = what the TV accepts)", "max_resolution", "choice", ["auto", "hd4k", "hd1080", "hd720", "any"]),
    ("Max bitrate in Mbit/s (Wi-Fi: 15)", "max_bitrate", "choice", ["8", "15", "25", "40", "60", "any"]),
    ("Premiumize API key", "pm_key", "text", None),
    ("Real-Debrid API token (or link with yellow)", "rd_token", "text", None),
    ("TorBox API key", "tb_key", "text", None),
    ("AllDebrid API key (or link with yellow)", "ad_key", "text", None),
    ("Debrid-Link API key", "dl_key", "text", None),
    ("Service priority", "provider_priority", "text", None),
    ("Trakt client ID", "trakt_client_id", "text", None),
    ("Trakt client secret (older apps only, else empty)", "trakt_client_secret", "text", None),
    ("OpenSubtitles API key", "os_api_key", "text", None),
    ("OpenSubtitles username", "os_username", "text", None),
    ("OpenSubtitles password", "os_password", "text", None),
    ("Subtitle languages", "subtitle_languages", "text", None),
    ("Load best subtitle automatically", "subtitle_auto", "bool", None),
    ("Language filter choices", "language_choices", "text", None),
    ("Player", "player_type", "choice", ["4097", "5002", "5001"]),
    ("Cache folder", "cache_dir", "text", None),
    ("Debug log (/tmp/debridflix.log)", "debug", "bool", None),
]


# Settings files without "version" come from releases that wrote every value, defaults included.
# For those, values equal to an old default are dropped once so the current default applies.
# Files with a version contain only what the user changed, so nothing is dropped from them.
VERSION = 2
LEGACY_DEFAULTS = {"subtitle_languages": "nl,en", "tmdb_language": "en-US", "subtitle_auto": False}

# How choice values are shown (translated with _() where they are displayed)
CHOICE_LABELS = {"auto": "auto", "any": "any", "en": "English", "de": "Deutsch", "nl": "Nederlands", "orion": "Orion", "torrentio": "Torrentio",
                 "hd4k": "4K", "hd1080": "1080p", "hd720": "720p"}


class Settings(object):
    def __init__(self, path=None):
        self.path = path or CONFIG_PATH
        self.data = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(self.path, "r") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                if not stored.get("version"):
                    for key, old in LEGACY_DEFAULTS.items():
                        if key in stored and stored[key] == old:
                            del stored[key]
                stored.pop("version", None)
                self.data.update(stored)
        except (IOError, OSError, ValueError):
            pass

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as fh:
            # only what differs from the defaults, so improved defaults reach existing installs
            changed = dict((k, v) for k, v in self.data.items() if k not in DEFAULTS or DEFAULTS[k] != v)
            changed["version"] = VERSION
            json.dump(changed, fh, indent=2, sort_keys=True)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def _key(self, key):
        """audio_languages -> audio_languages@nl while the language is Dutch (see PER_LANGUAGE)."""
        if key in PER_LANGUAGE:
            from .i18n import language
            special = "%s@%s" % (key, language())
            if special in self.data or special in DEFAULTS:
                return special
        return key

    def get(self, key):
        key = self._key(key)
        return self.data.get(key, DEFAULTS.get(key))

    def set(self, key, value, save=True):
        self.data[self._key(key)] = value
        if save:
            self.save()

    def update(self, values):
        self.data.update((self._key(k), v) for k, v in values.items())
        self.save()

    def list(self, key):
        return [x.strip() for x in str(self.get(key) or "").split(",") if x.strip()]
