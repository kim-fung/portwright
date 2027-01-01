"""Keep a new Arm64 build from holding back, replacing or spoiling the x64 release.

`continue-on-error` covers a build that fails, and a step that reaches its own time limit. A job that reaches its limit counts as cancelled,
and GitHub then skips every later job without a condition of its own.
"""

import fnmatch
import posixpath
import re

from .common import ARM64, THIRD_PARTY
from .workflow_suggest import (ARM_RUNNER, PACKAGE, PUBLISHES, RELEASES, SIGNS, WORD, _apart, _artifact, _blocks, _code, _comment, _convert, _depends, _entries, _for_windows, _held_up, _indent, _only_tells, _own, _plain,
                               _region, _same_files, _steps, _title, _uploaded, _value, _waits)

LIMIT = 60
LONGEST = 360  # GitHub stops every job on its own machines after this time
NAMES = re.compile(r"(?<![\w-])[A-Za-z_][\w-]*")
# Commands that compile the app or run its tests. Anything else is over quickly.
COMPILES = re.compile(r"\b(cargo (?!install|fetch|metadata|set-version)\S|cmake\b.*--build|msbuild|devenv|ninja|nmake|(?<!cmake )make\b|dotnet (build|publish|test)|tauri build|pyinstaller|nuitka|briefcase|cx_freeze|go (build|test)|wails build|flutter build"
                      r"|fastforge|electron-(forge|builder)|gvsbuild|meson compile|scons|xmake|vcpkg install|conan install|build[\w-]*\.(ps1|bat|cmd|py|sh)|(npm|yarn|pnpm|bun|npx)\b[^|;&]*\b(build|dist|make|package|tauri)\b)", re.I)
STATUS = re.compile(r"\b(always|success|failure|cancelled)\(\)")
# A later job that looks through the files by itself can take the Arm64 one for the x64 one, because `arm64` comes before `x64`.
SEARCHES = re.compile(r"(\bfind\b|\*|glob|Get-ChildItem|\bls\b|\bdir\b|endswith|readdir)[^\n]*(\.exe|\.msi\b|setup)|(\.exe|\.msi\b|setup)[^\n]*(head -n? ?1\b|-First 1\b|\[0\])|\blatest[\w-]*\.(json|ya?ml)|appcast", re.I)
PACKAGE_MANAGER = re.compile(r"\bwinget|\bscoop\b|\bchoco", re.I)
# A later job that makes the release public, after each build put its own files there.
OPENS = re.compile(r"gh release edit|\bdraft\b|updateRelease|publish[-_]?release", re.I)
# Commands that only work with one file, that count the files, or that are in a script which can do either.
ONE_FILE = re.compile(r"\b(cp|mv|copy|move|ren|Copy-Item|Move-Item|Rename-Item|unzip|tar -?x|7z x)\b[^\n]*\*[^\n]*[\w}]\.(zip|7z|exe|msi|tar\.\w+)[\"']?\s*(;|&&|$)|\bunzip\b[^\n]*\*|[*\w]\.(zip|7z|msix)[^\n]*(\bhead\b|\btail\b|-First\b|\[0\])|\bwc -l|\.Count\b"
                      r"|(?<![\w./-])(python3?|node|bash|sh|pwsh|bun|deno)\s[^\n|;]*\.(py|[cm]?js|ts|sh|ps1)\b|(?<![\w*])\.?[\w./-]*/[\w.-]+\.(sh|ps1|py)\b", re.I)
# Addresses, and scripts that only write the text of a release.
NO_FILES = re.compile(r"https?://[^\s\"'|]+|(?<!\S)(?:(?:python3?|node|bash|sh|pwsh)\s+)?(?![\w./-]*(?:upload|publish|pack))[\w./-]*(?:notes|changelog)[\w-]*\.\w+", re.I)
DOWNLOADS = re.compile(r"\buses:\s*[\"']?actions/download-artifact@")


def _place(block, key):
    """The lines of a setting of the job, without the comments and empty lines after it."""
    first, last = _region(block, key)
    while last > first + 1 and (not block[last - 1].strip() or _comment(block[last - 1])):
        last -= 1
    return first, last


