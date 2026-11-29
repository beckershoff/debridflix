/* Home: hero (title, meta, overview) + two poster rows, like DebridFlix/ui/home.py. */
var COLS = 9, STEP = 200, ROW_Y = [450, 754];

function clip(text, limit) {
    text = text || "";
    if (text.length <= limit) { return text; }
    return text.substr(0, limit).replace(/\s+\S*$/, "").replace(/[,.;:-]+$/, "") + "…";
}

function itemMeta(item) {
    var parts = [item.year, item.kind === "movie" ? T.movie : T.series];
    if (item.rating) { parts.push(fmt(T.rating, item.rating)); }
    return parts.filter(function (p) { return p; }).join("   |   ");
}

function Home(home) {
    var self = this;
    this.node = el("div", "screen");
    var brand = el("div", "brand", null, this.node);
    var logo = el("img", null, null, brand);
    logo.src = "icon.png";
    brand.appendChild(document.createTextNode("DebridFlix"));
    this.hint = el("div", "hint", T.home_hint, this.node);
    this.title = el("div", "hero-title", null, this.node);
    this.meta = el("div", "hero-meta", null, this.node);
    this.overview = el("div", "hero-overview", null, this.node);
    this.status = el("div", "status", null, this.node);
    if (home.missing && home.missing.length) {
        setText(this.status, T.setup_needed + home.missing.join("\n"));
    }
    this.rowTitles = [];
    this.rowNodes = [];
    this.cells = [];
    for (var r = 0; r < 2; r++) {
        var title = el("div", "row-title", null, this.node);
        title.style.top = (ROW_Y[r] - 46) + "px";
        var row = el("div", "row", null, this.node);
        row.style.top = ROW_Y[r] + "px";
        var cells = [];
        for (var c = 0; c < COLS; c++) {
            var cell = el("div", "cell", null, row);
            cell.style.left = (c * STEP) + "px";
            cells.push({ node: cell, img: null, label: el("div", "label", null, cell), poster: null });
        }
        this.rowTitles.push(title);
        this.rowNodes.push(row);
        this.cells.push(cells);
    }
    this.rows = home.rows.map(function (r) { return self.makeRow(r.title, { i: r.id }); });
    this.row = 0;
    this.searchBox = null;
    this.langMenu = null;
    this.refresh();
}

Home.prototype.makeRow = function (title, source, items) {
    return { title: title, source: source, items: items || null, loading: false, error: "", sel: 0, offset: 0 };
};

Home.prototype.load = function (row) {
    var self = this;
    row.loading = true;
    var done = function (data) {
        row.items = data.items || [];
        row.loading = false;
        if (data.hide) {  // Trakt watchlist row without a working Trakt login: drop it instead of showing an error
            var at = self.rows.indexOf(row);
            if (at >= 0) { self.rows.splice(at, 1); }
            if (self.row >= self.rows.length || self.row > at) { self.row = Math.max(0, self.row - 1); }
        }
        self.refresh();
    };
    var fail = function (message) { row.items = []; row.loading = false; row.error = message; self.refresh(); };
    if (row.source.q !== undefined) {
        api("search", { q: row.source.q }, done, fail);
    } else {
        api("row", { i: row.source.i }, done, fail);
    }
};

Home.prototype.current = function () {
    var row = this.rows[this.row];
    return row && row.items && row.items[row.sel];
};

Home.prototype.refresh = function () {
    for (var d = 0; d < 2; d++) {
        var row = this.rows[this.row + d];
        if (row && row.items === null && !row.loading) { this.load(row); }
        var text = "";
        if (row) {
            text = row.title + (row.loading ? "   (" + T.loading + ")" : row.error ? "   - " + row.error :
                   row.items && !row.items.length ? T.nothing : "");
        }
        setText(this.rowTitles[d], text);
        for (var c = 0; c < COLS; c++) {
            var cell = this.cells[d][c];
            var item = row && row.items && row.items[row.offset + c];
            cell.node.style.visibility = item ? "visible" : "hidden";
            cell.node.className = "cell" + (d === 0 && item && row.offset + c === row.sel ? " focus" : "");
            if (!item) { continue; }
            if (cell.poster !== item.poster) {   // only touch the image when it changes (slow TV)
                cell.poster = item.poster;
                if (cell.img) { cell.node.removeChild(cell.img); cell.img = null; }
                if (item.poster) {
                    cell.img = el("img", null, null, cell.node);
                    cell.img.src = item.poster;
                }
            }
            setText(cell.label, item.poster ? "" : item.title);
        }
    }
    var current = this.current();
    setText(this.title, current ? current.title : "");
    setText(this.meta, current ? itemMeta(current) : "");
    setText(this.overview, current ? clip(current.overview, 380) : "");
};

