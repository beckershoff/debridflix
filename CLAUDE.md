# DebridFlix - handoff notes

Enigma2 plugin for a satellite box running **OpenATV 7.6 (Python 3.13), FHD skin (1920x1080)**.
Netflix-style poster browser that finds torrents via Orion, shows which are cached on the user's
debrid services, plays them with the box's MoviePlayer, and can start a cloud download when a
stream is not cached. Version 0.3.0. Standard library only - no pip packages on the box.

## Status

- Installed and running on a real box (sf8008, MyMetrixLite skin). Home, setup and
  pairing screens verified by screenshot (2026-11-16); browsing/playback not yet tested (no keys entered).
- **Every `<screen>` needs `resolution="1920,1080"`**, otherwise OpenATV scales the skin 1.5x as if it were 720p
  (`common.screen()` and the player overlay set it).
- First start with setup missing opens the pairing (QR) screen automatically.
- 30 tests pass: `python3 -m unittest tests.test_core tests.test_ui_smoke`
  - `test_core`: service logic against a fake `http.request`.
  - `test_ui_smoke`: screens against stand-in Enigma2 classes (checks our logic, not Enigma2).
    The pairing test needs `opencv-python` + `numpy` to decode the QR code.
- Build: `python3 build.py` -> `dist/enigma2-plugin-extensions-debridflix_<ver>_all.ipk`
  (version comes from `DebridFlix/core/__init__.py`).

## Deploy / debug loop

