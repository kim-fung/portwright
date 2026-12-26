"""Run `check` and `inspect` where Python has no network access, such as a browser tab.

The page fetches whatever files each step asks for, then runs the step again. The rules are the same as on the command line.
"""

import json
import re

from .check import check_source, choice
from .frameworks.common import CPP, source_files
from .inspection import describe, inspect_package, label
from .sources import MAX_FILE, GitHubSource

# Files that most checks read. Asking for them together keeps the number of steps low.
LIKELY = re.compile(r"(^|/)(pubspec\.(yaml|lock)|generated_plugins\.cmake|package\.json|package-lock\.json|yarn\.lock|pnpm-lock\.yaml|Cargo\.(toml|lock)|go\.mod|\.?goreleaser[^/]*|meson\.build|CMakeLists\.txt|CMakePresets\.json|"
                    r"packages\.config|Directory\.(Build|Packages)\.(props|targets)|pyproject\.toml|requirements[^/]*\.txt|setup\.py|"
                    r"electron-builder[^/]*|forge\.config\.\w+|\.github/workflows/[^/]+|[^/]+\.(vcxproj|csproj|vbproj|fsproj|sln|slnx|iss|cmd|bat|ps1|pubxml|spec))$", re.I)
MAX_LIKELY, MAX_CODE = 300, 400


class Needed(Exception):
    """These addresses have to be fetched before the check can go on. The check can do without optional ones."""

    def __init__(self, urls, optional=False):
        super().__init__(urls)
        self.urls, self.optional = urls, optional


class WebSource(GitHubSource):
    archives = False

    def __init__(self, repository, responses):
        self.responses = responses
        super().__init__(repository)
        self.prefetch([path for path in source_files(self) if LIKELY.search(path) and self.sizes[path] < 2_000_000][:MAX_LIKELY])

    def _open(self, url, headers, limit=MAX_FILE):
        if url not in self.responses:
            raise Needed([url])
        status, data = self.responses[url]
        if status == 404:
            raise LookupError(f"Not found: {url}")
        if status in (403, 429):
            raise ValueError("GitHub's hourly limit for anonymous visitors was reached. Try again in an hour, or use the command line.")
        if status != 200:
            raise ValueError(f"GitHub did not return {url} (status {status}).")
        return data

    def prefetch(self, names):
        missing = [url for url in map(self._raw, names) if url not in self.responses]
        if missing:
            raise Needed(missing)

    def look_up(self, urls, raw=False):
        missing = [url for url in urls if url not in self.responses]
        if missing:
            raise Needed(missing, optional=True)
        return super().look_up(urls, raw)

    def load_all(self):
        code = [path for path in source_files(self) if CPP.search(path)]
        if len(code) > MAX_CODE:
            return False
        self.prefetch(code)
        return True


class Check:
    def __init__(self, repository, app=None):
        match = re.fullmatch(r"\s*(?:https?://)?(?:www\.)?(?:github\.com/)?([\w.-]+/[\w.-]+?)(?:\.git)?(?:/.*)?\s*", repository)
        self.repository = match[1] if match else None
        self.app = app
        self.responses = {}

    def add(self, url, status, data):
        self.responses[url] = (status, bytes(data))

    def step(self):
        """JSON with the finished report, an error, or the addresses to fetch next."""
        if not self.repository:
            return json.dumps({"error": "Enter a public GitHub repository, such as owner/name."})
        try:
            try:
                source = WebSource(self.repository, self.responses)
            except LookupError:
                return json.dumps({"error": f"{self.repository} was not found. Private repositories need the command line."})
            source.chosen = choice(source, self.app)
            return json.dumps({"report": check_source(source)})
        except Needed as needed:
            return json.dumps({"need": needed.urls, "optional": needed.optional})
        except (ValueError, LookupError, RecursionError) as error:
            return json.dumps({"error": f"The check stopped: {error}" if isinstance(error, LookupError) else str(error)})


def inspect(path):
    try:
        report = inspect_package(path)
        report["rows"] = [[item["path"], label(item["arch"]), describe(report, item)] for item in report["files"][:20]]
        return json.dumps({"report": report})
    except (ValueError, OSError) as error:
        return json.dumps({"error": str(error)})
