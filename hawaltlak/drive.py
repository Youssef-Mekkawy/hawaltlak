"""The hidden app folder of the person's own Google Drive.

Only this app can see that folder, and this app can see nothing else in the Drive
(scope drive.appdata). Everything that goes in is already encrypted by sync.py.

`send(method, url, headers, body) -> (status, bytes)` does the network part: Python on the PC, Android on the phone.
`token(fresh)` gives the permission of the person; `fresh` asks for a new one after the old one ran out."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .store import Problem

SCOPE = "https://www.googleapis.com/auth/drive.appdata"
API, UPLOAD = "https://www.googleapis.com/drive/v3/files", "https://www.googleapis.com/upload/drive/v3/files"
NAME = re.compile(r"(list|pic|link|closed)-[0-9a-f]{16,40}\.bin|key\.json")
MAX_FILE = 80 * 1024 ** 2


class Drive:
    def __init__(self, send, token, sleep=time.sleep):
        self.send, self.token, self.sleep = send, token, sleep
        self.ids: dict[str, str] = {}

    def _call(self, method: str, url: str, body: bytes = b"", kind: str = "") -> bytes:
        fresh = False
        for attempt in range(5):
            headers = {"Authorization": "Bearer " + self.token(fresh), **({"Content-Type": kind} if kind else {})}
            try:
                status, data = self.send(method, url, headers, body)
            except OSError:
                status, data = 0, b""
            if 200 <= status < 300:
                return data
            if status == 404:
                raise KeyError("not there")
            if status == 401 and not fresh:
                fresh = True
                continue
            if status == 401:
                raise Problem("sign_in_again")
            if status == 403 and b"storageQuotaExceeded" in data:
                raise Problem("drive_full")
            if status in (400, 403) and b"ateLimitExceeded" not in data:
                raise Problem("drive_refused")
            if attempt < 4:
                self.sleep(2 ** attempt + secrets.randbelow(1000) / 1000)
        raise Problem("offline" if status == 0 else "drive_busy")

    def list(self) -> dict[str, str]:
        out, page, dates = {}, "", {}
        self.ids = {}
        while True:
            ask = {"spaces": "appDataFolder", "pageSize": 1000, "fields": "nextPageToken,files(id,name,md5Checksum,modifiedTime)", **({"pageToken": page} if page else {})}
            d = json.loads(self._call("GET", f"{API}?{urlencode(ask)}"))
            for f in d.get("files", []):
                name = f.get("name", "")
                # Drive allows two files with one name, for example after a lost answer. The newest counts.
                if NAME.fullmatch(name) and f.get("modifiedTime", "") >= dates.get(name, ""):
                    out[name], self.ids[name], dates[name] = f.get("md5Checksum", ""), f["id"], f.get("modifiedTime", "")
            page = d.get("nextPageToken", "")
            if not page:
                return out

    def _id(self, name: str) -> str:
        if name not in self.ids:
            self.list()
        return self.ids[name]

    def get(self, name: str) -> bytes:
        data = self._call("GET", f"{API}/{quote(self._id(name), safe='')}?alt=media")
        if len(data) > MAX_FILE:
            raise ValueError("too big")
        return data

    def put(self, name: str, data: bytes):
        assert NAME.fullmatch(name)
        if name in self.ids:
            try:
                self._call("PATCH", f"{UPLOAD}/{quote(self.ids[name], safe='')}?uploadType=media", data, "application/octet-stream")
                return
            except KeyError:
                del self.ids[name]  # removed meanwhile
        mark = "hawaltlak" + secrets.token_hex(16)
        about = json.dumps({"name": name, "parents": ["appDataFolder"]})
        body = (f"--{mark}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{about}\r\n--{mark}\r\nContent-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{mark}--".encode()
        self.ids[name] = json.loads(self._call("POST", f"{UPLOAD}?uploadType=multipart&fields=id", body, f"multipart/related; boundary={mark}"))["id"]

    def delete(self, name: str):
        try:
            self._call("DELETE", f"{API}/{quote(self._id(name), safe='')}")
        except KeyError:
            pass
        self.ids.pop(name, None)