def _lists(step, key):
    """The lines of a setting that holds one file name in each line, as numbers."""
    first = next((number for number, line in enumerate(step) if re.match(rf"\s*{key}:\s*[|>][+-]?\s*$", line)), None)
    if first is None:
        return []
    depth, found = _indent(step[first]), []
    for number in range(first + 1, len(step)):
        if step[number].strip() and _indent(step[number]) <= depth:
            break
        found += [number] if step[number].strip() and not _comment(step[number]) else []
    return found


def _renamed(old, new) -> tuple[dict, dict]:
    """Names of artifacts and files of the x64 job that are different in its copy."""
    before, after = "\n".join(_code(old)), "\n".join(_code(new))
    saved = _uploaded(new)
    artifacts = {item: other for item in _uploaded(old) for other in (_convert(f"name: {item}")[6:], _apart(item)) if other != item and other in saved}
    files = {item: other for item in PACKAGE.findall(before) if WORD.search(item) and "$" not in item and "*" not in item and (other := _convert(item)) != item and other in after}
    return artifacts, files


def _same_names(block, own) -> str | None:
    """A file that the copy saves under a name which may be the one of the x64 file too, or a folder or pattern that says nothing about the names in it."""
    for first, last in _steps(block):
        step = _code(block[first:last])
        if not any("actions/upload-artifact@" in line for line in step):
            continue
        place = next((number for number, line in enumerate(step) if re.match(r"\s*path:", line)), None)
        if place is None:
            return "its files"
        text = re.sub(r"\s#.*$", "", step[place]).split(":", 1)[1].strip()
        paths = [text] if not re.fullmatch(r"[|>][+-]?", text) else [line.strip() for line in step[place + 1:] if line.strip() and _indent(line) > _indent(step[place])]
        for path in paths:
            file = posixpath.basename(_plain(path).replace("\\", "/"))
            if not path.startswith("!") and not (PACKAGE.fullmatch(file) and _depends(file, own)):
                return f"`{_plain(path)[:80]}`"
    return None


