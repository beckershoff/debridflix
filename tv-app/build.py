#!/usr/bin/env python3
"""Build, sign and install the DebridFlix TV app on a Samsung Tizen TV (tested: 2015 UE40J6250, Tizen 2.3).

    python3 tv-app/build.py --box BOX_IP --tv TV_IP [--log http://PC:8099/log] [--no-install]

Needs (in tv-app/tools/, git-ignored):
  a2s/apps2samsung-cli   Apps2Samsung CLI (github.com/Apps2Samsung/Apps2Samsung) - signs with a keyless
                         "Tizen certificate" (public, legacy chain), no Samsung account
  sdb                    Samsung's sdb (download.tizen.org/sdk/tizenstudio/official/binary/sdb_*_ubuntu-64.zip)
The TV needs Developer Mode on with this PC's IP as Host PC IP. DebridFlix on the box needs
"Samsung TV app server" switched on; the box's tv_token is read over SSH and built into the app,
so the built .wgt is personal - never publish it.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(HERE, "app")
DIST = os.path.join(HERE, "dist")
TOOLS = os.path.join(HERE, "tools")
PACKAGE, APP_ID = "DebridFlx1", "DebridFlx1.DebridFlix"
ES6 = re.compile(r"=>|`|\b(let|const|class)\s|\bfetch\(|\bPromise\b|\.\.\.[a-zA-Z_]")


def version():
    text = open(os.path.join(ROOT, "DebridFlix", "core", "__init__.py")).read()
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def box_token(box):
    out = subprocess.check_output(["ssh", "-o", "BatchMode=yes", "root@%s" % box,
                                   "python3 -c \"import json;print(json.load(open('/etc/enigma2/debridflix.json')).get('tv_token',''))\""])
    token = out.decode().strip()
    if not token:
        sys.exit("No tv_token on the box: switch on 'Samsung TV app server' in DebridFlix Setup first.")
    return token


def check_es5():
    """The 2015 engine (WebKit 538) has no ES6: fail early instead of a blank screen on the TV."""
    problems = []
    for name in sorted(os.listdir(os.path.join(APP, "js"))):
        for number, line in enumerate(open(os.path.join(APP, "js", name), encoding="utf-8"), 1):
            code = line.split("//")[0]
            if ES6.search(code):
                problems.append("%s:%d: %s" % (name, number, line.strip()))
    if problems:
        sys.exit("ES6 syntax found (not supported on Tizen 2.3):\n" + "\n".join(problems))


def build(box, port, token, log_url, lang="nl"):
    stage = os.path.join(DIST, "build")
    shutil.rmtree(stage, ignore_errors=True)
    shutil.copytree(APP, stage)
    shutil.copy(os.path.join(ROOT, "DebridFlix", "logo.png"), os.path.join(stage, "icon.png"))
    config = os.path.join(stage, "config.xml")
    with open(config) as fh:
        text = fh.read().replace("@VERSION@", version())
    with open(config, "w") as fh:
        fh.write(text)
    with open(os.path.join(stage, "js", "config.js"), "w") as fh:
        fh.write("window.DF_CONFIG = %s;\n" % json.dumps({"box": box, "port": port, "token": token, "log": log_url or "", "lang": lang}))
    unsigned = os.path.join(DIST, "DebridFlix-unsigned.wgt")
    with zipfile.ZipFile(unsigned, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _dirs, files in os.walk(stage):
            for name in sorted(files):
                path = os.path.join(folder, name)
                z.write(path, os.path.relpath(path, stage))
    signed = os.path.join(DIST, "DebridFlix.wgt")
    cli = os.path.join(TOOLS, "a2s", "apps2samsung-cli")
    subprocess.check_call([cli, "sign", unsigned, "-o", signed, "--tizen-cert", "public", "--tizen-chain", "legacy"],
                          stdin=subprocess.DEVNULL, cwd=DIST)
    os.remove(unsigned)
    return signed


def sdb(*args, **kw):
    cmd = [os.path.join(TOOLS, "sdb")] + list(args)
    out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=kw.get("timeout", 120)).stdout.decode()
    return out


def install(tv, wgt):
    target = "%s:26101" % tv
    print(sdb("connect", target).strip().splitlines()[-1])
    remote = "/opt/usr/apps/tmp/%s.wgt" % PACKAGE
    out = sdb("-s", target, "push", wgt, remote)
    if "1 file(s) pushed" not in out:
        sys.exit("push failed:\n" + out)
    out = sdb("-s", target, "shell", "0", "vd_appinstall", PACKAGE, remote, timeout=300)
    if "install completed" not in out:
        sys.exit("install failed:\n" + out)
    print("installed on the TV")
    out = sdb("-s", target, "shell", "0", "was_execute", APP_ID)
    print("started" if "launch completed" in out else "start failed:\n" + out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--box", required=True, help="IP of the box or router running the DebridFlix TV server")
    parser.add_argument("--tv", help="IP of the Samsung TV (Developer Mode on)")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--token", help="tv_token (default: read from the box over SSH)")
    parser.add_argument("--log", help="debug: URL that receives the app's log lines")
    parser.add_argument("--lang", default="nl", choices=["nl", "en", "de"],
                        help="first-start language (default nl); GREEN on the home screen changes it on the TV")
    parser.add_argument("--no-install", action="store_true")
    args = parser.parse_args()
    check_es5()
    os.makedirs(DIST, exist_ok=True)
    wgt = build(args.box, args.port, args.token or box_token(args.box), args.log, args.lang)
    print("built", wgt)
    if not args.no_install:
        if not args.tv:
            sys.exit("--tv is needed to install (or use --no-install)")
        install(args.tv, wgt)


if __name__ == "__main__":
    main()
