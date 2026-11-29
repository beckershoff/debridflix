/* Stream list, like DebridFlix/ui/streams.py. Searching, cache checks, filtering and sorting
   (cached first, preferred audio language, quality) all happen on the box. */
function Streams(item, season, episode, title) {
    var self = this;
    this.item = item;
    this.season = season;
    this.episode = episode;
    this.titleText = title;
    this.busy = false;
    this.node = el("div", "screen");
    el("div", "streams-title", title, this.node);
    this.status = el("div", "streams-status", T.searching, this.node);
    this.list = new List(el("div", "stream-list", null, this.node), 84, 10);
    el("div", "streams-hint", T.streams_hint, this.node);
    this.list.set([]);
    api("streams", { kind: item.kind, tmdb: item.tmdb, imdb: item.imdb, title: item.title, runtime: item.runtime,
                     season: season, episode: episode },
        function (data) { self.loaded(data); }, function (message) { setText(self.status, message); });
}

Streams.prototype.loaded = function (data) {
    var status = fmt(T.streams_status, data.source, data.streams.length, data.total, data.cached);
    if (data.hidden) { status += fmt(T.hidden, data.hidden, data.hidden_reasons.join(", ")); }
    setText(this.status, status);
    if (!this.empty) { this.empty = el("div", "streams-empty", "", this.node); }
    setText(this.empty, data.empty_hint || "");  // why nothing is listed and which filter to change
    this.empty.style.display = data.empty_hint ? "block" : "none";
    this.list.set(data.streams, function (s, node) {
        node.className += " stream";
        var cell = function (left, width, text, cls, right) {
            var span = el("span", cls || null, text, node);
            span.style.left = left + "px";
            span.style.width = width + "px";
            if (right) { span.style.textAlign = "right"; }
        };
        cell(15, 130, s.quality);
        cell(150, 170, s.size);
        cell(330, 250, s.audio);
        cell(590, 330, s.languages);
        cell(930, 520, [s.warning, s.codec, s.seeds ? fmt(T.seeds, s.seeds) : "", s.source].filter(function (x) { return x; }).join("   "),
             s.warning ? "warn" : "grey");  // too much for this box/TV: shown, with the reason
        cell(1460, 310, s.badge === "usenet" ? T.usenet : s.badge === "cached" ? T.cached + s.services :
             s.badge === "maybe" ? T.maybe + s.services : T.not_cached, "badge-" + s.badge, true);
        el("span", "name", s.name, node);
    });
};

Streams.prototype.play = function (stream) {
    var self = this;
    api("play", { id: stream.id }, function (data) {
        if (self.gone) { return; }  // left the list while waiting
        if (data.pending) {  // Usenet: Premiumize is still downloading; ask again in a few seconds
            setText(self.status, data.message + "   " + data.progress + "%");
            self.wait = setTimeout(function () { self.play(stream); }, 4000);
            return;
        }
        self.busy = false;
        setText(self.status, self.before);
        Screens.push(new Player(self.item, self.season, self.episode, self.titleText, BASE + data.video));
    }, function (message, kind) {
        if (self.gone) { return; }
        self.busy = false;
        setText(self.status, self.before);
        toast(kind === "not_cached" ? T.not_cached_play : message, 8);
    });
};

Streams.prototype.onKey = function (code) {
    var self = this, stream;
    if (this.list.key(code)) { return; }
    if (code === KEY.ENTER && !this.busy && (stream = this.list.current())) {
        this.busy = true;
        this.before = this.status.textContent;
        setText(this.status, T.getting_link);
        this.play(stream);
    } else if (code === KEY.RETURN) {
        clearTimeout(this.wait);
        this.gone = true;
        Screens.back();
    }
};
