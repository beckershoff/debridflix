# DebridFlix TV server on an OpenWrt router

The Samsung TV app (`tv-app/`) needs a helper on the home network. 2015 Tizen TVs cannot open
TLS connections to ECDSA-only servers (Torrentio, Premiumize), so the server makes the HTTPS calls
and relays the video. The sat box can do that (Setup > "Samsung TV app server"), but a box on Wi-Fi
caps the stream. A wired OpenWrt router does the same job without that limit.

`core/` uses only the Python standard library, so the same code runs on the router:
`python3 -m DebridFlix.core.tvserver --config /etc/debridflix.json`.

Tested on a Netgear R7800 (ipq806x, 2 × 1.7 GHz, OpenWrt 23.05, Python 3.11). Relaying HTTPS at
26 Mbit/s (the internet line's limit) uses about 20% of one core.

## Install

    ssh root@ROUTER 'opkg update && opkg install python3-light python3-openssl python3-urllib python3-email python3-codecs python3-logging'

This needs about 20 MB of flash.

Settings: copy the box's `/etc/enigma2/debridflix.json` to `/etc/debridflix.json` (chmod 600) and
keep `tv_token`, so the TV app keeps working. Off the box, nothing tells the server what the TV can
play, so set it in that JSON:

    "ui_language": "de",          // "auto" has no box language to follow here
    "max_resolution": "hd1080",   // "auto" = no limit off the box
    "max_bitrate": "15",          // TV on Wi-Fi
    "allow_av1": "no",
    "allow_dv": "no"

Then run `router/deploy.sh ROUTER`. It copies `DebridFlix/core` to `/opt/debridflix`, installs
`/etc/init.d/debridflix` (procd, starts at boot, restarts on crash) and restarts the service. Run the
same command again after code changes. Output: `logread -e python3`.

Point the TV app at the router:

    python3 tv-app/build.py --box ROUTER --tv TV --token=TV_TOKEN

Switch off "Samsung TV app server" on the box after that.

Note: both copies hold the same Trakt tokens. Trakt rotates the refresh token, so whichever side
refreshes first logs the other one out of Trakt. Log in again in that side's setup when the watchlist
rows disappear.