OpenWebif drives the box remotely: `curl http://BOX/api/remotecontrol?command=N`
(OK 352, EXIT 174, up 103, down 108, left 105, right 106, RED 398, GREEN 399, YELLOW 400, BLUE 401)
and `curl -o shot.jpg 'http://BOX/grab?format=jpg&mode=osd'` for a screenshot. From live TV: BLUE -> 7x down -> OK -> OK
opens the plugin browser; DebridFlix is the first entry.

    scp dist/*.ipk root@BOX:/tmp/ && ssh root@BOX 'opkg install --force-reinstall /tmp/enigma2-plugin-extensions-debridflix_*.ipk && init 4 && init 3'
    # faster while iterating:
    rsync -a --delete --exclude __pycache__ DebridFlix/ root@BOX:/usr/lib/enigma2/python/Plugins/Extensions/DebridFlix/ && ssh root@BOX 'init 4 && init 3'

- Enigma2 crash logs: `/home/root/logs/` (or `/media/hdd/logs/`), live: `journalctl -f` / `/tmp/enigma2.log` depending on image settings.
- Plugin debug log (enable "Debug log" in setup, or `"debug": true` in the JSON): `/tmp/debridflix.log` - every API request/reply.
- Settings: `/etc/enigma2/debridflix.json` (chmod 600). Cache: `/tmp/debridflix/`.

## Layout

    DebridFlix/
      plugin.py            PluginDescriptor (plugin menu + extensions menu), icon plugin.png
      plugin.png logo.png  100x40 menu icon, 200x200 logo (home screen + pairing page)
      core/                NO Enigma2 imports - testable anywhere
        http.py            urllib wrapper; everything calls http.request (tests patch it)
        settings.py        JSON settings, DEFAULTS, SETUP_FIELDS (drives TV setup + phone page)
        models.py          Stream, parse_orion_stream, StreamFilter, pick_file (SxxEyy matching)
        orion.py           Orion search (mode=stream action=retrieve) + debrid lookup
        debrid.py          Premiumize, RealDebrid, TorBox, AllDebrid, DebridLink
                           interface: configured / check_cached / add / resolve / account
                           resolve() raises NotReady if not downloaded (torrent stays queued)
        tmdb.py trakt.py subtitles.py   catalogue, watchlist+history, OpenSubtitles + SRT parser
        usenet.py          Newznab indexer search (German dubs live on Usenet, not public torrents)
        torznab.py         Prowlarr / Jackett (Torznab) torrent search, built on usenet.Newznab
        service.py         App facade used by the UI (rows, find_streams, play, send, posters)
        qr.py              pure-Python QR encoder (byte mode, level L, v1-5) + PNG writer
        pairing.py         PairingServer: http.server page on port 8765 behind a random token
      ui/                  Enigma2 screens; skins are generated strings in each file
        common.py          Async mixin (deferToThread, callbacks only while screen is open)
        home.py            hero + 2 poster rows x 9, selection frame, search, watchlist toggle
        detail.py          poster, seasons -> episodes, watchlist
        streams.py         MultiContent list; RED cached / GREEN resolution / YELLOW audio / BLUE language; MENU send
        player.py          MoviePlayer subclass, SRT overlay (BLUE), Trakt watched at >=80%
        setup.py           ConfigListScreen + DeviceAuthScreen (RD / AllDebrid / Trakt codes)
        pair.py            QR screen for phone pairing
    tv-app/              Samsung Tizen web app (ES5) + build.py (sign + install via sdb)
    router/              OpenWrt service for core/tvserver.py: deploy.sh, procd init script, README
    tests/  build.py  CLAUDE.md

## Decisions already made (with the user)

- Watchlist sync: Trakt. Services: Orion + Premiumize, Real-Debrid, TorBox, AllDebrid, Debrid-Link.
  Offcloud / EasyDebrid not included.
- Subtitles: OpenSubtitles.com REST API, rendered by our own overlay (no SubsSupport dependency).
- Orion app key is built in (`DebridFlix/core/appkeys.py`, **git-ignored** because the repo is public; build.py packs it,
  warns when missing; a fresh clone needs it recreated: `ORION_APP_KEY = "..."`; app "DebridFlix", registered 2026-11-17, private); users enter
  only their Orion user key (the quota counts against it).
- User supplies own keys: TMDB v3, Orion user key, Trakt client id/secret, OpenSubtitles key.
- Real-Debrid device flow uses RD's public open-source client id `X245A4XAIBGVM`.
- Phone pairing: plain HTTP on LAN, only while the pairing screen is open, random token per open.
  Secret fields are never echoed back; empty field = keep value. The page is step cards (`pairing.GROUPS`; fields not
  in a group land in "Advanced"), each with Get-key link (`HELP`), AJAX save + live check (`PairingServer.check`,
  `X-Requested-With: fetch`; plain form POST still works), remove-key, inline device links. The TV pair screen shows a
  checklist (`summary()`), one label per state shown/hidden (skin font has no check mark glyph). Verified layout with
  headless Firefox at 412 px width (`firefox --headless --screenshot`).
- Cached status: Premiumize + TorBox asked directly. RD / AllDebrid / Debrid-Link removed their
  cache-check endpoints (late 2024), so their flags come from Orion (`stream.access.<service>`),
  optionally refreshed with Orion `mode=debrid action=lookup` ("Orion fresh cache lookup").
- Without Orion keys (Setup "Stream search" = auto) streams come from the keyless Torrentio API
  (`core/torrentio.py`). Cache state unknown for RD/AD/DL there -> `None` = "Maybe", Play tries them.
- Device limits (`core/device.py`): max resolution from the TV EDID (`/proc/stb/video/videomode_preferred`), no AV1 /
  DV-only on HiSilicon, max est. bitrate (default 15 Mbit/s: user box is on Wi-Fi, ~17 measured). Applied in
  `find_streams` before Torrentio balancing. User box: Hi3798MV200 + Full HD TV.
- i18n: `core/i18n.py` + `i18n_de.py` + `i18n_nl.py` (EN/DE/NL). `ui_language` auto = Enigma2 `config.osd.language` (user's box: German).
  Every user string in `_()`; `test_german_translation_complete` enforces DE + NL coverage + matching %-specs.
  TV app: own language (GREEN on home, localStorage, default Dutch - the user's kids use it), sent as `lang=` with every
  request; the server applies it per request (`i18n.use_language`, contextvar; thread pools via `run_in_context`).
  `audio_languages@nl` / `subtitle_languages@nl` (default nl,en) override the plain keys while the language is Dutch.
  Translate module-level tables at render time, never at import. Rows use flags (`watchlist`, `search`), not titles.
- Audio pref `de,en` while the interface is German (`audio_languages@de`; end users are German and want the dub),
  else `en,de` (sort + player picks track via `pick_track`), subtitles `de,en` (skipped when the audio is German). "DL" tag = German+English,
  but not "WEB-DL". Verified on box: 6-track file (RU/UK/EN) switched to EN.
- Subtitles: `core/subtitles.Subtitles` = OpenSubtitles.com (key) + keyless backup `StremioSubtitles`
  (opensubtitles-v3.strem.io, used when no key / error / nothing in wanted langs; fewer DE subs). Player also lists
  embedded tracks via MoviePlayer `enableSubtitle()` (InfoBarSubtitleSupport). Podnapisi offline since 2026,
  SubDL/SubSource need keys. Embedded tracks not yet verified on the box (needs playback).
- Settings file stores only non-default values; `LEGACY_DEFAULTS` drops old written-out defaults on load.
- Pairing test needs opencv: `python3 -m venv /tmp/v && /tmp/v/bin/pip install opencv-python-headless numpy`.
- Playback is HTTPS-only from the debrid service (`App.play` refuses anything else): the box never does P2P.
- GUI may run at 1280x720: skins scale (resolution=), but runtime `move()`, MultiContent, setFont, setItemHeight
  do not -> use `ui.common.point()` / `scale()`.
- Enigma2 exec()s non-bound-method entries in `onLayoutFinish`: never append a lambda there.
- Trakt apps made since Oct 2026 have no client secret; the device flow sends it only if set.
- Home "cached only" (YELLOW; German box has a 3rd step "cached with German audio") = one search per title, first 18 per
  row, 12 h result in the data cache, shared by both steps. Uses the normal source: Orion when the user key is set
  (the search is the same one the title opens with, so opening it afterwards is free), Torrentio only without it.
- Caches: `cache_dir` (/tmp = RAM on the box, no HDD): TMDB JSON capped 10 MB, posters 25 MB; `store_dir` (auto =
  /home/root/.cache/debridflix on flash, else cache_dir) holds Orion findings, compact (~200 B/stream), capped 5 MB.
  Oldest files go first (`cache.prune_dir`, at start + every 50 writes). Orion lifetimes: 7 days for titles older than
  last year, 1 day for newer, 6 h for "nothing found" (`orion.TTL_*`).
- Device limits are always computed (`DeviceLimits.from_settings(always=True)`): streams beyond them get
  `Stream.warning` (orange "Too much for this box: bitrate" in the list, sorted after smooth ones in the same language)
  and are only dropped while `hide_unplayable` is on. Default off, also on the user's sf8008 (user's wish 2026-11-29);
  stream list MENU > Options switches it.
- Torznab (`core/torznab.py`, `torznab_url` + `torznab_key`): the user's own Prowlarr / Jackett, results are torrents
  (hash from infohash / magneturl attrs; .torrent-only items skipped), deduped against Orion/Torrentio by hash. All 28
  German-language indexers in Prowlarr's list are private (checked 2026-11-29), public ones duplicate Orion/Torrentio,
  so nothing is enabled by default; it needs Prowlarr/Jackett running on a PC/NAS.
- Trakt rows only while `Trakt.usable()`: linked and not refused (401/403 sets `broken`). A failing watchlist row is
  removed on the box and in the TV app (`row` route answers `hide: true`), never shown as an error.
- Orion phone login (`Orion.auth_start/auth_poll`, phone page "Link Orion", Setup > YELLOW): `mode=user action=authenticate`
  -> data.code "HAN-8BH", data.direct https://auth.orionoid.com/HAN8BH (QR), interval 5, expiration; polling with `code=`
  answers userauthpending / userauthinvalid / userauthapprove (all seen live 2026-11-29). Approve gives data.token
  (128 chars, sent as `token`, NOT as keyuser); `mode=user action=retrieve token=...` returns data.key = the 32-char
  user key, which is stored. That reply also has requests.streams.daily {limit, used, remaining}: the user's plan is
  "Beginner", 5000 streams/day; one search used ~60-120 of it. Orion torrent results had NO German releases for
  Interstellar / Avatar 2: German dubs come from Usenet only. Camera copies (Orion quality "cam*", names CAM/TS/HDTC/R5)
  sort last in any language (`Stream.screener`).
- Usenet (2026-11-29, user wants German dubs): `nzb_url` + `nzb_key` = any Newznab indexer (e.g. SceneNZBs). Searched in
  `find_streams` only when a provider has `usenet = True` (Premiumize). Play: box downloads the NZB, uploads it to
  Premiumize `/transfer/create` (multipart field `src`, `http.multipart`), `App.play_usenet` raises `Pending(progress)`
  until `/transfer/list` says finished, then `file_id` -> `/item/details` link or `folder_id` -> `/folder/list` (recursive)
  + `pick_file`. Transfer id kept 30 days in the store, so a replay is instant. UI polls every 4 s (box timer, TV app
  `play` route answers `pending`). Usenet counts as playable: "cached only" keeps it, sorted with cached torrents, German
  first, instant before Usenet on equal language. Home pre-check searches the indexer only in the German step.
  Verified 2026-11-29 with the user's DrunkenSlug account: search works (newest first, so up to 4 pages of 100;
  part posts / wrong-year mis-tags dropped), NZB upload accepted, but Premiumize's Usenet downloader was SLOW:
  2.8 GB at 0% after 13 min, "ETA 3:10:06". So Usenet = "download first, play later": the badge says so, the
  Pending text shows Premiumize's own ETA line, and finished transfers count as cached (`mark_usenet_downloaded`).
  Direct NNTP (2026-11-29): usenet.premiumize.me:563 SSL, login = Premiumize customer_id + API key (accepted). But
  BODY/STAT for DrunkenSlug releases (Spider-Man 2026, Interstellar German) answered "430 no such article" after ~70 s
  or timed out after 100 s: Premiumize's Usenet backend lacks / cannot fetch them (also why its transfer sat at 0%).
  So streaming DrunkenSlug NZBs needs another Usenet provider (or Easynews / TorBox); German scene posts are RAR
  volumes with obfuscated names (+ par2), e.g. "WHRMMTQza....part1.rar".
  Usenet ids must survive the store (`COMPACT_FIELDS` has "id"): without it every cached result had id "" and
  shared one remembered transfer.
- Torrentio flags: TorrentGalaxy/EXT entries list 20+ flags = subtitle languages, so >4 flags are ignored
  (`MAX_AUDIO_FLAGS`); release-name tags still count. Torrentio has no German trackers: Interstellar = 5 German of 500,
  all too big for the box limits. German dubs really need Orion (user key).
- Teen rows (10-16, `Tmdb.teens`): TMDB discover, rated <= 12 in NL *and* DE (one country's TMDB rating alone let
  Westworld through), teen genres, no horror/thriller/crime/romance/drama(TV), no "adult animation" keyword.
  First rows in the TV app (`rows(teens_first=True)`), last of the general rows on the box. ~12 requests, cached 24 h.
- Samsung TV app (`tv-app/`, 2015 Tizen: no ECDSA TLS) talks to `core/tvserver.py` (port 8766, `/t/<tv_token>/`).
  The server runs on the box (Setup) or standalone on an OpenWrt router (`router/`, `python3 -m DebridFlix.core.tvserver`),
  which the user prefers: the router is wired, the box is on Wi-Fi. Off the box the TV limits come from the JSON
  (`max_resolution`, `allow_av1`/`allow_dv` = no). The internet line is ~25 Mbit/s.

## Known risks - check these first on the box

1. **Orion field names are from memory** (docs are behind login at panel.orionoid.com > Developers > API Docs):
   request params `idimdb`, `numberseason`, `numberepisode`, `limitcount`, `streamtype`; reply
   `data.streams[].{links, file.hash/name/size, video.quality, audio.channels/languages, stream.seeds, access.*}`;
   "no results" detected via `result.type` containing "missing". `Orion.lookup()` reply shape is a guess,
   parsed defensively. Verify with the debug log.
2. **Enigma2 API assumptions** (untested): `ConfigListScreen.__init__(list, session=)`, MoviePlayer overrides
   (`leavePlayer`, `leavePlayerOnExit`, `doEofInternal`, `showMovies`), `LoadPixmap` on JPEG posters +
   `ePixmap.setScale(1)`, `font`/`itemHeight` skin attributes on MenuList, transparent overlay screen
   (`backgroundColor="#ff000000"`), `alphatest="blend"` for the logo.
3. Debrid reply shapes written from API knowledge, not live calls: AllDebrid `/v4/magnet/files`,
   TorBox `mylist` / `requestdl`, Debrid-Link `/seedbox/add`, RD `selectFiles` flow.
4. Playback uses service type 4097 (gstreamer); 5002 (exteplayer3) selectable in setup if HTTPS streams stall.
5. QR uses fixed mask 0 (decodes fine with OpenCV); menu icon is only 40 px high.
6. Each "play" on RD adds a torrent to the cloud list; nothing cleans those up.

## Ideas not done

Continue-watching / resume points, Trakt scrobble progress, backdrop art in the hero, HTTPS or PIN on the pairing page, OpenATV feed packaging, localisation (NL/DE).
