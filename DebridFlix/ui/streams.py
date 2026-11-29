"""Stream list with cached / resolution / audio / language filters and send-to-cloud."""
from enigma import RT_HALIGN_LEFT, RT_HALIGN_RIGHT, RT_VALIGN_CENTER, eListboxPythonMultiContent, eServiceReference, eTimer, gFont

from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.MenuList import MenuList
from Components.MultiContent import MultiContentEntryText
from Screens.ChoiceBox import ChoiceBox
from Screens.Screen import Screen

from ..core.debrid import NotReady, Pending
from ..core.models import AUDIO_CHOICES, RESOLUTION_CHOICES, channels_label, human_size
from ..core.service import NotCached
from .common import BG, GREY, Async, label, scale, screen
from ..core.i18n import _

KEY_COLORS = (("red", "#009f1313"), ("green", "#001f771f"), ("yellow", "#00a08500"), ("blue", "#0018188b"))


def _skin():
    body = label("title", 60, 30, 1800, 60, 44)
    body += label("status", 60, 95, 1800, 40, 26, GREY)
    body += ('<widget name="list" position="60,150" size="1800,800" itemHeight="80" backgroundColor="%s" '
             'scrollbarMode="showOnDemand" transparent="1"/>\n') % BG
    for index, (name, color) in enumerate(KEY_COLORS):
        body += ('<widget name="key_%s" position="%d,985" size="430,50" font="Regular;26" halign="center" valign="center" '
                 'foregroundColor="#00ffffff" backgroundColor="%s"/>\n') % (name, 60 + index * 457, color)
    body += label("empty", 160, 330, 1600, 400, 34, extra='halign="center" valign="center"')
    body += label("hint", 60, 1040, 1800, 34, 22, GREY, 'halign="center"')
    return screen("DebridFlixStreams", body)


class StreamList(MenuList):
    def __init__(self):
        MenuList.__init__(self, [], enableWrapAround=True, content=eListboxPythonMultiContent)
        # raw desktop pixels here (not skin-scaled): convert from 1920x1080 units
        self.l.setFont(0, gFont("Regular", scale(30)))
        self.l.setFont(1, gFont("Regular", scale(23)))
        self.l.setItemHeight(scale(80))


def _text(x, w, text, color=0xFFFFFF, font=0, y=4, h=42, align=RT_HALIGN_LEFT):
    return MultiContentEntryText(pos=(scale(x, 0), scale(y)), size=(scale(w, 0), scale(h)), font=font,
                                 flags=align | RT_VALIGN_CENTER, text=text, color=color, color_sel=color)


