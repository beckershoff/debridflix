/* Title page: poster, description, "Find streams" (movies) or seasons -> episodes (series). */
function Detail(item) {
    var self = this;
    this.item = item;
    this.season = null;
    this.seasons = [];
    this.node = el("div", "screen");
    this.poster = el("img", "poster-large", null, this.node);
    if (item.poster_large || item.poster) { this.poster.src = item.poster_large || item.poster; }
    this.title = el("div", "detail-title", item.title, this.node);
    this.meta = el("div", "detail-meta", itemMeta(item), this.node);
    this.overview = el("div", "detail-overview", item.overview, this.node);
    this.list = new List(el("div", "menu", null, this.node), 52, 10);
    this.status = el("div", "detail-status", T.loading, this.node);
    api("detail", { kind: item.kind, tmdb: item.tmdb }, function (data) { self.loaded(data); },
        function (message) { setText(self.status, message); });
}

Detail.prototype.loaded = function (data) {
    var full = data.item, parts;
    this.item.imdb = full.imdb || this.item.imdb;
    this.item.runtime = full.runtime;
    this.item.overview = full.overview || this.item.overview;
    parts = [full.year, full.kind === "movie" ? T.movie : T.series, (full.genres || []).join(", ")];
    if (full.runtime) { parts.push(fmt(T.minutes, full.runtime)); }
    if (full.rating) { parts.push(fmt(T.rating, full.rating)); }
    setText(this.meta, parts.filter(function (p) { return p; }).join("   |   "));
    setText(this.overview, clip(this.item.overview, 900));
    this.seasons = data.seasons || [];
    setText(this.status, "");
    this.showMain();
};

Detail.prototype.showMain = function () {
    this.season = null;
    if (this.item.kind === "movie") {
        this.list.set([{ label: T.find_streams, action: "streams" }]);
    } else {
        this.list.set(this.seasons.map(function (s) {
            return { label: fmt(T.episodes, s.name, s.count), action: "season", value: s.n };
        }));
    }
};

Detail.prototype.showEpisodes = function (season, episodes) {
    this.season = season;
    setText(this.status, fmt(T.season_hint, season));
    this.list.set(episodes.map(function (e) {
        var n = e.n < 10 ? "0" + e.n : String(e.n);
        return { label: "E" + n + "   " + e.name + (e.date ? "   (" + e.date + ")" : ""), action: "episode", value: e.n };
    }));
};

Detail.prototype.onKey = function (code) {
    var self = this, entry;
    if (this.list.key(code)) { return; }
    if (code === KEY.ENTER && (entry = this.list.current())) {
        if (entry.action === "streams") {
            Screens.push(new Streams(this.item, null, null, this.item.title));
        } else if (entry.action === "season") {
            setText(this.status, T.loading);
            api("season", { tmdb: this.item.tmdb, n: entry.value }, function (data) { self.showEpisodes(entry.value, data.episodes); },
                function (message) { setText(self.status, message); });
        } else if (entry.action === "episode") {
            var s = this.season < 10 ? "0" + this.season : this.season, e = entry.value < 10 ? "0" + entry.value : entry.value;
            Screens.push(new Streams(this.item, this.season, entry.value, this.item.title + " S" + s + "E" + e));
        }
    } else if (code === KEY.RETURN) {
        if (this.season !== null) {
            setText(this.status, "");
            this.showMain();
        } else {
            Screens.back();
        }
    }
};