Home.prototype.move = function (delta) {
    var row = this.rows[this.row];
    if (!row || !row.items || !row.items.length) { return; }
    row.sel = Math.max(0, Math.min(row.items.length - 1, row.sel + delta));
    if (row.sel < row.offset) { row.offset = row.sel; }
    if (row.sel >= row.offset + COLS) { row.offset = row.sel - COLS + 1; }
    this.refresh();
};

Home.prototype.openSearch = function () {
    var self = this;
    var box = el("div", "search", null, this.node);
    el("div", null, T.search, box);
    var input = el("input", null, null, box);
    input.type = "text";
    this.searchBox = box;
    var close = function () {
        if (self.searchBox) { self.node.removeChild(self.searchBox); self.searchBox = null; }
        input.blur();
    };
    input.addEventListener("keydown", function (e) {
        // 13 / 65376 = Enter / IME "Done", 65385 = IME "Cancel"
        if (e.keyCode === 13 || e.keyCode === 65376) {
            var q = input.value.replace(/^\s+|\s+$/g, "");
            close();
            if (q) {
                self.rows = self.rows.filter(function (r) { return r.source.q === undefined; });
                self.rows.unshift(self.makeRow(fmt(T.search_row, q), { q: q }));
                self.row = 0;
                self.refresh();
            }
            e.preventDefault();
        } else if (e.keyCode === 65385 || e.keyCode === KEY.RETURN) {
            close();
            e.preventDefault();
        }
        e.stopPropagation();
    });
    setTimeout(function () { input.focus(); }, 100);
};

/* GREEN: small menu with the languages, each in its own language; the current one is focused */
Home.prototype.openLanguage = function () {
    var box = el("div", "overlay-menu lang-menu", null, this.node), i;
    el("div", "head", T.language || "Taal / Language / Sprache", box);
    var list = new List(el("div", null, null, box), 52, LANGUAGES.length);
    list.set(LANGUAGES, function (item, node) { setText(node, (item.code === UI_LANG ? "•  " : "    ") + item.label); });
    for (i = 0; i < LANGUAGES.length; i++) { if (LANGUAGES[i].code === UI_LANG) { list.move(i); } }
    this.langMenu = { node: box, list: list };
};

Home.prototype.languageKey = function (code) {
    var menu = this.langMenu, chosen;
    if (menu.list.key(code)) { return; }
    if (code === KEY.ENTER) {
        chosen = menu.list.current();
        if (chosen.code !== UI_LANG) { setLanguage(chosen.code); return; }
    }
    if (code === KEY.ENTER || code === KEY.RETURN || code === KEY.GREEN) {
        this.node.removeChild(menu.node);
        this.langMenu = null;
    }
};

Home.prototype.onKey = function (code) {
    if (this.searchBox) { return; }  // keys go to the input field
    if (this.langMenu) { this.languageKey(code); return; }
    if (code === KEY.LEFT) { this.move(-1); }
    else if (code === KEY.RIGHT) { this.move(1); }
    else if (code === KEY.UP && this.row > 0) { this.row--; this.refresh(); }
    else if (code === KEY.DOWN && this.row < this.rows.length - 1) { this.row++; this.refresh(); }
    else if (code === KEY.ENTER) {
        var item = this.current();
        if (item) { Screens.push(new Detail(item)); }
    }
    else if (code === KEY.RED) { this.openSearch(); }
    else if (code === KEY.GREEN) { this.openLanguage(); }
    else if (code === KEY.RETURN || code === KEY.EXIT) { exitApp(); }
};
