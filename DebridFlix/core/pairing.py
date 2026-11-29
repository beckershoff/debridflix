"""Phone pairing: a small web page served by the box while the pairing screen is open.

The TV shows a QR code with http://<box-ip>:<port>/<random token>/ . The page walks through the setup
in steps (catalogue, debrid service, Orion, Trakt, subtitles, language), links to where each key is
found, checks a key right after it is saved and links Real-Debrid / AllDebrid / Trakt with their
device codes. LAN only, plain HTTP, the token changes every time the screen is opened, and saved
secrets are never sent back to the phone (only "saved").
"""
import html
import json
import os
import secrets
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .i18n import _, language
from .settings import CHOICE_LABELS, SETUP_FIELDS

SECRET_MARKERS = ("_key", "_token", "_secret", "_password")
LINKABLE = (("orion", "Orion"), ("realdebrid", "Real-Debrid"), ("alldebrid", "AllDebrid"), ("trakt", "Trakt"))

# (id, title, intro, required, setting keys, link buttons). Every other SETUP_FIELDS entry goes to "Advanced".
GROUPS = (
    ("catalog", "Film and series catalogue",
     "Posters, titles and descriptions come from TMDB. A free account is enough.", True, ("tmdb_key",), ()),
    ("debrid", "Debrid service",
     "Plays the films and series. Enter at least one service; several work too.", True,
     ("pm_key", "rd_token", "tb_key", "ad_key", "dl_key"), ("realdebrid", "alldebrid")),
    ("orion", "Stream search (Orion)",
     "Recommended: finds more releases, German ones too. Without it the free Torrentio search is used.", False,
     ("orion_user_key",), ("orion",)),
    ("usenet", "German releases (Usenet)",
     "For German dubs: most are posted to Usenet, not to torrent sites. A Usenet indexer finds them; Premiumize "
     "downloads them first (this can take hours), then they play at once. Needs an indexer account.", False,
     ("nzb_url", "nzb_key"), ()),
    ("torznab", "More torrent sources (Prowlarr / Jackett)",
     "Optional: your own Prowlarr or Jackett on a PC or NAS, for example with a German tracker you are a member of. "
     "Public trackers are already searched through Orion / Torrentio.", False, ("torznab_url", "torznab_key"), ()),
    ("trakt", "Watchlist (Trakt)",
     "Optional: your Trakt watchlist as rows on the home screen.", False,
     ("trakt_client_id", "trakt_client_secret"), ("trakt",)),
    ("subtitles", "Subtitles (OpenSubtitles)",
     "Optional: more subtitles. Without a key a free backup source is used.", False,
     ("os_api_key", "os_username", "os_password"), ()),
    ("language", "Language and playback", "", False,
     ("ui_language", "audio_languages", "tmdb_language", "subtitle_languages", "subtitle_auto",
      "hide_unplayable", "max_resolution", "max_bitrate"), ()),
)

# labels that differ on the phone (the TV labels mention the remote's YELLOW button)
PHONE_LABELS = {"rd_token": "Real-Debrid API token", "ad_key": "AllDebrid API key"}

# where to get each key: (url, how-to)
HELP = {
    "tmdb_key": ("https://www.themoviedb.org/settings/api",
                 "Log in, open Settings > API, create a key and copy the \"API Key\" (32 characters)."),
    "pm_key": ("https://www.premiumize.me/account", "Shown on your account page as \"API Key\"."),
    "rd_token": ("https://real-debrid.com/apitoken", "Easiest: tap \"Link Real-Debrid\" below."),
    "tb_key": ("https://torbox.app/settings", "Settings > API key."),
    "ad_key": ("https://alldebrid.com/apikeys/", "Easiest: tap \"Link AllDebrid\" below."),
    "dl_key": ("https://debrid-link.com/webapp/apikey", ""),
    "orion_user_key": ("https://panel.orionoid.com/", "Easiest: tap \"Link Orion\" below and approve on the Orion page."),
    "trakt_client_id": ("https://trakt.tv/oauth/applications/new",
                        "Create an app (any name, redirect URI urn:ietf:wg:oauth:2.0:oob), copy its Client ID, "
                        "save, then tap \"Link Trakt\"."),
    "os_api_key": ("https://www.opensubtitles.com/consumers", "Create a consumer and copy its API key."),
    "torznab_url": ("", "Jackett: Copy Torznab Feed of \"All\" (port 9117). Prowlarr: the indexer's Torznab address (port 9696)."),
    "torznab_key": ("", "Shown at the top of Jackett, or in Prowlarr under Settings > General."),
    "nzb_url": ("", "The web address of any Newznab indexer, e.g. a German one such as SceneNZBs."),
    "nzb_key": ("", "Shown on your profile page at the indexer as \"API key\"."),
}

