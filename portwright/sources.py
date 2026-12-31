"""Read-only access to a local folder or a public GitHub repository, plus its latest release."""

import base64
import concurrent.futures
import http.client
import io
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__"}
ARM64 = re.compile(r"(?<![a-z0-9])(?:win(?:dows)?)?(arm[-_]?64|aarch64)(?![0-9])", re.I)
# In the name of a download, "win64-arm" and "windows-arm" mean the same. In a build file, win-arm is the 32-bit one.
ARM64_ASSET = re.compile(ARM64.pattern + r"|(?<![a-z0-9])win(64|dows)[-_]arm(?![a-z0-9]|[-_.]?(v?[5-7]|32)(?![.\d]*\d))", re.I)
WINDOWS_ASSET = re.compile(r"\.(exe|msi|msix|msixbundle|appx|appxbundle)$", re.I)
ARCHIVE_ASSET = re.compile(r"\.(zip|7z|tar\.gz|tgz|nupkg)$", re.I)
WINDOWS_WORD = re.compile(r"(?<![a-z])(windows|win32|win64|win|winsdl|msvc)(?![a-z])", re.I)
NOT_DOWNLOADS = re.compile(r"blockmap|symbols|debug|(?<![a-z])pdb(?![a-z])|sbom|(?<![a-z])(src|source)(?![a-z])", re.I)
OTHER_SYSTEM = re.compile(r"(?<![a-z])(macos|mac|osx|darwin|linux|ubuntu|debian|android|ios|freebsd|musl|gnu)(?![a-z])|\.(dmg|pkg|deb|rpm|appimage|apk|snap|flatpak)$", re.I)
STORE_LINK = re.compile(r"(?:(?:www|apps|get)\.microsoft\.com/|ms-windows-store://)[^\s\"'<>)]*?(?<![0-9a-z])(9[0-9a-z]{11})(?![0-9a-z])", re.I)
SHARED_SETTINGS = ("Directory.Build.props", "Directory.Build.targets", "Directory.Build.rsp")
MAX_FILE = 30_000_000
MAX_REPOSITORY = 150_000_000
MAX_SECONDS = 120
MAX_SUBMODULES = 6


def decode(data: bytes) -> str:
    # Visual Studio still writes some project files as UTF-16.
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


class _SameHost(urllib.request.HTTPRedirectHandler):
    """Never send the GitHub token to another host."""

    def redirect_request(self, request, response, code, message, headers, url):
        following = super().redirect_request(request, response, code, message, headers, url)
        if following and urllib.parse.urlsplit(url)[:2] != urllib.parse.urlsplit(request.full_url)[:2]:
            following.remove_header("Authorization")
        return following


OPENER = urllib.request.build_opener(_SameHost)


def receive(response, size) -> bytes:
    """Up to this many bytes. The timeout of a connection starts again with every piece, so a slow server needs a limit for the whole."""
    pieces, end = [], time.monotonic() + MAX_SECONDS
    while size > 0 and (piece := response.read1(size)):
        pieces.append(piece)
        size -= len(piece)
        if time.monotonic() > end:
            raise ValueError("The download took too long.")
    return b"".join(pieces)


class LocalSource:
    remote = False
    truncated = False
    revision = None
    submodules = ()

    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("The target must be a directory.")
        self.label = str(self.root)
        self.release = None
        self.files, self.sizes, self.skipped, self.cache = [], {}, 0, {}
        # MSBuild also uses these when they are in a parent folder.
        self.outside = {path.name.lower() for parent in self.root.parents for path in (parent / name for name in SHARED_SETTINGS) if path.is_file()}
        for directory, dirs, files in os.walk(self.root, followlinks=False):
            if "CMakeCache.txt" in files and "CMakeLists.txt" not in files and Path(directory) != self.root:
                # A build folder. CMake writes Visual Studio projects there that are not part of the source.
                dirs[:] = []
                continue
            dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS
                             and not (Path(directory) / name).is_symlink())
            for name in sorted(files):
                path = Path(directory) / name
                try:
                    if path.is_symlink():
                        continue
                    size = path.stat().st_size
                except OSError:
                    # Some names, such as "readme.", cannot be opened on Windows.
                    self.skipped += 1
                    continue
                relative = path.relative_to(self.root).as_posix()
                self.files.append(relative)
                self.sizes[relative] = size

    def prefetch(self, names):
        """Read many files at once. Windows scans each one when it is opened, which is slow one at a time."""
        missing = [name for name in names if name not in self.cache and self.sizes.get(name, MAX_FILE) < MAX_FILE]
        if len(missing) < 50 or sum(self.sizes[name] for name in (*self.cache, *missing)) > MAX_REPOSITORY:
            return
        with concurrent.futures.ThreadPoolExecutor(16) as pool:
            for name, data in zip(missing, pool.map(self._try, missing)):
                if data is not None:
                    self.cache[name] = data

    def _try(self, name):
        try:
            return (self.root / name).read_bytes()
        except OSError:
            return None

    def load_all(self) -> bool:
        return True

    def linked_libraries(self) -> list[str]:
        """Nothing: a local copy already holds the files of its submodules."""
        return []

    def look_up(self, urls, raw=False) -> dict:
        """Nothing: the names of a local project's packages stay on this PC."""
        return {}

    def read_bytes(self, name: str) -> bytes:
        if name in self.cache:
            return self.cache[name]
        if self.sizes.get(name, 0) > MAX_FILE:
            raise ValueError(f"File is too large to inspect: {name}")
        return (self.root / name).read_bytes()

    def read(self, name: str) -> str:
        return decode(self.read_bytes(name))


