"""TMDB catalogue: rows, search, details, seasons."""
from . import http
from .i18n import _, tmdb_locale

BASE = "https://api.themoviedb.org/3"
IMAGE = "https://image.tmdb.org/t/p/"


# Teen rows (Tmdb.teens): TMDB genre ids; ratings = (country, allowed certifications, pages to read)
ADULT_ANIMATION = 161919  # TMDB keyword
TEENS = {
    "movie": {"genres": "12|14|878|10751|16",            # adventure, fantasy, sci-fi, family, animation
              "without": "27|53|80|10749|10752|99",       # horror, thriller, crime, romance, war, documentary
              "votes": 300, "ratings": (("NL", "9|12", 3), ("DE", "6|12", 10))},
    "tv": {"genres": "10759|10765|10751|16",              # action & adventure, sci-fi & fantasy, family, animation
           "without": "18|80|99|10764|10767|10763|10766|10762|9648",  # drama, crime, docs, reality, talk, news, soap, kids, mystery
           "votes": 100, "ratings": (("NL", "6|9|12", 4), ("DE", "0|6|12", 8))},
}


class TmdbError(Exception):
    pass


def normalize(raw, kind=None):
    """kind: 'movie' or 'show'."""
    media = raw.get("media_type")
    if not kind:
        kind = "show" if media == "tv" else "movie" if media == "movie" else None
    if kind not in ("movie", "show") or not raw.get("id"):
        return None
    date = raw.get("release_date") or raw.get("first_air_date") or ""
    return {"kind": kind, "tmdb": raw["id"], "imdb": raw.get("imdb_id") or "",
            "title": raw.get("title") or raw.get("name") or "?", "year": date[:4],
            "overview": raw.get("overview") or "", "rating": raw.get("vote_average") or 0,
            "poster": raw.get("poster_path") or "", "backdrop": raw.get("backdrop_path") or ""}


class Tmdb(object):
    def __init__(self, settings, cache=None):
        self.s = settings
        self.cache = cache

    def configured(self):
        return bool(self.s.get("tmdb_key"))

    def _get(self, path, ttl=6 * 3600, **params):
        if not self.configured():
            raise TmdbError(_("TMDB API key is not set"))
        params["language"] = tmdb_locale(self.s.get("tmdb_language"))
        key = "tmdb:%s:%s" % (path, sorted(params.items()))
        if self.cache:
            hit = self.cache.get(key, ttl)
            if hit is not None:
                return hit
        params["api_key"] = self.s.get("tmdb_key")
        try:
            reply = http.request("GET", BASE + path, params=params)
        except http.ApiError as err:
            raise TmdbError("TMDB: %s" % err)
        if self.cache and reply is not None:
            self.cache.set(key, reply)
        return reply or {}

    def check(self):
        """Asks TMDB with the current key, never from the cache. Raises TmdbError when the key is refused."""
        try:
            http.request("GET", BASE + "/configuration", params={"api_key": self.s.get("tmdb_key")})
        except http.ApiError as err:
            raise TmdbError(_("TMDB: the key was refused (%s)") % err if err.status == 401 else "TMDB: %s" % err)
        return True

    @staticmethod
    def _path(kind):
        return "movie" if kind == "movie" else "tv"

    def _list(self, reply, kind=None):
        return [i for i in (normalize(r, kind) for r in reply.get("results") or []) if i]

    def trending(self, kind):
        return self._list(self._get("/trending/%s/week" % self._path(kind)), kind)

    def popular(self, kind):
        return self._list(self._get("/%s/popular" % self._path(kind)), kind)

    def top_rated(self, kind):
        return self._list(self._get("/%s/top_rated" % self._path(kind)), kind)

    def genres(self, kind):
        return [(g["id"], g["name"]) for g in self._get("/genre/%s/list" % self._path(kind), ttl=7 * 86400).get("genres") or []]

    def discover(self, kind, genre_id):
        return self._list(self._get("/discover/%s" % self._path(kind), with_genres=genre_id, sort_by="popularity.desc"), kind)

    def teens(self, kind):
        """Popular titles for ages 10-16: age rating at most 12 in the Netherlands AND in Germany (one country's
        TMDB rating alone lets through e.g. Westworld), teen-friendly genres, no horror/thriller/crime/romance,
        no adult animation. TMDB order of the first country; the second only confirms."""
        rule = TEENS[self._path(kind)]
        lists = []
        for country, ratings, pages in rule["ratings"]:
            found = []
            for page in range(1, pages + 1):
                reply = self._get("/discover/%s" % self._path(kind), ttl=86400, sort_by="popularity.desc",
                                  include_adult="false", certification_country=country, certification=ratings,
                                  with_genres=rule["genres"], without_genres=rule["without"], without_keywords=ADULT_ANIMATION,
                                  page=page, **{"vote_count.gte": rule["votes"]})
                found += reply.get("results") or []
                if page >= (reply.get("total_pages") or 0):
                    break
            lists.append(found)
        confirmed = set(r.get("id") for r in lists[1])
        return self._list({"results": [r for r in lists[0] if r.get("id") in confirmed]}, kind)

    def search(self, query):
        return self._list(self._get("/search/multi", ttl=3600, query=query, include_adult="false"))

    def details(self, kind, tmdb_id):
        """Returns (item, seasons). seasons is a list of (number, name, episode_count) for shows."""
        raw = self._get("/%s/%s" % (self._path(kind), tmdb_id), ttl=86400, append_to_response="external_ids")
        item = normalize(raw, kind) or {"kind": kind, "tmdb": tmdb_id, "title": "?", "year": "", "overview": "",
                                        "rating": 0, "poster": "", "backdrop": "", "imdb": ""}
        item["imdb"] = raw.get("imdb_id") or (raw.get("external_ids") or {}).get("imdb_id") or ""
        item["tvdb"] = (raw.get("external_ids") or {}).get("tvdb_id") or ""  # Usenet indexers search series by TVDB id
        item["genres"] = [g.get("name") for g in raw.get("genres") or []]
        item["runtime"] = raw.get("runtime") or (raw.get("episode_run_time") or [0])[0]
        seasons = [(s.get("season_number"), s.get("name") or _("Season %s") % s.get("season_number"), s.get("episode_count") or 0)
                   for s in raw.get("seasons") or [] if s.get("season_number")]
        return item, seasons

    def season(self, tmdb_id, number):
        raw = self._get("/tv/%s/season/%s" % (tmdb_id, number), ttl=86400)
        return [(e.get("episode_number"), e.get("name") or "", e.get("overview") or "", e.get("air_date") or "")
                for e in raw.get("episodes") or []]

    def by_id(self, kind, tmdb_id):
        return self.details(kind, tmdb_id)[0]

    @staticmethod
    def image_url(path, size="w154"):
        return IMAGE + size + path if path else ""