CSS = """
*{box-sizing:border-box}body{background:#101010;color:#eee;font:16px/1.45 -apple-system,system-ui,sans-serif;margin:0}
main{max-width:600px;margin:auto;padding:16px 14px 60px}
header{display:flex;align-items:center;gap:12px;margin:4px 0 14px}header img{width:52px;height:52px;border-radius:50%}
header b{color:#e50914;font-size:26px;display:block;line-height:1.1}header span{color:#999;font-size:14px}
.progress{background:#1c1c1c;border-radius:12px;padding:14px;margin-bottom:14px}
.bar{height:8px;background:#333;border-radius:4px;overflow:hidden;margin-top:8px}.bar i{display:block;height:100%;background:#46d369;transition:width .4s}
.ready{background:#123d1d;border:1px solid #2c7a3f}.offline{background:#4a1515;border:1px solid #a33;display:none}
.card{background:#1c1c1c;border-radius:12px;margin:0 0 14px;overflow:hidden}
.card summary{display:flex;align-items:center;gap:10px;padding:14px;cursor:pointer;list-style:none}
.card summary::-webkit-details-marker{display:none}.card summary::marker{content:""}
.card summary:after{content:"";flex:none;width:8px;height:8px;border-right:2px solid #777;border-bottom:2px solid #777;
transform:rotate(45deg);margin:0 4px 4px 2px;transition:transform .2s}.card details[open] summary:after{transform:rotate(-135deg);margin-bottom:-4px}
.num{flex:none;width:28px;height:28px;border-radius:50%;background:#333;color:#ccc;display:grid;place-items:center;font-weight:bold;font-size:14px}
.ttl{flex:1;min-width:0}.card h2{font-size:17px;margin:0 0 4px}
.chip{display:inline-block;font-size:12px;padding:2px 9px;border-radius:12px;background:#333;color:#bbb}
.chip.done{background:#1f5f30;color:#c9f5d3}.chip.todo{background:#7a1d1d;color:#ffd5d5}.chip.optional{background:#333;color:#bbb}
.chip.action{background:#7a5a00;color:#ffe9a8}
.done .num{background:#46d369;color:#000}
.body{padding:0 14px 14px}.intro{color:#aaa;font-size:14px;margin:0 0 6px}
label{display:block;margin:14px 0 5px;font-size:14px;color:#ddd}
.help{font-size:13px;color:#999;margin:4px 0 0}.help a{color:#6cb6ff;text-decoration:none;font-weight:600;white-space:nowrap}
input,select{width:100%;padding:12px;border-radius:8px;border:1px solid #444;background:#262626;color:#eee;font-size:16px}
input:focus,select:focus{outline:none;border-color:#e50914}
.saved{font-size:12px;color:#46d369;margin-left:6px}.rm{font-size:12px;color:#ff8a8a;margin-left:8px;cursor:pointer}
.toggle{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:14px 0 0;font-size:14px}
.toggle input{width:auto;transform:scale(1.4)}
button,.btn{display:block;width:100%;padding:13px;margin-top:14px;border:0;border-radius:8px;background:#e50914;color:#fff;
font-size:16px;font-weight:bold;text-align:center;text-decoration:none;cursor:pointer}
button.alt,.btn.alt{background:#333}button:disabled{opacity:.6}
.result{margin-top:10px;font-size:14px}.result div{padding:8px 10px;border-radius:6px;margin-top:6px}
.ok{background:#123d1d;color:#bff0cb}.err{background:#4a1515;color:#ffc9c9}
.linkbox{background:#262626;border-radius:8px;padding:12px;margin-top:8px;display:none;text-align:center}
.code{font-size:30px;letter-spacing:4px;font-weight:bold;color:#46d369;margin:6px 0;user-select:all}
.row{display:flex;gap:8px}.row>*{flex:1}
#toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);background:#333;color:#fff;padding:9px 16px;border-radius:20px;
font-size:14px;opacity:0;transition:opacity .3s;pointer-events:none}
"""

