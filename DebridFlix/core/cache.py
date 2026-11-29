"""Small JSON disk caches with a size limit (the box keeps /tmp in RAM and has no hard disk)."""
import hashlib
import json
import os
import threading
import time

MB = 1024 * 1024


def prune_dir(directory, max_bytes):
    """Delete the oldest files under directory until it holds at most max_bytes. Returns bytes freed."""
    files = []
    for base, _dirs, names in os.walk(directory):
        for name in names:
            path = os.path.join(base, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            files.append((st.st_mtime, st.st_size, path))
    total = sum(size for _t, size, _p in files)
    freed = 0
    for _mtime, size, path in sorted(files):
        if total - freed <= max_bytes:
            break
        try:
            os.remove(path)
            freed += size
        except OSError:
            pass
    return freed


class DiskCache(object):
    """One JSON file per key. max_bytes: the oldest entries are dropped once the folder grows past it
    (checked at start and every PRUNE_EVERY writes)."""
    PRUNE_EVERY = 50

    def __init__(self, directory, max_bytes=None):
        self.directory = directory
        self.max_bytes = max_bytes
        self._writes = 0
        self._lock = threading.Lock()
        if max_bytes:
            prune_dir(directory, max_bytes)

    def _path(self, key):
        return os.path.join(self.directory, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")

    def entry(self, key):
        """(age in seconds, value) or (None, None) when missing."""
        try:
            with open(self._path(key), "r") as fh:
                entry = json.load(fh)
            return time.time() - entry["t"], entry["v"]
        except (IOError, OSError, ValueError, KeyError, TypeError):
            return None, None

    def get(self, key, ttl):
        age, value = self.entry(key)
        return value if age is not None and age <= ttl else None

    def set(self, key, value):
        try:
            os.makedirs(self.directory, exist_ok=True)
            path = self._path(key)
            tmp = "%s.%d.tmp" % (path, threading.get_ident())
            with open(tmp, "w") as fh:
                json.dump({"t": time.time(), "v": value}, fh, separators=(",", ":"))
            os.replace(tmp, path)
        except (IOError, OSError, TypeError):
            return
        if self.max_bytes:
            with self._lock:
                self._writes += 1
                due = self._writes % self.PRUNE_EVERY == 0
            if due:
                prune_dir(self.directory, self.max_bytes)
