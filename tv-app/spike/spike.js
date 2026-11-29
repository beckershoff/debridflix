/* Feasibility test for the 2015 Samsung TV (Tizen 2.3): HTTPS reachability + AVPlay playback.
   ES5 only. TEST_URL comes from test_url.js, written by the build step (a fresh Premiumize link). */
var log = document.getElementById("log");

var LOG_URL = "http://PC_IP:8099/log";  // set to your dev PC: receiver (tvlog.py), so results need no photo

function line(text, cls) {
    var div = document.createElement("div");
    div.className = cls || "";
    div.appendChild(document.createTextNode(text));
    log.appendChild(div);
    try {
        var x = new XMLHttpRequest();
        x.open("POST", LOG_URL, true);
        x.setRequestHeader("Content-Type", "text/plain");
        x.send((cls ? "[" + cls + "] " : "") + text);
    } catch (ignore) {}
}

var HOSTS = [
    ["TMDB", "https://api.themoviedb.org/3/configuration"],          // 401 without key = reachable
    ["TMDB images", "https://image.tmdb.org/t/p/w154/q6y0Go1tsGEsmtFryDOJo3dEmqu.jpg"],
    ["Torrentio", "https://torrentio.strem.fun/manifest.json"],
    ["Premiumize API", "https://www.premiumize.me/api/services/list"],
    ["Subtitles (Stremio)", "https://opensubtitles-v3.strem.io/manifest.json"],
    ["Subtitle files", "https://subs5.strem.io/"]
];

if (window.RELAY_CHECKS) { HOSTS = HOSTS.concat(window.RELAY_CHECKS); }

function check(index, done) {
    if (index >= HOSTS.length) { done(); return; }
    var name = HOSTS[index][0], url = HOSTS[index][1], xhr = new XMLHttpRequest(), finished = false;
    var timer = setTimeout(function () {
        if (!finished) { finished = true; xhr.abort(); line(name + ": TIMEOUT", "fail"); check(index + 1, done); }
    }, 15000);
    xhr.onreadystatechange = function () {
        if (xhr.readyState !== 4 || finished) { return; }
        finished = true;
        clearTimeout(timer);
        // status 0 = TLS/CORS/network failure; any HTTP status means the HTTPS connection worked
        line(name + ": " + (xhr.status ? "OK (HTTP " + xhr.status + ")" : "FAILED (no connection / certificate)"),
             xhr.status ? "ok" : "fail");
        check(index + 1, done);
    };
    try {
        xhr.open("GET", url, true);
        xhr.send();
    } catch (e) {
        finished = true; clearTimeout(timer);
        line(name + ": ERROR " + e, "fail");
        check(index + 1, done);
    }
}

function play() {
    if (typeof webapis === "undefined" || !webapis.avplay) { line("AVPlay: not available", "fail"); return; }
    if (!window.TEST_URL) { line("AVPlay: no test link in this build", "info"); return; }
    line("AVPlay: opening " + (window.TEST_NAME || "test file") + " ...", "info");
    try {
        var avplay = webapis.avplay;
        avplay.open(window.TEST_URL);
        avplay.setDisplayRect(0, 0, 1920, 1080);
        avplay.setListener({
            onerror: function (e) { line("AVPlay error: " + e, "fail"); },
            onstreamcompleted: function () { line("AVPlay: finished", "info"); }
        });
        avplay.prepareAsync(function () {
            line("AVPlay: prepared, duration " + Math.round(avplay.getDuration() / 1000) + " s", "ok");
            try {
                var tracks = avplay.getTotalTrackInfo(), i, extra;
                for (i = 0; i < tracks.length; i++) {
                    extra = tracks[i].extra_info;
                    line("  track " + tracks[i].index + " " + tracks[i].type + " " + extra, "info");
                }
            } catch (e) { line("track info failed: " + e, "fail"); }
            avplay.play();
            setTimeout(function () { line("AVPlay: position " + Math.round(avplay.getCurrentTime() / 1000) + " s after 10 s", "ok"); }, 10000);
        }, function (e) { line("AVPlay prepare failed: " + e, "fail"); });
    } catch (e) {
        line("AVPlay exception: " + e, "fail");
    }
}

document.addEventListener("keydown", function (e) {
    if (e.keyCode === 10009) {  // Return: stop and leave
        try { webapis.avplay.stop(); webapis.avplay.close(); } catch (ignore) {}
        tizen.application.getCurrentApplication().exit();
    }
});

line("Engine: " + navigator.userAgent, "info");
check(0, play);
