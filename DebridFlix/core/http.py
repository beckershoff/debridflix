"""Tiny stdlib HTTP helper (no third-party modules needed on the box)."""
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "DebridFlix/0.1 (Enigma2)"


class ApiError(Exception):
    def __init__(self, message, status=None, payload=None):
        Exception.__init__(self, message)
        self.status = status
        self.payload = payload


def multipart(fields, files):
    """(body, content type) for a multipart/form-data upload. files: {name: (filename, bytes, mime type)}."""
    boundary = "----debridflix" + secrets.token_hex(12)
    out = []
    for name, value in (fields or {}).items():
        if value is None:
            continue
        out.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, name, value)).encode("utf-8"))
    for name, (filename, content, ctype) in files.items():
        out.append(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n' % (
            boundary, name, filename.replace('"', "'"), ctype)).encode("utf-8") + content + b"\r\n")
    out.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(out), "multipart/form-data; boundary=" + boundary


def request(method, url, params=None, data=None, json_body=None, headers=None, timeout=25, raw=False, files=None):
    """Perform a request. Returns parsed JSON (or bytes when raw=True, None on empty body).
    files: {field: (filename, bytes, mime type)} sends data + files as multipart/form-data."""
    if params:
        clean = dict((k, v) for k, v in params.items() if v is not None)
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean, doseq=True)
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    hdrs.update(headers or {})
    body = None
    if files:
        body, hdrs["Content-Type"] = multipart(data, files)
    elif json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    elif data is not None:
        clean = dict((k, v) for k, v in data.items() if v is not None)
        body = urllib.parse.urlencode(clean, doseq=True).encode("utf-8")
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content = resp.read()
    except urllib.error.HTTPError as err:
        content = err.read()
        payload = None
        try:
            payload = json.loads(content.decode("utf-8", "replace"))
        except ValueError:
            pass
        raise ApiError("HTTP %s from %s" % (err.code, urllib.parse.urlsplit(url).netloc), err.code, payload)
    except (urllib.error.URLError, OSError) as err:
        raise ApiError("Network error: %s" % getattr(err, "reason", err))
    if raw:
        return content
    if not content.strip():
        return None
    try:
        return json.loads(content.decode("utf-8", "replace"))
    except ValueError:
        raise ApiError("Invalid JSON from %s" % urllib.parse.urlsplit(url).netloc)