class StreamsScreen(Screen, Async):
    skin = _skin()

    def __init__(self, session, app, item, season, episode, title):
        Screen.__init__(self, session)
        self.initAsync()
        self.app, self.item, self.season, self.episode, self.title_text = app, item, season, episode, title
        self.streams = None
        self.busy = False
        self["title"] = Label(title)
        self["status"] = Label(_("Searching for streams..."))
        self["empty"] = Label("")  # why the list is empty and which filter to change
        self["hint"] = Label(_("OK Play    MENU Options (download, too-large streams)    EXIT Back"))
        for name, _color in KEY_COLORS:
            self["key_" + name] = Label("")
        self["list"] = StreamList()
        self.waiting = None  # the Usenet stream Premiumize is downloading; polled until it can play
        self.waitTimer = eTimer()
        self.waitTimer.callback.append(self.pollUsenet)
        self.onClose.append(self.waitTimer.stop)
        self["actions"] = ActionMap(["OkCancelActions", "ColorActions", "MenuActions"], {
            "ok": self.keyOk, "cancel": self.close, "red": self.toggleCached, "green": self.cycleResolution,
            "yellow": self.cycleAudio, "blue": self.cycleLanguage, "menu": self.keySend}, -1)
        self.onLayoutFinish.append(self.search)

    def search(self):
        self.updateKeys()
        self.bg(lambda: self.app.find_streams(self.item, self.season, self.episode), self.found, self.searchFailed)

    def found(self, streams):
        self.streams = streams
        self.rebuild()

    def searchFailed(self, error):
        self.streams = []
        self["status"].setText(str(error))
        self["empty"].setText("")

    # --- list -----------------------------------------------------------
    def rebuild(self):
        if self.streams is None:
            return
        providers = self.app.providers()
        keys = [p.key for p in providers]
        shorts = dict((p.key, p.short) for p in providers)
        shown = self.app.stream_filter().apply(self.streams, keys)
        entries = []
        for s in shown:
            on = s.cached_on(keys)
            maybe = s.maybe_on(keys)
            if s.usenet and not on:
                badge, color = _("Usenet: download first"), 0x6CB6FF
            elif on:
                badge, color = _("Cached: ") + " ".join(shorts[k] for k in on), 0x46D369
            elif maybe:
                badge, color = _("Maybe: ") + " ".join(shorts[k] for k in maybe), 0xE5A00D
            else:
                badge, color = _("Not cached"), 0x888888
            audio = channels_label(s.channels) + (" " + s.audio_codec.upper() if s.audio_codec else "")
            extra = "   ".join(x for x in (s.video_codec.upper(), _("%s seeds") % s.seeds if s.seeds else "", s.source) if x)
            entries.append([s,
                            _text(15, 130, s.quality_label),
                            _text(150, 170, human_size(s.size)),
                            _text(330, 250, audio),
                            _text(590, 330, " ".join(l.upper() for l in s.languages[:6]) or "-"),
                            # too much for this box/TV (shown, since hiding is off): say why, in orange
                            _text(930, 520, (_("Too much for this box: %s") % _(s.warning) + ("   " + extra if extra else ""))
                                  if s.warning else extra, 0xE5A00D if s.warning else 0xAAAAAA, 1),
                            _text(1460, 310, badge, color, align=RT_HALIGN_RIGHT),
                            _text(15, 1760, s.name, 0xAAAAAA, 1, 46, 30)])
        self["list"].setList(entries)
        self["empty"].setText(self.app.empty_hint(len(self.streams), len(shown)))
        cached_total = len([s for s in self.streams if s.cached_on(keys)])
        hidden = sum(self.app.last_hidden.values())
        self["status"].setText(_("%s: %d of %d streams shown   |   %d cached on your services") % (
            self.app.stream_source().name, len(shown), len(self.streams), cached_total) +
            (_("   |   %d hidden: too much for this box/TV (%s)") % (hidden, ", ".join(sorted(_(r) for r in self.app.last_hidden))) if hidden else "") +
            (_("   |   Usenet: %s") % self.app.last_usenet_error if self.app.last_usenet_error else "") +
            (_("   |   Prowlarr/Jackett: %s") % self.app.last_torznab_error if self.app.last_torznab_error else "") +
            ("" if providers else _("   |   no debrid service configured")))
        self.updateKeys()

    def updateKeys(self):
        for name, (_key, text, _active) in zip(("red", "green", "yellow", "blue"), self.app.filter_labels()):
            self["key_" + name].setText(text)

    def cycle(self, key, choices):
        current = self.app.s.get(key)
        index = choices.index(current) if current in choices else -1
        self.app.s.set(key, choices[(index + 1) % len(choices)])
        self.rebuild()
        self.updateKeys()

    def toggleCached(self):
        self.app.s.set("filter_cached_only", not self.app.s.get("filter_cached_only"))
        self.rebuild()
        self.updateKeys()

    def cycleResolution(self):
        self.cycle("filter_resolution", RESOLUTION_CHOICES)

    def cycleAudio(self):
        self.cycle("filter_audio", AUDIO_CHOICES)

    def cycleLanguage(self):
        choices = self.app.s.list("language_choices") or ["any"]
        if "any" not in choices:
            choices.insert(0, "any")
        self.cycle("filter_language", choices)

    def currentStream(self):
        current = self["list"].getCurrent()
        return current[0] if current else None

    # --- play / send ----------------------------------------------------
    def keyOk(self):
        stream = self.currentStream()
        if not stream or self.busy:
            return
        self.busy = True
        self["status"].setText(_("Getting the link..."))
        self.bg(lambda: self.app.play(stream, self.season, self.episode), self.resolved, lambda e: self.playFailed(stream, e))

    def pollUsenet(self):
        stream = self.waiting
        if stream is None:
            return
        self.waitTimer.stop()
        self.bg(lambda: self.app.play(stream, self.season, self.episode), self.resolved, lambda e: self.playFailed(stream, e))

    def resolved(self, result):
        self.waiting = None
        self.busy = False
        url, provider = result
        self["status"].setText(_("Playing from %s") % provider.name)
        from .player import DebridFlixPlayer
        sref = eServiceReference(int(self.app.s.get("player_type") or 4097), 0, url)
        sref.setName(self.title_text)
        self.session.open(DebridFlixPlayer, sref, self.app, self.item, self.season, self.episode)

    def playFailed(self, stream, error):
        if isinstance(error, Pending):  # Usenet: Premiumize is still downloading; ask again in a few seconds
            self.waiting = stream
            self["status"].setText(_("%s   %d%%   (EXIT: the download goes on, the film plays at once later)") % (error, int(error.progress * 100)))
            self.waitTimer.start(4000, True)
            return
        self.waiting = None
        self.busy = False
        if isinstance(error, NotCached):
            self["status"].setText(_("Not cached on your services"))
            self.askSend(stream, _("Not cached yet. Start the download on:"))
        elif isinstance(error, NotReady):
            self.rebuild()
            self.showInfo(str(error) + _("\nTry again once the service has finished downloading."))
        else:
            self.rebuild()
            self.showError(error)

    def keySend(self):
        """MENU: download the selected stream to a service, or show / hide streams too much for this box."""
        if self.busy:
            return
        hiding = bool(self.app.s.get("hide_unplayable"))
        choices = [(_("Show streams that are too much for this box") if hiding else
                    _("Hide streams that are too much for this box"), "toggle")]
        if self.currentStream():
            choices.insert(0, (_("Download this torrent on a service"), "send"))
        self.session.openWithCallback(self.menuChosen, ChoiceBox, title=_("Options"), list=choices)

    def menuChosen(self, choice):
        if not choice:
            return
        if choice[1] == "send":
            stream = self.currentStream()
            if stream:
                self.askSend(stream, _("Download this torrent on:"))
            return
        self.app.s.set("hide_unplayable", not self.app.s.get("hide_unplayable"))
        self["list"].setList([])
        self["status"].setText(_("Searching for streams..."))
        self.search()  # limits apply during the search; Orion / indexer answers come from the cache

    def askSend(self, stream, title):
        choices = [(p.name, p.key) for p in self.app.providers()]
        if not choices:
            self.showInfo(_("No debrid service configured. Open Setup from the home screen (BLUE)."))
            return
        self.session.openWithCallback(lambda choice: self.sendChosen(stream, choice), ChoiceBox, title=title, list=choices)

    def sendChosen(self, stream, choice):
        if not choice:
            return
        self["status"].setText(_("Sending to %s...") % choice[0])
        self.bg(lambda: self.app.send(stream, choice[1]), lambda message: (self["status"].setText(message), self.showInfo(message)))
