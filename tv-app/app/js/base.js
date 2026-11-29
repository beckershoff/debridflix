/* Shared helpers for the DebridFlix TV app. ES5 only (Tizen 2.3 / 2015 WebKit).
   The app talks only to the DebridFlix TV server (sat box or router) (see DebridFlix/core/tvserver.py), except for
   TMDB poster images, which the TV loads directly. DF_CONFIG comes from js/config.js (build.py). */
var DF = window.DF_CONFIG || {};
var BASE = "http://" + DF.box + ":" + (DF.port || 8766) + "/t/" + DF.token + "/";
var T = {};          // UI texts from the box (api/strings), already in the box language
var PREFS = {};      // api/config: audio / subtitle languages, subtitle_auto

/* Interface language of the app, chosen with GREEN on the home screen and kept on the TV (localStorage).
   Sent with every request: the box answers (texts, TMDB titles, audio/subtitle order) in that language. */
var LANGUAGES = [{ code: "nl", label: "Nederlands" }, { code: "en", label: "English" }, { code: "de", label: "Deutsch" }];
function knownLanguage(code) {
    for (var i = 0; i < LANGUAGES.length; i++) { if (LANGUAGES[i].code === code) { return true; } }
    return false;
}
var UI_LANG = (function () {
    var saved = null;
    try { saved = window.localStorage.getItem("df_lang"); } catch (ignore) {}
    return knownLanguage(saved) ? saved : knownLanguage(DF.lang) ? DF.lang : "nl";
}());
function setLanguage(code) {
    try { window.localStorage.setItem("df_lang", code); } catch (e) { log("localStorage " + e); }
    window.location.reload();   // simplest way to get every text, row and title again in the new language
}

var KEY = { LEFT: 37, UP: 38, RIGHT: 39, DOWN: 40, ENTER: 13, RETURN: 10009, EXIT: 10182,
            RED: 403, GREEN: 404, YELLOW: 405, BLUE: 406,
            PLAYPAUSE: 10252, PLAY: 415, PAUSE: 19, STOP: 413, REW: 412, FF: 417 };

function log(text) {
    if (!DF.log) { return; }
    try {
        var x = new XMLHttpRequest();
        x.open("POST", DF.log, true);
        x.send(String(text));
    } catch (ignore) {}
}

window.onerror = function (message, source, line) {
    log("JS error: " + message + " @" + source + ":" + line);
};

/* "%s: %d of %d" with %s, %d and %.1f, like Python's % operator */
function fmt(text) {
    var args = Array.prototype.slice.call(arguments, 1), i = 0;
    return String(text || "").replace(/%(\.1f|s|d|%)/g, function (all, kind) {
        if (kind === "%") { return "%"; }
        var value = args[i++];
        if (kind === "d") { return String(Math.round(Number(value) || 0)); }
        if (kind === ".1f") { return (Number(value) || 0).toFixed(1); }
        return value === undefined || value === null ? "" : String(value);
    });
}

function el(tag, cls, text, parent) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.appendChild(document.createTextNode(String(text))); }
    if (parent) { parent.appendChild(node); }
    return node;
}

function setText(node, text) {
    node.textContent = text === undefined || text === null ? "" : String(text);
}

/* GET <box>/api/<path>; ok(json) / fail(message, kind). Long timeout: stream searches take a while. */
function api(path, params, ok, fail) {
    var query = ["lang=" + UI_LANG], key, xhr = new XMLHttpRequest(), done = false;
    for (key in params) {
        if (params.hasOwnProperty(key) && params[key] !== undefined && params[key] !== null && params[key] !== "") {
            query.push(encodeURIComponent(key) + "=" + encodeURIComponent(params[key]));
        }
    }
    var timer = setTimeout(function () {
        if (!done) { done = true; xhr.abort(); (fail || toast)(T.box_unreachable || "The DebridFlix server does not answer."); }
    }, 90000);
    xhr.onreadystatechange = function () {
        if (xhr.readyState !== 4 || done) { return; }
        done = true;
        clearTimeout(timer);
        var data = null;
        try { data = JSON.parse(xhr.responseText); } catch (ignore) {}
        if (xhr.status === 200 && data) {
            ok(data);
        } else if (!xhr.status) {
            (fail || toast)(T.box_unreachable || "The DebridFlix server does not answer.", "network");
        } else {
            (fail || toast)((data && data.error) || ("HTTP " + xhr.status), data && data.kind);
        }
    };
    xhr.open("GET", BASE + "api/" + path + "?" + query.join("&"), true);
    xhr.send();
}

var toastTimer = null;
function toast(text, seconds) {
    var node = document.getElementById("toast");
    setText(node, text);
    node.style.display = "block";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { node.style.display = "none"; }, (seconds || 5) * 1000);
}

/* --- screen stack: each screen has .node, .onKey(code), optional .shown() / .closed() --- */
var Screens = {
    stack: [],
    push: function (screen) {
        var top = this.top();
        if (top) { top.node.style.display = "none"; }
        this.stack.push(screen);
        document.getElementById("ui").appendChild(screen.node);
        if (screen.shown) { screen.shown(); }
    },
    back: function () {
        var screen = this.stack.pop();
        if (screen) {
            if (screen.closed) { screen.closed(); }
            screen.node.parentNode.removeChild(screen.node);
        }
        var top = this.top();
        if (top) {
            top.node.style.display = "block";
            if (top.shown) { top.shown(); }
        } else {
            exitApp();
        }
    },
    top: function () { return this.stack[this.stack.length - 1]; }
};

function exitApp() {
    try { tizen.application.getCurrentApplication().exit(); } catch (ignore) {}
}

/* --- a vertical list with focus and scrolling (menus, seasons, episodes, subtitle choices) --- */
function List(container, rowHeight, visible) {
    this.node = container;
    this.rowHeight = rowHeight;
    this.visible = visible;
    this.items = [];
    this.index = 0;
    this.offset = 0;
}
List.prototype.set = function (items, render) {
    this.items = items || [];
    this.render = render || function (item, node) { setText(node, item.label); };
    this.index = 0;
    this.offset = 0;
    this.draw();
};
List.prototype.draw = function () {
    var i, node;
    this.node.innerHTML = "";
    for (i = this.offset; i < Math.min(this.items.length, this.offset + this.visible); i++) {
        node = el("div", "item" + (i === this.index ? " focus" : ""), null, this.node);
        this.render(this.items[i], node, i === this.index);
    }
};
List.prototype.move = function (delta) {
    if (!this.items.length) { return; }
    this.index = Math.max(0, Math.min(this.items.length - 1, this.index + delta));
    if (this.index < this.offset) { this.offset = this.index; }
    if (this.index >= this.offset + this.visible) { this.offset = this.index - this.visible + 1; }
    this.draw();
};
List.prototype.current = function () { return this.items[this.index]; };
List.prototype.key = function (code) {
    if (code === KEY.UP) { this.move(-1); return true; }
    if (code === KEY.DOWN) { this.move(1); return true; }
    if (code === KEY.LEFT) { this.move(-this.visible); return true; }   // page up
    if (code === KEY.RIGHT) { this.move(this.visible); return true; }   // page down
    return false;
};

function registerKeys() {
    var names = ["ColorF0Red", "ColorF1Green", "ColorF2Yellow", "ColorF3Blue", "MediaPlayPause", "MediaPlay",
                 "MediaPause", "MediaStop", "MediaRewind", "MediaFastForward"], i;
    for (i = 0; i < names.length; i++) {
        try { tizen.tvinputdevice.registerKey(names[i]); } catch (e) { log("registerKey " + names[i] + ": " + e); }
    }
}
