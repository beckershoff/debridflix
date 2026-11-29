"""Home screen: hero panel on top, two poster rows below (active row + the next one)."""
from enigma import eTimer

from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.Pixmap import Pixmap
from Screens.Screen import Screen
from Screens.VirtualKeyBoard import VirtualKeyBoard

from .common import BG, GREY, PANEL, RED, Async, label, point, screen, set_pixmap
from ..core.i18n import _
from ..core.settings import CHOICE_LABELS

COLS = 9
POSTER_W, POSTER_H = 154, 231
X0, STEP = 60, 200
ROW_Y = (450, 770)


def clip(text, limit):
    """Shorten at a word boundary with an ellipsis."""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",.;:-") + "\u2026"


def _skin():
    body = '<widget name="logo" position="60,14" size="88,88" alphatest="blend" zPosition="2"/>\n'
    body += label("brand", 165, 28, 400, 60, 46, RED)
    body += label("hint", 580, 40, 1280, 40, 24, GREY, 'halign="right"')
    body += label("title", 60, 110, 1300, 70, 54)
    body += label("meta", 60, 188, 1300, 40, 28, GREY)
    body += label("overview", 60, 236, 1300, 160, 27)
    body += label("status", 1400, 110, 460, 280, 26, GREY, 'halign="right"')
    body += '<widget name="frame" position="%d,%d" size="%d,%d" backgroundColor="%s" zPosition="1"/>\n' % (
        X0 - 6, ROW_Y[0] - 6, POSTER_W + 12, POSTER_H + 12, RED)
    for r in (0, 1):
        body += label("rowtitle%d" % r, 60, ROW_Y[r] - 46, 1700, 38, 30)
        for c in range(COLS):
            x = X0 + c * STEP
            body += ('<widget name="t%d_%d" position="%d,%d" size="%d,%d" font="Regular;22" halign="center" valign="center" '
                     'foregroundColor="%s" backgroundColor="%s" zPosition="2"/>\n') % (r, c, x, ROW_Y[r], POSTER_W, POSTER_H, GREY, PANEL)
            body += '<widget name="p%d_%d" position="%d,%d" size="%d,%d" zPosition="3"/>\n' % (r, c, x, ROW_Y[r], POSTER_W, POSTER_H)
    return screen("DebridFlixHome", body)