def _limit(block):
    """The time limit of the job, and one for a step, which is below it."""
    given = _value(block[slice(*_place(block, "timeout-minutes"))], "timeout-minutes")
    return (int(given), min(LIMIT, max(1, int(given) * 3 // 4))) if given.isdigit() else (None, LIMIT)


def _runs(step):
    """The commands of a step."""
    first = next((number for number, line in enumerate(step) if re.match(r"\s*(-\s+)?run:", line)), None)
    if first is None:
        return []
    depth = len(re.match(r"\s*(-\s+)?", step[first])[0])
    last = next((number for number in range(first + 1, len(step)) if step[number].strip() and _indent(step[number]) <= depth), len(step))
    return [line for line in [step[first].split("run:", 1)[1], *step[first + 1:last]] if not re.match(r"\s*(#|echo\b|Write-(Host|Output)\b|::)", line, re.I)]


def _with_limits(block, condition):
    """A time limit on each step that builds, so that a build that hangs counts as failed and not as cancelled."""
    def builds(step):
        code = "\n".join(_code(step))
        return (any(COMPILES.search(line) for line in _runs(step)) or "tauri-action@" in code) and _for_windows(step) and not re.search(r"^\s*(-\s+)?timeout-minutes:", code, re.M)

    total, limit = _limit(block)
    found = [(first, last) for first, last in _steps(block) if builds(block[first:last])]
    added = len(found)
    if added:
        # All steps together have to fit in the longest job, with some time left for the rest.
        limit = min(limit, (LONGEST - LIMIT) // added)
    for first, last in reversed(found):
        step = block[first:last]
        depth = len(re.match(r"\s*-\s*", step[0])[0])
        place = next((number for number in range(1, len(step)) if step[number].strip() and not _comment(step[number]) and _indent(step[number]) == depth), len(step))
        # Without another setting after the first one, that one can still go on in the next lines.
        block[first + place:first + place] = [f"{' ' * depth}timeout-minutes: {f'${{{{ {condition} && {limit} || 360 }}}}' if condition else limit}"]
    if total and added > 1:
        # The job has to last longer than all of these steps together.
        place, more = _place(block, "timeout-minutes")[0], max(total, min(LONGEST, total + limit * (added - 1)))
        block[place] = f"{' ' * _indent(block[place])}timeout-minutes: {f'${{{{ {condition} && {more} || {total} }}}}' if condition else more}"
    return block, added and limit, added


def _condition(needs, text, new):
    """The `if` of a later job that also runs when only the Arm64 build didn't finish. None when the present one can't be extended safely."""
    checks = [f"needs.{job}.result == 'success'" for job in needs if job != new]
    if text:
        inside = re.fullmatch(r"\$\{\{((?:(?!\}\}).)*)\}\}", text)
        text = (inside[1] if inside else text).strip()
        if "${{" in text or text[0] in "\"'&*!|>" or " #" in text:
            return None
        checks.append(f"({text})" if "||" in text else text)
    return ["!cancelled()", *checks]


def _after_failure(text) -> bool:
    """Whether a condition can be true after a failure. `success() && (a || b)` can't, and `success() && a || b` can."""
    text, before = text.replace("success()", "SUCCESS"), None
    while text != before:
        before, text = text, re.sub(r"\((?:(?!SUCCESS)[^()])*\)", "", text)
    return bool(re.search(r"\b(always|failure|cancelled)\b(?!\()|!\s*\(*\s*SUCCESS", text) or "SUCCESS" in text and "||" in text)


def _runs_anyway(blocks, job) -> str | None:
    """A job before this one that also runs when something before it failed. The present condition of this job stops then, and one about its own `needs` doesn't."""
    pending, seen = [job], set()
    while pending:
        now = pending.pop()
        for other in blocks:
            if other not in seen and _waits(blocks[now], other):
                seen.add(other)
                pending.append(other)
                if _place(blocks[other], "needs")[1] and _after_failure("\n".join(_code(blocks[other][slice(*_place(blocks[other], "if"))]))):
                    return other
    return None


def _joined(block, name, new_name, artifacts, renamed, uploads, same):
    """A later job that waits for the Arm64 build too and takes its files, or the reason why it has to be changed by hand.

    `uploads` says that each build puts its files into the release by itself, and `same` names a file that can have the same name in both builds."""
    block, (first, last) = list(block), _place(block, "needs")
    text = re.sub(r"\s#.*", "", "\n".join(_code(block[first:last])))
    needs = NAMES.findall(text.partition(":")[2])
    steps = [block[a:b] for a, b in _steps(block)]
    found = next((line for step in steps for line in _code(step) if SEARCHES.search(line) and not re.match(r"\s*(-\s+)?name:", line)), None)
    if found:
        return None, f"It looks for files by itself, in `{found.strip()[:80]}`. Make sure that x64 and Arm64 can't be mixed up there, because `arm64` comes before `x64` in a list"
    found = next((line for step in steps for line in _runs(step) if ONE_FILE.search(NO_FILES.sub("", line))), None)
    if found:
        return None, f"Check that `{found.strip()[:80]}` still does the right thing with one more file"
    found = next((line for step in steps for line in _code(step) if PACKAGE_MANAGER.search(line)), None)
    if found:
        return None, f"It also has to do with a package manager, in `{found.strip()[:80]}`. Make sure that the Arm64 file can't end up in an x64 package there"
    if not any(DOWNLOADS.search(line) for step in steps for line in _code(step)) and not (steps and uploads):
        return None, "Portwright can't tell how it gets the files"
    if not RELEASES.search("\n".join(_code(block))) and not PUBLISHES.search("\n".join(_code(block))) and not uploads:
        return None, "Portwright can't tell what it does with them"
    if same and not uploads:
        return None, f"Both builds can save a file with the same name, in {same}"
    takes, edits = uploads, []
    for a, b in _steps(block):
        step = block[a:b]
        code = "\n".join(_code(step))
        if DOWNLOADS.search(code):
            wanted, pattern = _artifact(step), _value(step, "pattern")
            if re.search(r"^\s*(artifact-ids|repository|run-id):", code, re.M) or "with: {" in code or "$" in wanted + pattern:
                continue
            if wanted in artifacts:
                more = [re.sub(r"(-\s+name:\s*)(.+)$", r"\1\2 (Arm64)", line) if number == 0 else line for number, line in enumerate(step) if not _comment(line)]
                place = next(number for number, line in enumerate(more) if re.match(r"\s*with:", line))
                more = [line.replace(wanted, artifacts[wanted]) if re.match(r"\s*(-\s+)?name:", line) and number > place else line for number, line in enumerate(more)]
                folder = next((line for line in more if re.match(r"\s*path:", line)), "")
                if WORD.search(folder):
                    return None, f"It takes `{wanted}` by its name. Let it take `{artifacts[wanted]}` too, if that exists"
                more.insert(place, " " * _indent(more[place]) + "continue-on-error: true # A failed Arm64 build has no files")
                edits.append((b, more))
                takes = True
            elif not wanted:
                takes = takes or not pattern or any(fnmatch.fnmatch(item, _plain(pattern)) for item in artifacts.values())
        if RELEASES.search(code):
            places = [a + number for number in _lists(step, r"(?:files|artifacts)")]
            names = {number: re.fullmatch(r"\s*[\"']?([\w./@ -]+)[\"']?\s*", block[number]) for number in places}
            named = [(number, match[1].strip()) for number, match in names.items() if match and posixpath.basename(match[1].strip()) in renamed]
            if named and re.search(r"fail_on_unmatched_files:\s*[\"']?true", code):
                return None, f"Its list of files names `{named[0][1]}`, and it stops when a file is missing. Add the Arm64 file in a way that allows it to be missing"
            for number, path in named:
                folder, file = posixpath.split(path)
                # Without a `path`, each artifact gets a folder with its name.
                folder = "/".join(artifacts.get(part, part) for part in folder.split("/"))
                edits.append((number + 1, [" " * _indent(block[number]) + (f"{folder}/" if folder else "") + renamed[file]]))
            listed = [line for number in places for line in [block[number].strip()]]
            if listed and not named and not any("*" in line for line in listed):
                return None, f"Its list of files starts with `{listed[0][:60]}`. Add the Arm64 file there"
        elif re.search(r"gh release (create|upload)", code) and any(name in code for name in renamed):
            return None, f"It names the files for the release, in `{_title(step)}`. Add the Arm64 file there, in a way that allows it to be missing"
    if not takes:
        return None, "Portwright can't tell how it gets the files"
    for place, lines in sorted(edits, key=lambda item: item[0], reverse=True):
        block[place:place] = lines
    given = block[first:last]
    row = next((number for number, line in enumerate(given) if re.match(rf"\s*-\s*{re.escape(name)}\s*(#.*)?$", line)), None)
    if row is not None:
        given.insert(row + 1, f"{' ' * _indent(given[row])}- {new_name}")
    elif last == first + 1 and re.match(rf"\s*needs:\s*\[[\w\s,\"'-]+\]\s*(#.*)?$", given[0]):
        given[0] = re.sub(rf"([\"']?)(?<![\w-]){re.escape(name)}(?![\w-])\1", rf"\g<0>, \g<1>{new_name}\1", given[0], count=1)
    elif last == first + 1 and re.match(rf"\s*needs:\s*{re.escape(name)}\s*(#.*)?$", given[0]):
        given[0] = given[0].replace(name, f"[{name}, {new_name}]", 1)
    else:
        return None, "Its list of jobs is written in a form that Portwright can't extend safely"
    block[first:last] = given
    a, b = _place(block, "if")
    text = block[a].split(":", 1)[1].strip() if b == a + 1 else ""
    # With a status check of its own, the job already decides for itself. An Arm64 build that failed counts as a success there.
    if b and STATUS.search("\n".join(block[a:b])):
        return block, None
    checks = _condition(needs, text, new_name) if b <= a + 1 else None
    if checks is None:
        return None, "Its `if` is written in a form that Portwright can't extend safely"
    depth = " " * _indent(given[0])
    if len(" && ".join(checks)) < 110:
        lines = [f"{depth}if: ${{{{ {' && '.join(checks)} }}}}"]
    else:
        lines = [f"{depth}if: >-", f"{depth}  ${{{{ {checks[0]}", *(f"{depth}  && {check}" for check in checks[1:])]
        lines[-1] += " }}"
    if b:
        block[a:b] = lines
    else:
        place = _place(block, "needs")[1]
        block[place:place] = lines
    return block, None


def updates_with_tauri(source, files, block) -> bool:
    """True when tauri-action writes latest.json, the list of files from which an installed app takes its update."""
    steps = ["\n".join(_code(block[a:b])) for a, b in _steps(block)]
    # Without a release, the action only builds.
    if not any("tauri-apps/tauri-action@" in step and re.search(r"^\s*(tagName|releaseId):", step, re.M) and not re.search(r"(includeUpdaterJson|uploadUpdaterJson):\s*[\"']?false", step) for step in steps):
        return False
    given = re.compile(r"latest\.json|createUpdaterArtifacts[\"']?\s*[:=]\s*(true|[\"']v1)|[\"']endpoints[\"']\s*:\s*\[")
    return any("includeUpdaterJson: true" in step for step in steps) or any(given.search(source.read(path)) for path in files if re.search(r"(^|/)(tauri[\w.-]*\.conf\.json5?|Tauri[\w.-]*\.toml)$", path) and not THIRD_PARTY.search(path))


def _one_by_one(block):
    """The matrix with one build at a time, or nothing when it already has a limit of its own."""
    first = next((number for number, line in enumerate(block) if re.match(r"\s*matrix:\s*(#.*)?$", line)), None)
    if first is None or re.search(r"^\s*max-parallel:", "\n".join(block), re.M):
        return None
    depth = " " * _indent(block[first])
    return [*block[:first], f"{depth}# Builds that finish together can drop each other's entries in latest.json", f"{depth}max-parallel: 1", *block[first:]]


def _after_the_others(lines, block, new_name):
    """The copied job, waiting for every other job that writes latest.json. None when its `needs` can't be extended safely."""
    others = [name for name, a, b in _blocks(lines) if name != new_name and any("tauri-apps/tauri-action@" in line for line in _code(lines[a:b]))]
    first, last = _place(block, "needs")
    needs = NAMES.findall(re.sub(r"\s#.*", "", "\n".join(_code(block[first:last]))).partition(":")[2])
    if any(_waits(lines[a:b], new_name) for name, a, b in _blocks(lines) if name in others):
        return None, others
    place = (first, last) if last else (_place(block, "runs-on")[0],) * 2
    depth = " " * _indent(block[_place(block, "runs-on")[0]])
    block = list(block)
    block[slice(*place)] = [f"{depth}# Builds that finish together can drop each other's entries in latest.json", f"{depth}needs: [{', '.join(dict.fromkeys([*needs, *others]))}]"]
    return block, others


def protect(source, files, lines, old, name, how, condition) -> tuple[list, list, set, bool]:
    """The workflow with what keeps the new build from harming the release, what is left to do, the jobs that changed, and whether the workflow makes a release.

    `old` is the job that was copied or extended, `name` the one that now builds for Arm64, and `condition` is true for the Arm64 entry of a build matrix."""
    steps, blocks = [], {job: lines[first:last] for job, first, last in _blocks(lines)}
    block = blocks[name]
    # A later job that runs in any case still has to know the copy.
    later = [job for job, other in blocks.items() if job not in (old, name) and (_waits if how == "job" else _held_up)(other, old) and not _only_tells(lines, other, job)]
    text = "\n".join(_code(lines))
    releases = later or RELEASES.search(text) or PUBLISHES.search(text) or re.search(r"^\s+[\"']?workflow_call\b|^on:.*\bworkflow_call\b", text, re.M)
    copied, given = how == "job", _place(block, "continue-on-error")[1]
    changed = {}
    if not releases or not copied and not condition or given:
        if later and not given:
            steps.append(f"The {'job' if len(later) == 1 else 'jobs'} {', '.join(later[:4])} {'waits' if len(later) == 1 else 'wait'} for {old}. If the Arm64 build fails, the release for x64 can be held up too, so try it on a branch first.")
        if not copied and not given and not re.search(r"fail-fast:\s*[\"']?false", "\n".join(_code(block))):
            steps.append("If the Arm64 build fails, GitHub also stops the other builds in the list. Set `fail-fast: false` while you try it.")
    else:
        place = _place(block, "runs-on")[1]
        depth = " " * _indent(block[_place(block, "runs-on")[0]])
        block = [*block[:place], f"{depth}# A failed Arm64 build doesn't hold back the release", f"{depth}continue-on-error: {'true' if copied else f'${{{{ {condition} }}}}'}", *block[place:]]
        limit = 0
        if later or not copied and updates_with_tauri(source, files, block):
            block, limit, number = _with_limits(block, condition)
            signs = any(SIGNS.search(line) for line in _code(block))
            if copied and limit and not signs and not _place(block, "timeout-minutes")[1]:
                # Room for a build and everything around it. A signature can wait for a person.
                block.insert(place + 2, f"{depth}timeout-minutes: {min(LONGEST, (number + 1) * LIMIT)}")
        if limit:
            steps.append(f"A build step for Arm64 may take {limit} minutes. After that it counts as failed, and the release goes on without Arm64. Change `timeout-minutes` if x64 already needs more than half of that.")
        names = _renamed(blocks[old], block)
        # The entries of a matrix share their steps. Those for other systems don't matter here.
        parts = block if copied else [line for a, b in _steps(block) if _for_windows(block[a:b]) for line in block[a:b]]
        same = _same_names(block if copied else [block[0], "    steps:", *parts], _own(block, re.findall(r"matrix\.([\w.-]+) ==", condition or "")))
        # A folder, a pattern or a variable says too little to warn about.
        if same and not copied and PACKAGE.fullmatch(posixpath.basename(same.strip("`"))) and not re.search(r"[*$]", same) and any(DOWNLOADS.search("\n".join(_code(blocks[job]))) for job in later):
            steps.insert(0, f"Give the Arm64 file its own name before you use this. Both builds can save a file with the same name, in {same}, and {', '.join(later[:4])} can then put the Arm64 file in the place of the x64 file.")
        reasons = {}
        uploads = bool(RELEASES.search("\n".join(_code(block))))
        replaces = copied and uploads and bool(_same_files(block, _own(block)))
        for job in later if copied else ():
            text = "\n".join(_code(blocks[job]))
            if uploads and not DOWNLOADS.search(text) and not OPENS.search(text) and not PACKAGE_MANAGER.search(text):
                # The builds fill the release, and this job does something else.
                continue
            opens = uploads and bool(OPENS.search(text))
            early = None if STATUS.search("\n".join(_code(blocks[job][slice(*_place(blocks[job], "if"))]))) else _runs_anyway(blocks, job)
            joined, reason = (None, f"The job {early} before it also runs after a failure, so make sure that a failed test still stops the release") if early else (None, "Both builds can put a file with the same name into the release") if opens and replaces else _joined(blocks[job], old, name, *names, opens, same)
            if joined:
                changed[job] = joined
            else:
                reasons.setdefault(reason, []).append(job)
        for number, (reason, jobs) in enumerate(reasons.items(), 1):
            one = len(jobs) == 1
            steps.append(f"The {'job' if one else 'jobs'} {', '.join(jobs[:4])} {'waits' if one else 'wait'} for {old}, and {'needs' if one else 'need'} {name} under `needs` too to take the Arm64 files. {reason}."
                         + (" Give each file its own name, or the Arm64 file can replace the x64 file." if number == len(reasons) else ""))
        if changed:
            one = len(changed) == 1
            steps.append(f"The {'job' if one else 'jobs'} {', '.join(changed)} now {'waits' if one else 'wait'} for {name} too, and still {'runs' if one else 'run'} when only that one fails.")
    if updates_with_tauri(source, files, block):
        if copied:
            ordered, others = _after_the_others(lines, block, name)
            block = ordered or block
            done = bool(ordered)
        else:
            ordered = _one_by_one(block)
            block = ordered or block
            done = bool(ordered or re.search(r"^\s*max-parallel:\s*1\s*(#.*)?$", "\n".join(block), re.M))
            entries = _entries(block, re.compile(""))
            head = "\n".join(block[slice(*entries[0][:2])]).partition(",")[0] if entries else ""
        public = not re.search(r"^\s*(releaseDraft:\s*[\"']?(true|\$)|releaseId:)", "\n".join(_code(block)), re.M)
        steps.append(("The Arm64 build now runs after the others" if copied else f"The builds now run one at a time{', Arm64 first' if ARM_RUNNER in head or ARM64.search(head) else ''}") + ", because builds that write latest.json at the same moment can lose entries, and those apps then find no update. "
                     + ("If the Arm64 build stops while it writes that file, run it again. " if copied else "")
                     + ("" if copied else "A release now takes as long as all builds together. ")
                     + ("The first build already makes the release public, so people can find it before the other files are there. Set `releaseDraft: true`, and publish it when all builds are done. " if public and not copied else "")
                     + "If that takes too long, see https://github.com/kim-fung/portwright/blob/main/docs/release-arm64.md#tauri" if done
                     else "Every build writes latest.json. Builds that do so at the same moment can lose entries, and those apps then find no update. Let only one of them run at a time.")
    changed[name] = block
    result = list(lines)
    for job, first, last in reversed(_blocks(lines)):
        if job in changed:
            result[first:last] = changed[job]
    return result, steps, set(changed), bool(releases)
