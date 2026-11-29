"""Pairing screen: QR code that opens the box's setup page on your phone, with a live checklist."""
import os

from enigma import eTimer

from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.Pixmap import Pixmap
from Screens.Screen import Screen

from ..core import qr
from ..core.pairing import STATE_LABELS, PairingServer
from .common import GREY, RED, Async, label, screen, set_pixmap
from ..core.i18n import _

LOGO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logo.png")
GREEN = "#0046d369"
STEPS = 5          # checklist lines (PairingServer.summary)
STEP_Y, STEP_H = 480, 56
# one label per state and line, shown/hidden: colours never change at runtime (the skin font has no check mark)
STATE_COLORS = (("done", GREEN), ("todo", RED), ("action", "#00e5b80b"), ("optional", GREY))


def _skin():
    body = label("title", 60, 60, 1800, 70, 50)
    body += '<widget name="qr" position="160,250" size="480,480" zPosition="2"/>\n'
    body += label("text", 760, 240, 1060, 150, 32)
    body += label("url", 760, 400, 1060, 50, 32, GREEN)
    for line in range(STEPS):
        for state, color in STATE_COLORS:
            body += label("step%d_%s" % (line, state), 760, STEP_Y + line * STEP_H, 1060, STEP_H, 34, color)
    body += label("events", 760, STEP_Y + STEPS * STEP_H + 20, 1060, 80, 28, GREY)
    body += label("hint", 60, 980, 1800, 40, 26, GREY, 'halign="center"')
    return screen("DebridFlixPair", body)


class PairScreen(Screen, Async):
    skin = _skin()

    def __init__(self, session, app):
        Screen.__init__(self, session)
        self.initAsync()
        self.app = app
        self.server = PairingServer(app, logo_path=LOGO)
        self.seen = -1
        self.shown = None
        self["title"] = Label(_("Set up DebridFlix from your phone"))
        self["qr"] = Pixmap()
        self["text"] = Label(_("Scan the code with your phone's camera (same Wi-Fi as this box). "
                               "The page guides you step by step; this list updates as you go."))
        self["url"] = Label("")
        for line in range(STEPS):
            for state, _color in STATE_COLORS:
                self["step%d_%s" % (line, state)] = Label("")
        self["events"] = Label("")
        self["hint"] = Label(_("The page only works while this screen is open.  OK / EXIT closes it."))
        self["actions"] = ActionMap(["OkCancelActions"], {"ok": self.finish, "cancel": self.finish}, -1)
        self.timer = eTimer()
        self.timer.callback.append(self.tick)
        self.onLayoutFinish.append(self.start)
        self.onClose.append(self.stop)

    def start(self):
        self.showSteps()
        try:
            url = self.server.start()
            path = os.path.join(self.app.s.get("cache_dir"), "pair_qr.png")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(qr.png(qr.encode(url)))
        except Exception as err:
            self["qr"].hide()
            self["url"].setText(_("Could not start pairing: %s") % err)
            return
        if not set_pixmap(self["qr"], path):
            self["qr"].hide()
        self["url"].setText(url)
        self.timer.start(1500)

    def showSteps(self):
        steps = self.server.summary()[:STEPS]
        if steps == self.shown:
            return
        self.shown = steps
        for line in range(STEPS):
            title, _required, state, detail = steps[line] if line < len(steps) else ("", False, "", "")
            text = "%s  -  %s%s" % (title, _(STATE_LABELS.get(state, "")), "  (%s)" % detail if detail else "") if title else ""
            for name, _color in STATE_COLORS:
                widget = self["step%d_%s" % (line, name)]
                widget.setText(text if name == state else "")
                if name == state:
                    widget.show()
                else:
                    widget.hide()
        if self.server.ready():
            self["title"].setText(_("All set! Press OK to start browsing."))
            self["hint"].setText(_("Optional steps can be done now on the phone, or later in Setup."))

    def tick(self):
        events = self.server.events
        if len(events) != self.seen:
            self.seen = len(events)
            self["events"].setText("\n".join(events[-2:]))
            self.showSteps()

    def stop(self):
        self.timer.stop()
        self.server.stop()

    def finish(self):
        self.close(self.server.changed)
