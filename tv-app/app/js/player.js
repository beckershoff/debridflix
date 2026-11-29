/* Player: Samsung AVPlay on the box relay URL. Picks the preferred audio language, loads subtitles
   (embedded track in the file, else online via the box) and draws online ones in #subtitle. */
var LANG = { en: "en", eng: "en", english: "en", de: "de", ger: "de", deu: "de", german: "de", deutsch: "de",
             nl: "nl", nld: "nl", dut: "nl", dutch: "nl", nederlands: "nl", fr: "fr", fre: "fr", fra: "fr", es: "es", spa: "es", it: "it", ita: "it",
             tr: "tr", tur: "tr", ru: "ru", rus: "ru", pt: "pt", por: "pt", pl: "pl", pol: "pl" };

function langCode(text) {
    var t = String(text || "").toLowerCase().replace(/^\s+|\s+$/g, "");
    return LANG[t] || LANG[t.split(/[^a-z]/)[0]] || "";
}

function rankOf(code, wanted) {
    var i = wanted.indexOf(code);
    return i < 0 ? wanted.length : i;
}

function clock(ms) {
    var s = Math.floor((ms || 0) / 1000), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
    s = s % 60;
    return (h ? h + ":" + (m < 10 ? "0" : "") : "") + m + ":" + (s < 10 ? "0" : "") + s;
}

function Player(item, season, episode, title, url) {
    this.item = item;
    this.season = season;
    this.episode = episode;
    this.titleText = title;
    this.url = url;
    this.node = el("div", "screen");   // empty: the video is behind #ui, which is hidden while playing
    this.cues = null;
    this.cueIndex = 0;
    this.embedded = [];                // [{index, code}]
    this.menu = null;
    this.osdTimer = null;
    this.subTimer = null;
    this.closedDown = false;
}

Player.prototype.shown = function () {
    if (this.started) { return; }
    this.started = true;
    var self = this, av = webapis.avplay;
    document.body.className = "playing";
    this.osd(T.loading);
    try {
        av.open(this.url);
        av.setDisplayRect(0, 0, 1920, 1080);
        av.setListener({
            onbufferingstart: function () { self.osd(T.loading); },
            onbufferingcomplete: function () { self.osd(); },
            onstreamcompleted: function () { self.leave(); },
            onerror: function (e) { log("avplay error " + e); toast(String(e), 8); self.leave(); },
            onsubtitlechange: function (duration, text) {
                if (self.subMode === "embedded") { self.showSubtitle(text); }
            }
        });
        av.prepareAsync(function () { self.prepared(); }, function (e) {
            log("prepare failed " + e);
            toast(String(e), 8);
            self.leave();
        });
    } catch (e) {
        log("avplay " + e);
        toast(String(e), 8);
        this.leave();
    }
};

Player.prototype.prepared = function () {
    var av = webapis.avplay, tracks = [], audio = [], i, info;
    if (this.closedDown) { return; }   // left (RETURN) while it was still loading
    try { tracks = av.getTotalTrackInfo(); } catch (e) { log("track info " + e); }
    for (i = 0; i < tracks.length; i++) {
        info = {};
        try { info = JSON.parse(tracks[i].extra_info || "{}"); } catch (ignore) {}
        if (tracks[i].type === "AUDIO") { audio.push({ index: tracks[i].index, code: langCode(info.language) }); }
        if (tracks[i].type === "TEXT") { this.embedded.push({ index: tracks[i].index, code: langCode(info.track_lang) }); }
    }
    // audio: first preferred language that exists (e.g. English, else German)
    var wanted = PREFS.audio || ["en", "de"], best = null;
    for (i = 0; i < audio.length; i++) {
        if (audio[i].code && (best === null || rankOf(audio[i].code, wanted) < rankOf(best.code, wanted))) { best = audio[i]; }
    }
    log("audio " + JSON.stringify(audio) + " -> " + (best && best.code) + " | text " + this.embedded.length + " tracks");
    try { av.play(); } catch (e) { log("play " + (e.name || e)); toast(String(e.name || e), 8); this.leave(); return; }
    this.osd();
    // Tizen 2.3 only switches tracks while PLAYING (READY gives PLAYER_ERROR_INVALID_OPERATION)
    if (best && audio.length > 1 && rankOf(best.code, wanted) < wanted.length) { this.selectTrack("AUDIO", best.index); }
    if (PREFS.subtitle_auto) { this.autoSubtitles(); }
};