class RateLimited(ValueError):
    pass


def _busy(error) -> bool:
    return isinstance(error.__cause__, urllib.error.HTTPError) and error.__cause__.code >= 500


class GitHubSource:
    remote = True
    outside = ()
    # A web page cannot download these.
    archives = True
    # Files of submodules, as {path: address}.
    elsewhere = {}

    def __init__(self, repository: str):
        self.label = f"https://github.com/{repository}"
        self.repository = repository
        self.cache, self.release, self.notes, self.commits, self.elsewhere = {}, None, [], {}, {}
        try:
            self._list()
        except RateLimited as error:
            if not self.archives:
                raise
            try:
                self._list_archive()
            except (ValueError, zipfile.BadZipFile):
                raise error from None
        self.files = list(self.blobs)
        try:
            self._find_release()
        except RateLimited as error:
            if not self.archives:
                raise
            self.notes.append(f"The latest release was not checked. {error}")

    def _list_archive(self):
        """The same list from GitHub's ZIP download, which has no hourly limit."""
        data = self._open(f"https://codeload.github.com/{self.repository}/zip/HEAD", {}, MAX_REPOSITORY)
        self.truncated, self.submodules, self.sizes, unpacked = False, [], {}, 0
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.revision = archive.comment.decode("ascii", "replace") or "HEAD"
            for item in archive.infolist():
                name = item.filename.partition("/")[2]
                if name and not item.is_dir() and not SKIP_DIRS.intersection(name.split("/")[:-1]):
                    self.sizes[name] = item.file_size
                    if item.file_size <= MAX_FILE and unpacked + item.file_size <= 4 * MAX_REPOSITORY:
                        self.cache[name] = archive.read(item)
                        unpacked += item.file_size
        self.blobs = dict.fromkeys(self.sizes)

    def _list(self):
        repository = self.repository
        self.revision = self._api(f"repos/{repository}/commits/HEAD")["sha"]
        tree = self._api(f"repos/{repository}/git/trees/{self.revision}?recursive=1")
        self.truncated = bool(tree.get("truncated"))
        self.blobs = {
            item["path"]: item['sha'] for item in tree["tree"]
            if item["type"] == "blob" and not SKIP_DIRS.intersection(item["path"].split("/")[:-1])
        }
        self.commits = {item["path"]: item["sha"] for item in tree["tree"] if item["type"] == "commit"}
        self.submodules = list(self.commits)
        self.sizes = {item["path"]: item.get("size", 0) for item in tree["tree"] if item["path"] in self.blobs}

    def linked_libraries(self) -> list[str]:
        """Libraries in the submodules, at the commits that this repository uses."""
        if "libraries" not in self.__dict__:
            libraries = []
            text = self.read(".gitmodules") if self.submodules and ".gitmodules" in self.blobs else ""
            places = {}
            for section in re.split(r"^\s*\[", text, flags=re.M):
                path, url = (re.search(rf"^\s*{key}\s*=\s*(\S+)", section, re.M) for key in ("path", "url"))
                match = url and re.search(r"(?:github\.com[/:]|^(?:\.\./)+)([\w-][\w.-]*?(?:/[\w.-]+?)?)(?:\.git)?/?$", url[1])
                if path and match and path[1] in self.commits:
                    name = match[1] if "/" in match[1] else f"{self.repository.split('/')[0]}/{match[1]}"
                    places[f"https://api.github.com/repos/{name}/git/trees/{self.commits[path[1]]}?recursive=1"] = name, path[1]
            # Each one is a request, and there are few of those without a token.
            likely = sorted(places, key=lambda url: not re.search(r"(?<![a-z])(bin|libs?|binaries|prebuil[td]s?|deps|dependencies|redist)(?![a-z])", " ".join(places[url]), re.I))
            for url, tree in self.look_up(likely[:MAX_SUBMODULES if os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") else 2]).items():
                name, folder = places[url]
                for item in tree.get("tree", []):
                    if item["type"] == "blob" and item["path"].lower().endswith(".lib"):
                        path = f"{folder}/{item['path']}"
                        self.elsewhere[path] = f"https://raw.githubusercontent.com/{name}/{self.commits[folder]}/{urllib.parse.quote(item['path'])}"
                        self.sizes[path] = item.get("size", 0)
                        libraries.append(path)
            self.libraries = libraries
        return self.libraries

    def _find_release(self):
        repository = self.repository
        try:
            self.release = self._api(f"repos/{repository}/releases/latest")
        except LookupError:
            self.release = {}
        if not self.release or release_state(self.release)["state"] == "no-windows-download":
            # Some projects only publish previews, or release other parts on their own.
            try:
                every = self._api(f"repos/{repository}/releases?per_page=15")
            except LookupError:
                every = []
            recent = [item for item in every if release_state(item)["windows"]]
            self.release = next((item for item in recent if not item.get("prerelease")), recent[0] if recent else self.release or (every[0] if every else {}))
        elif release_state(self.release)["state"] == "not-labelled":
            # A newer preview can have the Arm64 download that the latest release lacks. The check can do without this answer.
            every = next(iter(self.look_up([f"https://api.github.com/repos/{repository}/releases?per_page=15"]).values()), [])
            newer = (item for item in every if isinstance(item, dict) and item.get("prerelease") and (item.get("published_at") or "") > (self.release.get("published_at") or ""))
            self.preview = next((state for state in map(release_state, newer) if state["arm64"]), None)

    @staticmethod
    def _open(url: str, headers: dict, limit: int = MAX_FILE) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": "portwright", **headers})
        try:
            with OPENER.open(request, timeout=30) as response:
                data = receive(response, limit + 1)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise LookupError(f"Not found: {url}") from error
            if error.code in {403, 429}:
                reset = (error.headers or {}).get("X-RateLimit-Reset", "")
                minutes = max(1, math.ceil((int(reset) - time.time()) / 60)) if reset.isdigit() else 0
                wait = f"Try again in {minutes} minute{'s' if minutes > 1 else ''}" if minutes else "Try again later"
                more = "" if "Authorization" in headers else ", or set GITHUB_TOKEN for a higher limit"
                raise RateLimited(f"GitHub's rate limit was reached. {wait}{more}.") from error
            raise ValueError(f"GitHub request failed with HTTP {error.code}: {url}") from error
        except (OSError, http.client.HTTPException) as error:
            raise ValueError(f"GitHub could not be reached: {getattr(error, 'reason', error)}") from error
        if len(data) > limit:
            raise ValueError(f"Response is too large to inspect: {url}")
        return data

    def _api(self, path: str) -> dict:
        headers = {"Accept": "application/vnd.github+json"}
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return json.loads(self._open(f"https://api.github.com/{path}", headers))

    def _raw(self, name: str) -> str:
        return self.elsewhere.get(name) or f"https://raw.githubusercontent.com/{self.repository}/{self.revision}/{urllib.parse.quote(name)}"

    def prefetch(self, names):
        """Fetch several files at once. Reads still work one at a time where threads are unavailable."""
        missing = [name for name in names if name not in self.cache]
        try:
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                list(pool.map(self.read_bytes, missing))
        except RuntimeError:
            pass

    def look_up(self, urls, raw=False) -> dict:
        """Public package information as {url: data}, or whole files when `raw` is set. An address that does not answer is left out."""
        def fetch(url):
            try:
                if raw:
                    return url, self._open(url, {})
                api = "https://api.github.com/"
                return url, self._api(url[len(api):]) if url.startswith(api) else json.loads(self._open(url, {}))
            except (ValueError, LookupError, OSError):
                return url, None

        try:
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                found = list(pool.map(fetch, urls))
        except RuntimeError:
            found = [fetch(url) for url in urls]
        return {url: data for url, data in found if data is not None}

    def load_all(self) -> bool:
        """Download the whole repository in one request when it is small enough. False means only named files can be read."""
        if all(name in self.cache for name in self.blobs):
            return True
        if "downloaded" in self.__dict__:
            # The ZIP file can lack a few files that the list names. It is not a reason to skip the others.
            return self.downloaded
        self.downloaded = False
        if self.truncated or sum(self.sizes.values()) > MAX_REPOSITORY:
            return False
        try:
            data = self._open(f"https://codeload.github.com/{self.repository}/zip/{self.revision}", {}, MAX_REPOSITORY)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for item in archive.infolist():
                    name = item.filename.partition("/")[2]
                    if name in self.blobs and item.file_size <= MAX_FILE:
                        self.cache[name] = archive.read(item)
        except (ValueError, LookupError, zipfile.BadZipFile):
            return False
        self.downloaded = True
        return True

    def _open_again(self, url: str) -> bytes:
        """GitHub's file server sometimes fails for a moment."""
        for wait in (0.5, 1, 2):
            try:
                return self._open(url, {})
            except ValueError as error:
                if not _busy(error):
                    raise
            time.sleep(wait)
        return self._open(url, {})

    def read_bytes(self, name: str) -> bytes:
        if name in self.cache:
            return self.cache[name]
        url = self._raw(name)
        try:
            data = self._open_again(url)
        except ValueError as error:
            if not _busy(error) or name in self.elsewhere:
                raise
            # One download for everything uses less of the hourly limit than one request for each file.
            with self.__dict__.setdefault("lock", threading.Lock()):
                if name not in self.cache:
                    self.load_all()
            if name in self.cache:
                return self.cache[name]
            if not self.blobs[name]:
                raise
            blob = self._api(f'repos/{self.repository}/git/blobs/{self.blobs[name]}')
            data = base64.b64decode(blob['content'])
        self.cache[name] = data
        return data

    def read(self, name: str) -> str:
        return decode(self.read_bytes(name))


def open_source(target: str):
    path = Path(target)
    if path.exists():
        return LocalSource(path)
    match = re.fullmatch(r"(?:https://github\.com/)?([\w.-]+/[\w.-]+?)(?:\.git)?/?", target)
    if not match:
        raise ValueError("Pass an existing directory, owner/repository, or a GitHub repository URL.")
    try:
        return GitHubSource(match.group(1))
    except LookupError as error:
        raise ValueError(f"GitHub repository not found: {match.group(1)}") from error


def store_listing(source) -> dict | None:
    """The Microsoft Store page that the README links to, and whether it has an Arm64 package."""
    readme = next((name for name in source.files if name.lower() in ("readme.md", ".github/readme.md", "docs/readme.md")), None)
    if not readme:
        return None
    name = re.sub(r"[^a-z0-9]", "", source.repository.split("/")[1].lower())
    products = dict.fromkeys(match.upper() for match in STORE_LINK.findall(source.read(readme)))
    urls = {f"https://displaycatalog.mp.microsoft.com/v7.0/products/{product}?market=US&languages=en-us": product for product in list(products)[:3]}
    for url, data in source.look_up(list(urls)).items():
        product = data.get("Product") or {}
        title = ((product.get("LocalizedProperties") or [{}])[0].get("ProductTitle")) or ""
        packages = [package for item in product.get("DisplaySkuAvailabilities") or [] for package in ((item.get("Sku") or {}).get("Properties") or {}).get("Packages") or []]
        # The README can link to other apps too.
        known = re.sub(r"[^a-z0-9]", "", title.lower() + " ".join(str(package.get("PackageFullName")) for package in packages).lower())
        if packages and name in known:
            return {"id": urls[url], "title": title, "arm64": any("arm64" in (package.get("Architectures") or []) for package in packages)}
    return None


def release_state(release: dict | None) -> dict:
    """What the latest release offers. None means that nobody looked, and an empty one that there are no releases."""
    if not release:
        return {"state": "unknown" if release is None else "no-release", "tag": None, "arm64": [], "windows": []}
    names = [asset["name"] for asset in release.get("assets", [])]
    # A plain app-arm64.zip is a Windows download only when the release has nothing for other systems.
    only_windows = not any(OTHER_SYSTEM.search(name) for name in names)
    # Squirrel, an installer for Windows, names its packages App-1.0.0-full.nupkg.
    windows = [name for name in names if name.lower().endswith("-full.nupkg") and not OTHER_SYSTEM.search(name) or not NOT_DOWNLOADS.search(name) and (
        WINDOWS_ASSET.search(name) or ARCHIVE_ASSET.search(name) and (WINDOWS_WORD.search(name) or only_windows and name.lower().endswith((".zip", ".7z"))))]
    arm = [name for name in windows if ARM64_ASSET.search(name)]
    state = "labelled" if arm else "not-labelled" if windows else "no-windows-download"
    return {"state": state, "tag": release.get("tag_name"), "arm64": arm, "windows": windows}
