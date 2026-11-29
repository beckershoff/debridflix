/* Start: texts + preferences from the box, then the home screen. Keys go to the top screen. */
function start() {
    registerKeys();
    var pending = 3, home = null;
    var ready = function () {
        if (--pending > 0) { return; }
        Screens.push(new Home(home));
        log("started, " + home.rows.length + " rows, language " + PREFS.language);
    };
    var failed = function (message) {
        toast((T.box_unreachable || "The DebridFlix server does not answer.") +
              "\n\n" + message, 30);
        log("start failed: " + message);
    };
    api("strings", {}, function (data) { T = data; ready(); }, failed);
    api("config", {}, function (data) { PREFS = data; ready(); }, failed);
    api("home", {}, function (data) { home = data; ready(); }, failed);
}

document.addEventListener("keydown", function (e) {
    var top = Screens.top();
    if (!top) {
        if (e.keyCode === KEY.RETURN || e.keyCode === KEY.EXIT) { exitApp(); }
        return;
    }
    top.onKey(e.keyCode);
    if (e.keyCode !== KEY.RETURN || !(top instanceof Home) || top.langMenu) { e.preventDefault(); }
});

/* Home button / other app: pause the player, continue when we come back */
document.addEventListener("visibilitychange", function () {
    var top = Screens.top();
    if (!(top instanceof Player)) { return; }
    try {
        if (document.hidden) { webapis.avplay.suspend(); } else { webapis.avplay.restore(); }
    } catch (e) { log("suspend/restore " + e); }
});

window.onload = start;