/* setSelectTrack once the player is really playing; retries for up to ~10 s */
Player.prototype.selectTrack = function (type, index, done, tries) {
    var self = this, av = webapis.avplay, state = "";
    tries = tries || 0;
    try { state = av.getState(); } catch (ignore) {}
    if (state !== "PLAYING" && tries < 40) {
        setTimeout(function () { if (!self.closedDown) { self.selectTrack(type, index, done, tries + 1); } }, 250);
        return;
    }
    try {
        av.setSelectTrack(type, index);
        log(type + " track " + index + " selected");
        if (done) { done(); }
    } catch (e) {
        if (tries < 40) {
            setTimeout(function () { if (!self.closedDown) { self.selectTrack(type, index, done, tries + 1); } }, 250);
        } else {
            log(type + " select failed " + (e.name || "") + " " + (e.message || e));
        }
    }
};

/* --- subtitles ---------------------------------------------------------------------------------- */
Player.prototype.autoSubtitles = function () {
    var self = this, wanted = PREFS.subtitles || ["de", "en"], best = null, i;
    for (i = 0; i < this.embedded.length; i++) {
        var r = rankOf(this.embedded[i].code, wanted);
        if (r < wanted.length && (best === null || r < best.rank)) { best = { rank: r, track: this.embedded[i] }; }
    }
    if (best && best.rank === 0) { this.useEmbedded(best.track); return; }   // first language, no download
    this.searchOnline(function (list) {
        var online = list[0], onlineRank = online ? rankOf(online.language, wanted) : wanted.length;
        if (best && best.rank <= onlineRank) { self.useEmbedded(best.track); }
        else if (online && onlineRank < wanted.length) { self.useOnline(online); }
    });
};

Player.prototype.searchOnline = function (done) {
    var self = this;
    if (this.onlineList) { done(this.onlineList); return; }
    api("subtitles", { imdb: this.item.imdb, season: this.season, episode: this.episode }, function (data) {
        self.onlineList = data.subtitles || [];
        done(self.onlineList);
    }, function (message) { log("subtitles " + message); done([]); });
};

Player.prototype.subtitlesOff = function () {
    this.subMode = null;
    this.cues = null;
    clearInterval(this.subTimer);
    this.showSubtitle("");
    try { webapis.avplay.setSilentSubtitle(true); } catch (ignore) {}
};

Player.prototype.useEmbedded = function (track) {
    var self = this;
    this.subtitlesOff();
    this.selectTrack("TEXT", track.index, function () {
        try { webapis.avplay.setSilentSubtitle(false); } catch (e) { log("subtitle visible " + e); }
        self.subMode = "embedded";
    });
};

Player.prototype.useOnline = function (entry) {
    var self = this;
    api("subtitle", { id: entry.id }, function (data) {
        self.subtitlesOff();
        self.cues = data.cues || [];
        self.cueIndex = 0;
        self.subMode = "online";
        self.subTimer = setInterval(function () { self.subtitleTick(); }, 250);
    }, function (message) { toast(message); });
};

Player.prototype.subtitleTick = function () {
    if (!this.cues || !this.cues.length) { return; }
    var now = 0, cues = this.cues, i = this.cueIndex;
    try { now = webapis.avplay.getCurrentTime(); } catch (ignore) { return; }
    if (i >= cues.length || cues[i][0] > now) { i = 0; }   // after seeking back
    while (i < cues.length - 1 && cues[i][1] < now) { i++; }
    this.cueIndex = i;
    this.showSubtitle(cues[i][0] <= now && now <= cues[i][1] ? cues[i][2] : "");
};

Player.prototype.showSubtitle = function (text) {
    var node = document.getElementById("subtitle");
    if (node.textContent !== text) { setText(node, text); }
};

Player.prototype.openMenu = function () {
    var self = this;
    var box = el("div", "overlay-menu", null, document.body);
    el("div", "head", T.subtitles, box);
    var list = new List(el("div", "menu-list", null, box), 52, 14);
    var items = this.embedded.map(function (t, n) {
        return { label: fmt(T.in_video, t.code ? t.code.toUpperCase() : fmt(T.track, n + 1)), embedded: t };
    });
    var fill = function (online) {
        var all = items.concat(online.map(function (o) { return { label: o.label, online: o }; }));
        all.push({ label: T.subtitles_off, off: true });
        list.set(all);
    };
    fill([]);
    this.menu = { node: box, list: list };
    this.searchOnline(function (online) { if (self.menu && self.menu.list === list) { fill(online); } });
};

