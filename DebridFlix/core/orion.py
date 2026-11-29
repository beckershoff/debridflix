"""Orion (orionoid.com) client: stream search, debrid cache lookup, phone login."""
import time

from . import http
from .models import parse_orion_stream, stream_from_dict, stream_to_dict

API_URL = "https://api.orionoid.com"
# Search findings are kept on flash (App.store), compact (~200 bytes per stream, ~10 KB per title):
# reopening a title within this time costs no Orion quota. Premiumize/TorBox cache flags are asked live
# anyway; a stale Real-Debrid flag only means Play reports "not ready".
TTL_NEW = 86400            # titles from this or last year: new releases keep appearing
TTL_OLD = 7 * 86400        # older titles: the torrent list hardly changes
TTL_EMPTY = 6 * 3600       # "nothing found": ask again sooner
LOOKUP_SERVICES = ("premiumize", "realdebrid", "torbox", "alldebrid", "debridlink", "offcloud")


class OrionError(Exception):
    pass


def find_user_key(data):
    """The user key from an approved login: data.token / data.key / data.user.key ... whichever is there."""
    if isinstance(data, str):
        return data if len(data) >= 20 and data.isalnum() else ""
    if not isinstance(data, dict):
        return ""
    for name in ("keyuser", "token", "key", "userkey"):
        if isinstance(data.get(name), str) and len(data[name]) >= 20:
            return data[name]
    for name in ("user", "key", "token", "keys"):
        found = find_user_key(data.get(name))
        if found:
            return found
    return ""


class Orion(object):
    name = "Orion"

    def __init__(self, settings, log=None, cache=None):
        self.s = settings
        self.log = log or (lambda *a: None)
        self.cache = cache

    def configured(self):
        return bool(self.s.get("orion_app_key") and self.s.get("orion_user_key"))

    def _call(self, user=True, **params):
        if not self.configured() and user:
            raise OrionError("Orion app key and user key are not set")
        body = {"keyapp": self.s.get("orion_app_key")}
        if user:
            body["keyuser"] = self.s.get("orion_user_key")
        body.update(params)
        try:
            reply = http.request("POST", API_URL, data=body, timeout=40)
        except http.ApiError as err:
            raise OrionError("Orion: %s" % err)
        self.log("orion", params.get("mode"), params.get("action"), reply)
        if not isinstance(reply, dict):
            raise OrionError("Orion: unexpected reply")
        return reply

    @staticmethod
    def _ok(reply):
        result = reply.get("result") or {}
        return result.get("status") == "success", result

    def streams(self, kind, imdb=None, tmdb=None, season=None, episode=None, limit=None, ttl=TTL_NEW):
        """kind: 'movie' or 'show'. Returns a list of Stream objects (torrents only).
        ttl: how long earlier findings for the same search are reused (see TTL_NEW / TTL_OLD)."""
        params = {"mode": "stream", "action": "retrieve", "type": kind, "streamtype": "torrent",
                  "limitcount": int(limit or self.s.get("orion_limit") or 50)}
        if imdb:
            params["idimdb"] = str(imdb).replace("tt", "")
        elif tmdb:
            params["idtmdb"] = str(tmdb)
        else:
            raise OrionError("No IMDb or TMDB id for this title")
        if kind == "show":
            params["numberseason"] = season
            params["numberepisode"] = episode
        key = "orion:%s" % sorted(params.items())
        if self.cache:
            age, found = self.cache.entry(key)
            if age is not None and age <= (ttl if found else TTL_EMPTY):
                self.log("orion", "from cache (%d min old)" % (age // 60), params)
                return [stream_from_dict(d) for d in found]
        streams = self._search(params)
        if self.cache:
            self.cache.set(key, [stream_to_dict(s) for s in streams])
        return streams

    def _search(self, params):
        reply = self._call(**params)
        ok, result = self._ok(reply)
        if not ok:
            kind_of_error = str(result.get("type") or "")
            if "missing" in kind_of_error or "nostream" in kind_of_error or "notfound" in kind_of_error:
                return []
            raise OrionError("Orion: %s" % (result.get("message") or result.get("description") or "request failed"))
        return [s for s in (parse_orion_stream(raw) for raw in (reply.get("data") or {}).get("streams") or []) if s]

    # --- login on the phone: auth.orionoid.com/<code> (QR code), no key to copy --------------
    def auth_start(self):
        if not self.s.get("orion_app_key"):
            raise OrionError("Orion: no app key in this build")
        reply = self._call(user=False, mode="user", action="authenticate")
        ok, result = self._ok(reply)
        data = reply.get("data") or {}
        if not ok or not data.get("code"):
            raise OrionError("Orion: %s" % (result.get("message") or "authentication could not start"))
        expires = int(data.get("expiration") or 0) - int(time.time())
        return {"url": data.get("direct") or data.get("link") or "https://auth.orionoid.com", "code": data["code"],
                "interval": int(data.get("interval") or 5), "expires": expires if 0 < expires < 3600 else 600}

    def auth_poll(self, state):
        """True once the user approved on auth.orionoid.com; stores the user key (shape of that reply parsed loosely)."""
        reply = self._call(user=False, mode="user", action="authenticate", code=state["code"])
        ok, result = self._ok(reply)
        kind = str(result.get("type") or "")
        if "pending" in kind:
            return False
        if not ok:
            raise OrionError("Orion: %s" % (result.get("message") or kind or "authentication failed"))
        key = find_user_key(reply.get("data"))
        if not key:
            raise OrionError("Orion: approved, but no user key in the reply (see the debug log)")
        self.s.set("orion_user_key", key)
        return True

    def account(self):
        """Checks the keys (mode=user action=retrieve). Returns a short description; the reply shape is parsed loosely."""
        reply = self._call(mode="user", action="retrieve")
        ok, result = self._ok(reply)
        if not ok:
            raise OrionError("Orion: %s" % (result.get("message") or result.get("description") or result.get("type") or "?"))
        data = reply.get("data") or {}
        subscription = data.get("subscription") if isinstance(data.get("subscription"), dict) else {}
        package = subscription.get("package") if isinstance(subscription.get("package"), dict) else {}
        parts = [str(x) for x in (data.get("username"), package.get("name") or package.get("type")) if x]
        return ", ".join(parts) or "OK"

    def lookup(self, hashes, services):
        """Ask Orion which hashes are cached. Returns {hash: {service: bool}}; empty when unknown."""
        services = [s for s in services if s in LOOKUP_SERVICES]
        if not hashes or not services:
            return {}
        reply = self._call(mode="debrid", action="lookup", type=",".join(services), **{"item[]": list(hashes)})
        ok, _ = self._ok(reply)
        if not ok:
            return {}
        data = reply.get("data")
        out = {}
        entries = []
        if isinstance(data, dict):
            # either {hash: {...}} or {"items"/"lookup": [...]}
            for key in ("items", "lookup", "streams"):
                if isinstance(data.get(key), list):
                    entries = data[key]
                    break
            else:
                entries = [dict(v, hash=k) for k, v in data.items() if isinstance(v, dict)]
        elif isinstance(data, list):
            entries = data
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            infohash = str(entry.get("hash") or entry.get("id") or entry.get("item") or "").lower()
            flags = entry.get("access") if isinstance(entry.get("access"), dict) else entry
            found = dict((s, flags[s]) for s in services if isinstance(flags.get(s), bool))
            if infohash and found:
                out[infohash] = found
        return out