JS = """
var T=%(js)s, busy=false, alive=true;
function $(id){return document.getElementById(id)}
function toast(t){var e=$('toast');e.textContent=t;e.style.opacity=1;setTimeout(function(){e.style.opacity=0},1800)}
function req(path,body){return fetch(path,{method:body===undefined?'GET':'POST',
  headers:{'X-Requested-With':'fetch','Content-Type':'application/x-www-form-urlencoded'},body:body}).then(function(r){
  if(!r.ok)throw new Error(r.status);return r.json()})}
function copy(text){var t=document.createElement('textarea');t.value=text;document.body.appendChild(t);t.select();
  try{document.execCommand('copy');toast(T.copied)}catch(e){}document.body.removeChild(t)}
function esc(s){var d=document.createElement('div');d.textContent=s;return d.innerHTML}
function render(st){
  for(var g in st.groups){var c=$('chip_'+g),card=$('card_'+g),v=st.groups[g];if(!c)continue;
    c.className='chip '+v.state;c.textContent=T['state_'+v.state]+(v.detail?' \\u00b7 '+v.detail:'');
    card.classList.toggle('done',v.state=='done')}
  var d=st.required[0],n=st.required[1];$('bar').style.width=(100*d/n)+'%%';
  $('ptext').textContent=d==n?T.all_set:T.progress.replace('%%1',d).replace('%%2',n);
  $('progress').classList.toggle('ready',d==n);
  for(var k in st.saved){var m=$('saved_'+k);if(!m)continue;m.style.display=st.saved[k]?'inline':'none';
    var r=$('rm_'+k);if(r)r.style.display=st.saved[k]?'inline':'none';
    var i=$(k);if(i&&!i.value)i.placeholder=st.saved[k]?T.saved_keep:T.not_set}
  for(var s in st.links){var b=$('lb_'+s),v=st.links[s];if(!b)continue;
    if(v.status=='waiting')b.innerHTML=T.step1+'<a class="btn" target="_blank" href="'+esc(v.url)+'">'+T.open+' '+esc(v.host)+'</a>'+
      (v.code_in_url?'':'<div style="margin-top:10px">'+T.step2+'</div><div class="code">'+esc(v.code)+'</div>'+
      '<button type="button" class="alt" onclick="copy(\\''+esc(v.code)+'\\')">'+T.copy+'</button>')+
      '<div class="help" style="margin-top:10px">'+T.wait+'</div>';
    else if(v.status=='linked')b.innerHTML='<div class="ok" style="padding:8px;border-radius:6px">'+T.linked+'</div>';
    else if(v.status=='error')b.innerHTML='<div class="err" style="padding:8px;border-radius:6px">'+esc(v.message)+'</div>';
    b.style.display=v.status?'block':'none'}}
function poll(){req('state').then(function(st){alive=true;$('offline').style.display='none';render(st)})
  .catch(function(){if(alive){alive=false;$('offline').style.display='block'}})}
function link(s){$('lb_'+s).style.display='block';$('lb_'+s).textContent=T.requesting;req('link/'+s,'').then(poll)}
function clearKey(k){if(!confirm(T.remove_q))return;req('clear','key='+encodeURIComponent(k)).then(function(st){render(st);toast(T.removed)})}
function save(f){
  var btn=f.querySelector('button[type=submit]'),out=f.querySelector('.result'),label=btn.textContent;
  btn.disabled=true;btn.textContent=T.checking;out.innerHTML='';
  req('save',new URLSearchParams(new FormData(f)).toString()).then(function(res){
    render(res.state);
    f.querySelectorAll('input.secret').forEach(function(i){i.value=''});
    out.innerHTML=(res.check.length?res.check:[{ok:true,text:T.saved_ok}]).map(function(c){
      return '<div class="'+(c.ok?'ok':'err')+'">'+esc(c.text)+'</div>'}).join('');
    toast(T.saved_ok)
  }).catch(function(){out.innerHTML='<div class="err">'+T.offline+'</div>'})
  .then(function(){btn.disabled=false;btn.textContent=label});
  return false}
document.querySelectorAll('form.card').forEach(function(f){f.addEventListener('submit',function(e){e.preventDefault();save(f)})});
render(%(state)s);setInterval(poll,2500);
"""