Player.prototype.closeMenu = function () {
    if (this.menu) { document.body.removeChild(this.menu.node); this.menu = null; }
};

/* --- OSD, keys, leaving ------------------------------------------------------------------------- */
Player.prototype.osd = function (message) {
    var self = this, node = document.getElementById("osd"), av = webapis.avplay, now = 0, total = 0;
    try { now = av.getCurrentTime(); total = av.getDuration(); } catch (ignore) {}
    node.innerHTML = "";
    el("div", "title", this.titleText, node);
    el("div", "time", message || (clock(now) + " / " + clock(total)), node);
    var bar = el("div", "bar", null, node);
    el("div", null, null, bar).style.width = (total ? Math.round(now / total * 100) : 0) + "%";
    el("div", "hint", T.player_hint, node);
    node.style.display = "block";
    clearTimeout(this.osdTimer);
    if (!message) { this.osdTimer = setTimeout(function () { node.style.display = "none"; }, 5000); }
};

Player.prototype.onKey = function (code) {
    var av = webapis.avplay, state = "";
    if (this.menu) {
        if (this.menu.list.key(code)) { return; }
        var choice = this.menu.list.current();
        if (code === KEY.ENTER && choice) {
            this.closeMenu();
            if (choice.embedded) { this.useEmbedded(choice.embedded); }
            else if (choice.online) { this.useOnline(choice.online); }
            else { this.subtitlesOff(); }
        } else if (code === KEY.RETURN || code === KEY.BLUE) {
            this.closeMenu();
        }
        return;
    }
    try { state = av.getState(); } catch (ignore) {}
    if (code === KEY.ENTER || code === KEY.PLAYPAUSE || code === KEY.PLAY || code === KEY.PAUSE) {
        if (state === "PLAYING" && code !== KEY.PLAY) { av.pause(); } else if (state === "PAUSED") { av.play(); }
        this.osd();
    } else if (code === KEY.LEFT || code === KEY.RIGHT || code === KEY.REW || code === KEY.FF) {
        var ms = (code === KEY.REW || code === KEY.FF) ? 60000 : 10000;
        this.seek(code === KEY.RIGHT || code === KEY.FF ? ms : -ms);
    } else if (code === KEY.BLUE) {
        this.openMenu();
    } else if (code === KEY.UP || code === KEY.DOWN) {
        this.osd();
    } else if (code === KEY.RETURN || code === KEY.STOP || code === KEY.EXIT) {
        this.leave();
    }
};

/* Relative seek. Repeated presses add up (target is kept until the player has jumped).
   seekTo with an absolute position is the most reliable on Tizen 2.3; jumpForward/Backward as fallback. */
Player.prototype.seek = function (delta) {
    var self = this, av = webapis.avplay, now = 0, total = 0;
    try { now = av.getCurrentTime(); total = av.getDuration(); } catch (ignore) {}
    var from = this.seekTarget !== undefined && this.seekTarget !== null ? this.seekTarget : now;
    var target = Math.max(0, Math.min(total ? total - 5000 : from + delta, from + delta));
    this.seekTarget = target;
    var done = function () { self.seekTarget = null; self.osd(); };
    var failed = function (e) {
        log("seekTo failed " + (e && (e.name || e.message) || e) + ", trying jump");
        try {
            if (delta > 0) { av.jumpForward(Math.abs(target - now)); } else { av.jumpBackward(Math.abs(now - target)); }
        } catch (e2) { log("jump failed " + (e2.name || "") + " " + (e2.message || e2)); }
        done();
    };
    try {
        av.seekTo(target, done, failed);
    } catch (e) {
        failed(e);
    }
    this.osd(clock(target) + " / " + clock(total));
};

Player.prototype.leave = function () {
    if (this.closedDown) { return; }
    this.closedDown = true;
    this.closeMenu();
    this.subtitlesOff();
    clearTimeout(this.osdTimer);
    document.getElementById("osd").style.display = "none";
    try { webapis.avplay.stop(); webapis.avplay.close(); } catch (ignore) {}
    document.body.className = "";
    Screens.back();
};