class HomeScreen(Screen, Async):
    skin = _skin()

    def __init__(self, session, app):
        Screen.__init__(self, session)
        self.initAsync()
        self.app = app
        self.rows = []
        self.row = 0
        self.pending = set()
        self.cells = {}
        for name in ("brand", "hint", "title", "meta", "overview", "status", "frame", "rowtitle0", "rowtitle1"):
            self[name] = Label("")
        for r in (0, 1):
            for c in range(COLS):
                self["t%d_%d" % (r, c)] = Label("")
                self["p%d_%d" % (r, c)] = Pixmap()
        self["actions"] = ActionMap(["OkCancelActions", "DirectionActions", "ColorActions", "MenuActions"], {
            "ok": self.keyOk, "cancel": self.close, "left": self.keyLeft, "right": self.keyRight,
            "up": self.keyUp, "down": self.keyDown, "red": self.keySearch, "green": self.keyWatchlist,
            "yellow": self.keyCachedOnly, "blue": self.keySetup, "menu": self.keySetup}, -1)
        self["logo"] = Pixmap()
        self.autoPair = eTimer()
        self.autoPair.callback.append(self.openPairing)
        self.onLayoutFinish.append(self.start)

    # --- rows -----------------------------------------------------------
    def start(self):
        self["brand"].setText("DebridFlix")
        from .pair import LOGO
        if not set_pixmap(self["logo"], LOGO):
            self["logo"].hide()
        self.buildRows()
        if self.app.missing_setup():  # first run: go straight to the QR code instead of an empty home screen
            self.autoPair.start(200, True)

    def openPairing(self):
        from .pair import PairScreen
        self.session.openWithCallback(self.setupClosed, PairScreen, self.app)

    def buildRows(self, keep=None):
        self.rows = [self.makeRow(title, loader) for title, loader in self.app.rows()]
        if keep:
            self.rows.insert(0, keep)
        self.row = 0
        missing = self.app.missing_setup()
        self["status"].setText(_("Setup needed:\n") + "\n".join(missing) + _("\n\nBLUE, then YELLOW to pair with your phone") if missing else "")
        self.refresh()
        if self.app.tmdb.configured():
            self.bg(self.app.genre_rows, self.genresLoaded, lambda err: None)

    @staticmethod
    def makeRow(title, loader, search=False):
        # flags, not title matching: titles are translated
        return {"title": title, "loader": loader, "items": None, "loading": False, "error": "", "sel": 0, "offset": 0,
                "watchlist": title in (_("My watchlist - Movies"), _("My watchlist - Series")), "search": search}

    def genresLoaded(self, rows):
        self.rows += [self.makeRow(title, loader) for title, loader in rows]
        self.refresh()

    def loadRow(self, row):
        row["loading"] = True

        def done(items):
            row.update(items=items, loading=False, error="")
            self.refresh()

        def failed(error):
            if row["watchlist"] and row in self.rows:  # Trakt not reachable / login refused: hide, no error text
                index = self.rows.index(row)
                self.rows.remove(row)
                if self.row > index or self.row >= len(self.rows):
                    self.row = max(0, self.row - 1)
                self.refresh()
                return
            row.update(items=[], loading=False, error=str(error))
            self.refresh()

        self.bg(lambda: self.app.load_row(row["loader"]), done, failed)

    def resetRows(self, only_watchlist=False):
        for row in self.rows:
            if row["watchlist"] or not only_watchlist:
                row.update(items=None, sel=0, offset=0)
        self.refresh()

    def current(self):
        if self.row < len(self.rows):
            row = self.rows[self.row]
            if row["items"] and row["sel"] < len(row["items"]):
                return row["items"][row["sel"]]
        return None

    # --- drawing --------------------------------------------------------
    def refresh(self):
        for d in (0, 1):
            index = self.row + d
            row = self.rows[index] if index < len(self.rows) else None
            if row and row["items"] is None and not row["loading"]:
                self.loadRow(row)
            text = ""
            if row:
                text = row["title"]
                if row["loading"]:
                    text += _("   (loading...)")
                elif row["error"]:
                    text += "   - " + row["error"]
                elif not row["items"]:
                    # with "cached only" the filter is the likely reason: say how to change it
                    text += _("   (nothing here - YELLOW changes the filter)") if self.app.browse_cached_only else _("   (nothing here)")
            self["rowtitle%d" % d].setText(text)
            for c in range(COLS):
                item = None
                if row and row["items"] and row["offset"] + c < len(row["items"]):
                    item = row["items"][row["offset"] + c]
                self.drawCell(d, c, item)
        row = self.rows[self.row] if self.row < len(self.rows) else None
        column = (row["sel"] - row["offset"]) if row else 0
        if self["frame"].instance:
            self["frame"].instance.move(point(X0 - 6 + column * STEP, ROW_Y[0] - 6))
        item = self.current()
        if item:
            self["frame"].show()
            self["title"].setText(item["title"])
            parts = [item.get("year") or "", _("Movie") if item["kind"] == "movie" else _("Series")]
            if item.get("rating"):
                parts.append(_("Rating %.1f") % float(item["rating"]))
            self["meta"].setText("   |   ".join(p for p in parts if p))
            self["overview"].setText(clip(item.get("overview") or "", 380))  # 4 lines; a 5th would be cut in half
        else:
            self["frame"].hide()
            for name in ("title", "meta", "overview"):
                self[name].setText("")
        self["hint"].setText(_("OK Details    RED Search    GREEN Watchlist    YELLOW Cached only: %s    BLUE Setup") % self.cachedLabel())

    def drawCell(self, r, c, item):
        text, pix = self["t%d_%d" % (r, c)], self["p%d_%d" % (r, c)]
        if not item:
            text.hide()
            pix.hide()
            self.cells[(r, c)] = None
            return
        text.setText(item["title"])
        text.show()
        path = item.get("poster") or ""
        if path and self.cells.get((r, c)) == path:
            return  # this poster is already on screen
        if set_pixmap(pix, self.app.poster_cached(path)):
            self.cells[(r, c)] = path
            return
        pix.hide()
        self.cells[(r, c)] = None
        if path and path not in self.pending:
            self.pending.add(path)
            self.bg(lambda: self.app.poster_file(path), lambda found: self.posterDone(path, bool(found)), lambda _e: None)

    def posterDone(self, path, ok=True):
        if not ok:
            return  # stays in pending so a broken poster is not retried in a loop
        self.pending.discard(path)
        for d in (0, 1):
            index = self.row + d
            row = self.rows[index] if index < len(self.rows) else None
            if not row or not row["items"]:
                continue
            for c in range(COLS):
                pos = row["offset"] + c
                if pos < len(row["items"]) and row["items"][pos].get("poster") == path:
                    if set_pixmap(self["p%d_%d" % (d, c)], self.app.poster_cached(path)):
                        self.cells[(d, c)] = path

    # --- keys -----------------------------------------------------------
    def move(self, delta):
        if self.row >= len(self.rows):
            return
        row = self.rows[self.row]
        count = len(row["items"] or [])
        if not count:
            return
        row["sel"] = max(0, min(count - 1, row["sel"] + delta))
        if row["sel"] < row["offset"]:
            row["offset"] = row["sel"]
        elif row["sel"] >= row["offset"] + COLS:
            row["offset"] = row["sel"] - COLS + 1
        self.refresh()

    def keyLeft(self):
        self.move(-1)

    def keyRight(self):
        self.move(1)

    def keyUp(self):
        if self.row > 0:
            self.row -= 1
            self.refresh()

    def keyDown(self):
        if self.row < len(self.rows) - 1:
            self.row += 1
            self.refresh()

    def keyOk(self):
        item = self.current()
        if item:
            from .detail import DetailScreen
            self.session.openWithCallback(self.detailClosed, DetailScreen, self.app, item)

    def detailClosed(self, changed=False):
        if changed:
            self.resetRows(only_watchlist=True)

    def keySearch(self):
        self.session.openWithCallback(self.searchEntered, VirtualKeyBoard, title=_("Search movies and series"), text="")

    def searchEntered(self, text):
        if not text:
            return
        self.rows = [r for r in self.rows if not r["search"]]
        self.rows.insert(0, self.makeRow(_("Search: %s") % text, lambda: self.app.tmdb.search(text), search=True))
        self.row = 0
        self.refresh()

    def keyWatchlist(self):
        item = self.current()
        if not item:
            return
        if not self.app.trakt.configured():
            self.showInfo(_("Link Trakt first: BLUE (Setup), then YELLOW."))
            return
        trakt = self.app.trakt

        def toggle():
            return trakt.set_watchlist(item, not trakt.in_watchlist(item))

        def done(state):
            self.showInfo((_("%s added to your Trakt watchlist") if state else _("%s removed from your Trakt watchlist")) % item["title"], 3)
            self.resetRows(only_watchlist=True)

        self.bg(toggle, done)

    def dubLanguage(self):
        """First preferred audio language when it is not English (e.g. German): YELLOW then has a third step."""
        first = (self.app.s.list("audio_languages") or ["en"])[0]
        return "" if first == "en" else first

    def cachedLabel(self):
        if not self.app.browse_cached_only:
            return _("off")
        if self.app.browse_audio:
            return _("ON, %s audio") % _(CHOICE_LABELS.get(self.app.browse_audio, self.app.browse_audio))
        return _("ON")

    def keyCachedOnly(self):
        """off -> cached only -> cached with the dub language (e.g. German audio) -> off.
        The second step needs no extra searches: both use the same remembered search per title."""
        app = self.app
        if not app.browse_cached_only:
            app.browse_cached_only, app.browse_audio = True, ""
        elif not app.browse_audio and self.dubLanguage():
            app.browse_audio = self.dubLanguage()
        else:
            app.browse_cached_only, app.browse_audio = False, ""
        self.resetRows()

    def keySetup(self):
        from .setup import SetupScreen
        self.session.openWithCallback(self.setupClosed, SetupScreen, self.app)

    def setupClosed(self, *_args):
        from .common import enigma_locale
        self.app.apply_language(enigma_locale())  # the language may have changed in Setup
        self.app.tv_server_sync()  # TV app server switched on/off in Setup
        search = [r for r in self.rows if r["search"]]
        self.buildRows(keep=search[0] if search else None)