PAGE = """<!doctype html><html lang="%(lang)s"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#101010">
<title>%(t_title)s</title><style>%(css)s</style></head><body><main>
<header><img src="logo.png" alt=""><div><b>DebridFlix</b><span>%(t_sub)s</span></div></header>
<div class="progress offline" id="offline">%(t_offline)s</div>
<div class="progress%(ready)s" id="progress"><span id="ptext">%(ptext)s</span><div class="bar"><i id="bar" style="width:%(pct)d%%"></i></div></div>
%(notice)s
%(cards)s
</main><div id="toast"></div><script>%(script)s</script></body></html>"""


def local_ip():
    """The box's LAN address (no packet is actually sent)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def code_in_url(code, url):
    """Orion's direct link carries "HAN-8BH" as /HAN8BH: then the phone needs no code to type."""
    return code in url or code.replace("-", "") in url


def is_secret(key):
    return key.endswith(SECRET_MARKERS)


FIELDS = dict((key, (label, kind, choices)) for label, key, kind, choices in SETUP_FIELDS)


def advanced_keys():
    grouped = set(k for g in GROUPS for k in g[4])
    return tuple(key for _l, key, _k, _c in SETUP_FIELDS if key not in grouped)


class PairingServer(object):
    def __init__(self, app, port=8765, logo_path=None):
        self.app = app
        self.port = port
        self.logo_path = logo_path
        self.token = secrets.token_urlsafe(6)
        self.links = {}    # service -> {"status", "url", "code", "message"}
        self.events = []   # human-readable lines for the TV screen
        self.httpd = None
        self.phone_seen = False
        self.changed = False  # something was saved, removed or linked: the setup form must reload

    # --- lifecycle ------------------------------------------------------
    def start(self):
        handler = self._handler()
        last = None
        for port in ([self.port] if self.port == 0 else range(self.port, self.port + 6)):
            try:
                self.httpd = ThreadingHTTPServer(("0.0.0.0", port), handler)
                break
            except OSError as err:
                last = err
        if not self.httpd:
            raise last
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        thread = threading.Thread(target=self.httpd.serve_forever, name="debridflix-pairing")
        thread.daemon = True
        thread.start()
        return self.url()

    def stop(self):
        httpd, self.httpd = self.httpd, None
        if httpd:
            threading.Thread(target=lambda: (httpd.shutdown(), httpd.server_close())).start()

    def url(self, host=None):
        return "http://%s:%d/%s/" % (host or local_ip(), self.port, self.token)

    # --- state ----------------------------------------------------------
    def group_state(self, gid):
        """(state, detail): state is done / todo (required, missing) / action (needs a tap) / optional."""
        app, s = self.app, self.app.s
        if gid == "catalog":
            return ("done", "TMDB") if s.get("tmdb_key") else ("todo", "")
        if gid == "debrid":
            names = [p.name for p in app.providers()]
            return ("done", ", ".join(names)) if names else ("todo", "")
        if gid == "orion":
            return ("done", "") if app.orion.configured() else ("optional", _("Torrentio is used meanwhile"))
        if gid == "trakt":
            if app.trakt.configured():
                return "done", ""
            return ("action", _("tap Link Trakt")) if app.trakt.has_app() else ("optional", "")
        if gid == "usenet":
            if not app.usenet.configured():
                return "optional", ""
            return ("done", app.usenet.host()) if any(p.usenet for p in app.providers()) else ("action", _("needs Premiumize"))
        if gid == "torznab":
            return ("done", app.torznab.host()) if app.torznab.configured() else ("optional", "")
        if gid == "subtitles":
            return ("done", "") if s.get("os_api_key") else ("optional", _("free backup source in use"))
        return "done", ""

    def summary(self):
        """[(title, state, detail)] for the TV screen and the phone's progress bar."""
        return [(_(title), required) + self.group_state(gid) for gid, title, _i, required, _k, _l in GROUPS
                if gid != "language"]

    def required_progress(self):
        required = [self.group_state(g[0])[0] == "done" for g in GROUPS if g[3]]
        return sum(required), len(required)

    def ready(self):
        done, total = self.required_progress()
        return done == total

    def state(self):
        return {"groups": dict((g[0], dict(zip(("state", "detail"), self.group_state(g[0])))) for g in GROUPS),
                "required": list(self.required_progress()), "links": self.links,
                "saved": dict((key, bool(self.app.s.get(key))) for _l, key, _k, _c in SETUP_FIELDS if is_secret(key))}

    # --- actions --------------------------------------------------------
    def save(self, form):
        values = {}
        for _label, key, kind, choices in SETUP_FIELDS:
            if key not in form:
                continue
            value = form[key].strip()
            if kind == "bool":
                values[key] = value == "yes"
            elif kind == "choice":
                if value in choices:
                    values[key] = value
            elif value or not is_secret(key):
                values[key] = value
        self.app.s.update(values)
        self.changed = True
        self.events.append(_("Settings saved from the phone"))
        return [key for key in values if is_secret(key)]

    def clear(self, key):
        if key in FIELDS and is_secret(key):
            self.app.s.set(key, "")
            self.changed = True
            self.events.append(_("A key was removed from the phone"))

    def check(self, gid):
        """Tries the keys of one step right after saving: [{"ok": bool, "text": str}]."""
        app, out = self.app, []

        def attempt(fn, ok_text, name=""):
            try:
                out.append({"ok": True, "text": ok_text(fn())})
            except Exception as err:
                text = str(err)
                out.append({"ok": False, "text": text if not name or text.startswith(name) else "%s: %s" % (name, text)})

        if gid == "catalog" and app.tmdb.configured():
            attempt(app.tmdb.check, lambda _r: _("TMDB: the key works"))
        elif gid == "debrid":
            for provider in app.providers():
                attempt(provider.account, lambda info, p=provider: _("%s: OK - %s") % (p.name, info), provider.name)
        elif gid == "orion" and app.orion.configured():
            attempt(app.orion.account, lambda info: _("Orion: OK - %s") % info)
        elif gid == "usenet" and app.usenet.configured():
            attempt(app.usenet.check, lambda info: _("Usenet indexer: OK - %s") % info)
        elif gid == "torznab" and app.torznab.configured():
            attempt(app.torznab.check, lambda info: _("Prowlarr/Jackett: OK - %s") % info)
        elif gid == "trakt" and app.trakt.configured():
            attempt(app.trakt.account, lambda info: _("Trakt: OK - %s") % info)
        return out

    def link(self, service):
        names = dict(LINKABLE)
        if service not in names:
            return
        target = {"trakt": self.app.trakt, "orion": self.app.orion}.get(service) or self.app.provider(service)
        try:
            state = target.auth_start()
        except Exception as err:
            self.links[service] = {"status": "error", "message": str(err)}
            return
        url = state["url"]
        if service == "trakt":
            url = url.rstrip("/") + "/" + state["code"]
        self.links[service] = {"status": "waiting", "url": url, "code": state["code"],
                               "host": urllib.parse.urlsplit(url).netloc, "code_in_url": code_in_url(state["code"], url)}

        def wait():
            deadline = time.time() + state.get("expires", 600)
            while self.httpd and time.time() < deadline:
                time.sleep(max(2, int(state.get("interval", 5))))
                try:
                    if target.auth_poll(state):
                        self.links[service] = {"status": "linked"}
                        self.changed = True
                        self.events.append(_("%s linked") % names[service])
                        return
                except Exception as err:
                    self.links[service] = {"status": "error", "message": str(err)}
                    return
            self.links[service] = {"status": "error", "message": _("The code expired. Try again.")}

        thread = threading.Thread(target=wait)
        thread.daemon = True
        thread.start()

    # --- page -----------------------------------------------------------
    def field(self, key):
        s = self.app.s
        text, kind, choices = FIELDS[key]
        text = PHONE_LABELS.get(key, text)
        value = s.get(key)
        url, how = HELP.get(key, ("", ""))
        help_html = ""
        if url or how:
            help_html = '<div class="help">%s%s</div>' % (
                html.escape(_(how)) + " " if how else "",
                '<a target="_blank" rel="noopener" href="%s">%s &#8599;</a>' % (html.escape(url, True), html.escape(_("Get key"))) if url else "")
        if kind == "bool":
            return ('<label class="toggle"><span>%s</span><input type="hidden" name="%s" value="no">'
                    '<input type="checkbox" id="%s" name="%s" value="yes"%s></label>%s') % (
                html.escape(_(text)), key, key, key, " checked" if value else "", help_html)
        head = '<label for="%s">%s' % (key, html.escape(_(text)))
        if is_secret(key):
            head += '<span class="saved" id="saved_%s"%s>%s</span><span class="rm" id="rm_%s" onclick="clearKey(\'%s\')"%s>%s</span>' % (
                key, "" if value else ' style="display:none"', html.escape(_("saved")), key, key,
                "" if value else ' style="display:none"', html.escape(_("remove")))
        head += "</label>"
        if kind == "choice":
            options = "".join('<option value="%s"%s>%s</option>' % (html.escape(c, True), " selected" if c == str(value) else "",
                                                                   html.escape(_(CHOICE_LABELS.get(c, c)))) for c in choices)
            return '%s<select id="%s" name="%s">%s</select>%s' % (head, key, key, options, help_html)
        common = 'id="%s" name="%s" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"' % (key, key)
        if is_secret(key):
            return '%s<input class="secret" %s placeholder="%s">%s' % (
                head, common, html.escape(_("saved - leave empty to keep") if value else _("not set")), help_html)
        return '%s<input %s value="%s">%s' % (head, common, html.escape(str(value or ""), True), help_html)

    def card(self, number, gid, title, intro, keys, links, open_=True):
        state, detail = self.group_state(gid) if gid != "advanced" else ("optional", "")
        chip = '<span class="chip %s" id="chip_%s">%s%s</span>' % (
            state, gid, html.escape(_(STATE_LABELS[state])), html.escape(" \u00b7 " + detail) if detail else "")
        link_html = "".join(
            '<button type="button" class="alt" onclick="link(\'%s\')">%s</button><div class="linkbox" id="lb_%s"></div>' % (
                svc, html.escape(_("Link %s") % name), svc) for svc, name in LINKABLE if svc in links)
        body = ('<div class="body">%s%s%s<input type="hidden" name="_group" value="%s">'
                '<button type="submit">%s</button><div class="result"></div></div>') % (
            '<p class="intro">%s</p>' % html.escape(_(intro)) if intro else "",
            "".join(self.field(k) for k in keys), link_html, gid, html.escape(_("Save and check")))
        summary = '<summary><span class="num">%s</span><div class="ttl"><h2>%s</h2>%s</div></summary>' % (
            number, html.escape(_(title)), chip)
        return '<form class="card%s" id="card_%s" method="post" action="save"><details%s>%s%s</details></form>' % (
            " done" if state == "done" else "", gid, " open" if open_ else "", summary, body)

    def page(self, saved=False):
        cards = []
        for number, (gid, title, intro, required, keys, links) in enumerate(GROUPS, 1):
            state = self.group_state(gid)[0]
            cards.append(self.card(number, gid, title, intro, keys, links, open_=state != "done" or gid == "language"))
        cards.append(self.card("+", "advanced", "Advanced", "", advanced_keys(), (), open_=False))
        done, total = self.required_progress()
        notice = '<div class="progress ready">%s</div>' % html.escape(_("Saved. You can close this page or keep going.")) if saved else ""
        js = {"copied": _("Code copied"), "saved_keep": _("saved - leave empty to keep"), "not_set": _("not set"),
              "checking": _("Saving and checking..."), "saved_ok": _("Saved"), "offline": _("The pairing screen on the TV was closed. Open it again to continue."),
              "requesting": _("Requesting a code..."), "open": _("Open"), "copy": _("Copy code"),
              "step1": _("1. Open the page and log in:"), "step2": _("2. Enter this code:"),
              "wait": _("Waiting for approval... this page updates by itself."), "linked": _("Linked."),
              "remove_q": _("Remove this key from the box?"), "removed": _("Removed"),
              "all_set": _("All set! Your catalogue is on the TV now."), "progress": _("Required steps: %1 of %2 done")}
        for state, text in STATE_LABELS.items():
            js["state_" + state] = _(text)
        return PAGE % {"lang": language(), "css": CSS, "cards": "\n".join(cards), "notice": notice,
                       "script": JS % {"js": json.dumps(js), "state": json.dumps(self.state()).replace("</", "<\\/")}, "pct": 100 * done // total,
                       "ready": " ready" if done == total else "",
                       "ptext": html.escape(js["all_set"] if done == total else js["progress"].replace("%1", str(done)).replace("%2", str(total))),
                       "t_title": html.escape(_("DebridFlix pairing")), "t_sub": html.escape(_("Setup from your phone")),
                       "t_offline": html.escape(js["offline"])}

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")  # the token is in the URL: keep it off the key sites
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def _json(self, data):
                self._send(200, json.dumps(data).encode("utf-8"), "application/json")

            def _route(self):
                parts = urllib.parse.urlsplit(self.path)
                prefix = "/%s/" % server.token
                if not parts.path.startswith(prefix):
                    return None, parts
                return parts.path[len(prefix):], parts

            def do_GET(self):
                route, parts = self._route()
                if route is None:
                    self._send(404, b"Not found")
                elif route == "":
                    if not server.phone_seen:
                        server.phone_seen = True
                        server.events.append(_("Phone connected"))
                    self._send(200, server.page("saved=1" in parts.query).encode("utf-8"))
                elif route == "state":
                    self._json(server.state())
                elif route == "status":  # older pages
                    self._json(server.links)
                elif route == "logo.png" and server.logo_path and os.path.exists(server.logo_path):
                    with open(server.logo_path, "rb") as fh:
                        self._send(200, fh.read(), "image/png")
                else:
                    self._send(404, b"Not found")

            def do_POST(self):
                route, _parts = self._route()
                length = min(int(self.headers.get("Content-Length") or 0), 65536)
                body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
                # checkboxes send a hidden "no" and then "yes" when ticked: the last value wins
                form = dict((k, v[-1]) for k, v in urllib.parse.parse_qs(body, keep_blank_values=True).items())
                ajax = self.headers.get("X-Requested-With") == "fetch"
                if route is None:
                    self._send(404, b"Not found")
                elif route == "save":
                    server.save(form)
                    if ajax:
                        self._json({"check": server.check(form.get("_group", "")), "state": server.state()})
                    else:
                        self._send(303, headers={"Location": "/%s/?saved=1#card_%s" % (server.token, form.get("_group", ""))})
                elif route == "clear":
                    server.clear(form.get("key", ""))
                    self._json(server.state())
                elif route.startswith("link/"):
                    server.link(route[5:])
                    self._json({})
                else:
                    self._send(404, b"Not found")

        return Handler


STATE_LABELS = {"done": "done", "todo": "required", "action": "one step left", "optional": "optional"}
