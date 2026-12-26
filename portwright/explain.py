"""Say in plain words why an Arm64 build failed, from its log."""

import re

# GitHub's command line can write the escape character as ^[.
ANSI = re.compile(r"(?:\x1b|\^\[)\[[0-?]*[ -/]*[@-~]|\x1b[\]PX^_].*?(?:\x07|\x1b\\)|\x1b.?|\x9b[0-?]*[ -/]*[@-~]")
# A log can hold characters that move the cursor or turn the text around.
HIDDEN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]")
LONGEST = 2000
CLOCK = re.compile(r"^\d\d:\d\d:\d\d(?:\.\d+)? \[\w+\] ")
ECHO = re.compile(r"(?:\x1b|\^\[)\[36;1m(?!.*(?:\x1b|\^\[)\[31)")
STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
# What GitHub itself adds.
FRAME = re.compile(r"##\[(start|end)-action |Cleaning up orphan processes|Terminate orphan process|Post job cleanup|\[command\].*git(\.exe)?\"? |Removing credentials config|.*git-credentials-")
MAX_SIZE = 200_000_000
HARMLESS = re.compile(r"^fatal: (?:No tags|No names|HEAD does not|not a git)|\bwarning\b|\bcache\b.*not found|not found for input|\b0 (errors?|failed|failures?)\b|-- .*(?:not found|Failed)$|\.\.\. ok$|\bPASS(ED)?\b|(Downloaded|Compiling|Checking|Downloading) \S+ v\d", re.I)
CODE = re.compile(r"\berror [A-Z]+\d+\b")
ERROR = re.compile(r"\berror\b|\bfatal\b|\bFAIL(ED|URE)?\b|\bpanic\b|exception\b|cannot (find|open)|not recognized|command not found|no such file", re.I)

# (kind, what the line looks like, what it means, what to try). The first match in the log wins, because later errors often follow from it.
CAUSES = [(kind, re.compile(pattern), meaning, action) for kind, pattern, meaning, action in (
    ("python version", r"The version '([^']+)' with architecture 'arm64' was not found for (?:Windows|win32)",
     "GitHub has no Python {0} for Windows Arm64.", "Use Python 3.11 or newer in actions/setup-python."),
    ("build tools", r"error MSB8020: .*?Platform Toolset = '(v14\d\w*)'",
     "The project asks for the Visual Studio build tools {0}, which this machine doesn't have.", "Add /p:PlatformToolset=v145 to the MSBuild command. GitHub's Windows Arm64 machine only has Visual Studio 2026."),
    ("x64 package", r"ERROR: (\S+(?:win_amd64|win32)\.whl) is not a supported wheel on this platform",
     "The build installs {0}, which is made for x64 or x86 Python.", "Find where the project names this file, and use its win_arm64 version. If there is none, the package has to be built from source."),
    ("no matching package", r"ERROR: No matching distribution found for (.+)",
     "pip found no version of {0} that fits this Python on Arm64.", "Look at the versions that pip lists. If the project names an exact version, allow a newer one that has a win_arm64 file."),
    ("package from source", r"Failed building wheel for ([\w.-]+)|Failed to build `([^`\s]+)`|Failed to build '([^']+)' when|Failed to build installable wheels for some pyproject\.toml based projects \(([^)]+)\)",
     "{0} had no ready-made file for Arm64, so it was built from source, and that failed.", "See if a newer version has a win_arm64 file. If not, the lines below show what its build needs."),
    ("x64 target", r"LNK1112: module machine type 'ARM64' conflicts with target machine type '(x64|x86|X64|X86)'",
     "The build makes a program for {0}, but one of its files is already for Arm64.", "Set the build itself to Arm64. Look for {0} in its platform, its target and the command that sets up the compiler."),
    ("wrong processor", r"(?:LNK1112: module machine type|LNK4272: ?library machine type) '([^']+)' conflicts with (?:target|the target) machine type '([^']+)'",
     "The linker got a file for {0}, but it builds for {1}.", "The line names the library or object file. Get or build its Arm64 version."),
    (".NET for x64", r"Could not find '?dotnet(?:\.exe)?'? host for the '(X64|X86)' architecture",
     "The tests were built for {0}, but this machine only has .NET for Arm64.", "Build the tests for win-arm64, for example with -p:RuntimeIdentifier=win-arm64. Check if the app is also fixed to x64."),
    ("Visual Studio", r"(could not find any instance of Visual Studio)",
     "CMake didn't find the version of Visual Studio that the build asks for.", "GitHub's Windows Arm64 machine only has Visual Studio 2026. Use the generator \"Visual Studio 18 2026\", or leave the generator out."),
    ("Visual Studio", r"(Could not find any Visual Studio installation to use)",
     "node-gyp didn't find a Visual Studio that it can use, so it couldn't build a package with native code.", "The lines with `find VS` say why. An update of node-gyp, or of the tool that brings it such as @electron/rebuild, often helps, because older versions have trouble with new versions of Visual Studio."),
    ("runtime pack", r"error (NETSDK\d+: [^\[]*win-arm64)",
     ".NET says that something is missing for win-arm64.", "The error names it. An older .NET version or package may not support Windows Arm64."),
    ("x86 code", r"(?:Cannot open include file: '|fatal error: '?)((?:[xepstnwai]?mm|x86|imm|avx\w*|cpuid)(?:intrin)?\.h)|(This header is only meant to be used on x86)",
     "The code uses instructions that only x64 and x86 processors have.", "Put this code behind a processor check, and give Arm64 a plain C version or a NEON version."),
    ("crash", r"(?:exit(?:ed)?(?: with)?(?: code)?|code)[ :=(]+(?:-1073741819|3221225477|0x[Cc]0000005)\b",
     "A program crashed because it used memory that it isn't allowed to use.", "The line shows which program. If it runs fine on x64, look for a version with a fix for Arm64."),
    ("missing DLL", r"(?:exit(?:ed)?(?: with)?(?: code)?|code)[ :=(]+(?:-1073741515|3221225781|0x[Cc]0000135)\b",
     "A program didn't start because it is missing a DLL.", "Check that the DLLs beside it are for the same processor as the program."),
    ("nothing to save", r"##\[error\]No files were found with the provided path: (.+?)\. No artifacts will be uploaded",
     "The job found nothing to save at {0}.", "Check the name and folder that the build really uses. An Arm64 build often gets another name or folder. Then check that the build made it."),
    ("patch", r"error: patch failed: (\S+)",
     "A patch no longer fits the source, at {0}.", "Update the patch, or use the version of the source that it was made for."),
    ("missing program", r"(?:^|\s)([\w.+-]+): command not found|The term '([^']+)' is not recognized as a name|'([^']+)' is not recognized as an internal or external command",
     "The program {0} wasn't found.", "GitHub's Windows Arm64 machine has fewer programs than the x64 one. Install it in an earlier step. If an earlier step should have done that, look for an error there."),
    ("missing library", r"(?:error LNK2019|error LNK2001): unresolved external symbol (?:\"(?:[^\"(]*[^\w:~\"(])?([\w:~]+)\(|([\w@?$.]+))",
     "The linker didn't find {0}.", "A library or a source file is missing from the Arm64 build, or it was built for another processor. Look for a line with LNK4272 above."),
    ("Rust package", r"error: failed to run custom build command for `([^`]+)`",
     "The Rust package {0} failed while it prepared its own native code.", "The lines below show why."),
)]
COMPILER = re.compile(r"^(?:##\[error\])?\s*((?:[A-Za-z]:)?[^\s:()][^:()]*?\.\w+)(?:\((\d+)[^)]*\)|:(\d+)(?::\d+)?)\s*:\s*(?:fatal )?error\b:?\s*(.*)|^\s*error(?:\[E\d+\]): (.*)|^\s*(?:##\[error\])?[^\s:](?:[^:]|:[\\/])* : (?:fatal )?error [A-Z]+\d+: ")

# Each test tool says at the end how it went.
TESTS = [re.compile(pattern) for pattern in (
    r"^=+ .*\b(\d+) failed\b.* in [\d.:]+|^(\d+) failed, .* in [\d.]+", r"^\s*Failed!\s+- Failed:\s+(\d+)", r"^\d+% tests passed, (\d+) tests? failed out of", r"^test result: FAILED\..*? (\d+) failed",
    r"^FAIL\t\S+", r"^\[error\] Failed: Total \d+, Failed (\d+)", r"^Tests:\s+(\d+) failed", r"^\s*Tests\s+(\d+) failed", r"^\s*(\d+) failing\b", r"^\[  FAILED  \] (\d+) tests?", r"^Test Run Failed")]
NAMES = [re.compile(pattern) for pattern in (r"^FAILED (\S+::\S+)", r"^--- FAIL: (\S+)", r"^test (\S+) \.\.\. FAILED$", r"^\s+Failed (\S+)(?:\(.*\))? \[", r"^\s+\d+ - (\S+) \((?!Disabled|Skipped|Not Run)[\w ]+\)", r"^\[  FAILED  \] (\S+\.\S+)")]


def _clean(text):
    return HIDDEN.sub("", ANSI.sub("", text))


def _read(text):
    """The lines that the job printed, as (number, step, text), one list for each step. GitHub also prints the commands themselves, which are left out."""
    steps, command, last = [[]], False, None
    for number, whole in enumerate(text.split("\n"), 1):
        parts = whole.split("\t", 2)
        named = len(parts) == 3 and STAMP.match(parts[2])
        step = _clean(parts[1][:200]) if named else ""
        if (parts[0] if named else "", step) != last:
            steps.append([])
            last = (parts[0] if named else "", step)
        for line in STAMP.sub("", parts[2] if named else whole).split("\r"):
            line = line[:LONGEST]
            plain = CLOCK.sub("", _clean(line)).rstrip()
            if plain.startswith("##[group]Run "):
                command = True
                if step in ("", "UNKNOWN STEP"):
                    steps.append([])
            elif plain.startswith("##[endgroup]"):
                command = False
            elif not command and plain.strip() and not FRAME.match(plain) and not ECHO.match(line):
                steps[-1].append((number, step, plain))
    return [step for step in steps if step]


def _failed_steps(steps):
    """The steps that ended with an error, each up to that error, and whether the log has only such steps."""
    failed = []
    for step in steps:
        end = max((place for place, line in enumerate(step) if line[2].startswith("##[error]")), default=None)
        if end is not None:
            failed.append(step[:end + 1])
    only = len(failed) == len(steps) and all(step[0][1] not in ("", "UNKNOWN STEP") for step in steps)
    return failed or [[line for step in steps for line in step]], only


def _count(match):
    """How many tests failed, or 1 when the line doesn't say."""
    return next((int(value) for value in match.groups() if value), 1)


def explain(text):
    """What stopped the build. `kind` is None when the log doesn't show a cause that Portwright knows."""
    steps = _read(text)
    if not steps:
        raise ValueError("The log is empty. Use the log of the failed job, for example: gh run view RUN_ID --log-failed")
    failed, only = _failed_steps(steps)
    results = [_explain(step) for step in failed]
    # A job can go on after a step that failed, so the last clear cause counts. Steps that clean up or save files
    # also run after a failure, and often fail because of it. A log of only the failed steps starts with the right one.
    clear = [result for result in results if result["kind"] not in (None, "missing program", "nothing to save")]
    # Tests also fail when the build before them did.
    clear = [result for result in clear if result["kind"] != "tests"] or clear
    return results[0] if only or not clear else clear[-1]


def _explain(lines):
    tests = [place for place, (_, _, line) in enumerate(lines) for pattern in TESTS if (match := pattern.match(line)) and _count(match)]
    compiler = [place for place, (_, _, line) in enumerate(lines) if (match := COMPILER.match(line)) and (CODE.search(line) or not HARMLESS.search(line))]
    coded = [place for place in compiler if CODE.search(lines[place][2]) and "TESTERROR" not in lines[place][2]]
    causes = [(place, cause, match) for place, (_, _, line) in enumerate(lines) if not re.match(r"\s*(#(?!#)|//)", line) for cause in CAUSES if (match := cause[1].search(line))]
    # Many builds look for a program and go on without it, and pip can go on after a package that it couldn't build.
    installed = max((place for place, (_, _, line) in enumerate(lines) if line.lstrip().startswith("Successfully installed")), default=-1)
    strong = [place for place, cause, _ in causes if cause[0] != "missing program"] + compiler
    causes = [item for item in causes if not (item[1][0] == "missing program" and any(place > item[0] for place in strong)) and not (item[1][0] == "package from source" and item[0] < installed)]
    # Tests print errors on purpose. Only an error after their result can be what stopped the job.
    if tests:
        causes = [item for item in causes if item[0] > tests[-1]]
        compiler = [place for place in coded if place > tests[-1]]
    if tests and not causes and not compiler:
        # The last run counts, because the job went on after the ones before it.
        place = tests[-1]
        earlier = [other for other in tests if place - other > 200]
        names = list(dict.fromkeys(match[1] for _, _, line in lines[earlier[-1] + 1 if earlier else 0:] for pattern in NAMES if (match := pattern.match(line))))
        return {"kind": "tests", "what": "The tests failed, not the build itself.", "step": lines[place][1], "names": names, "line": lines[place][0], "evidence": [lines[place][2].strip()],
                "next": "Run the same tests on x64. If they pass there, the failing ones point to code that behaves differently on Arm64. To get an app to try in the meantime, build it before the tests or in a job without them."}
    if causes:
        place, (kind, _, meaning, action), match = causes[0]
        values = [value for value in match.groups() if value] or [""]
        after = [line.strip() for _, _, line in lines[place + 1:place + 60] if ERROR.search(line) and not HARMLESS.search(line)] if kind in ("package from source", "Rust package") else []
        before = [lines[place - 1][2].strip()] if place and kind == "no matching package" and "from versions" in lines[place - 1][2] else []
        return {"kind": kind, "what": meaning.format(*values), "step": lines[place][1], "names": [], "line": lines[place][0], "evidence": [*before, lines[place][2].strip(), *after[:3]], "next": action.format(*values)}
    if compiler:
        number, step, line = lines[compiler[0]]
        return {"kind": "compiler", "what": "The build stopped at an error in the project or its code.", "step": step, "names": [], "line": number, "evidence": [line.strip()],
                "next": "Start with this first error, because later ones often follow from it. If the same project builds for x64, look for a processor check that leaves out Arm64."}
    errors = [(number, step, line.strip()) for number, step, line in lines if ERROR.search(line) and (CODE.search(line) or not HARMLESS.search(line)) and "Process completed with exit code" not in line]
    errors = [item for item in errors if re.match(r"(##)?\[error\] ?\S", item[2])] or errors
    # CMake explains its errors in the lines after the first one.
    message = next((place for place in range(len(lines) - 1, -1, -1) if lines[place][2].startswith("CMake Error")), None)
    if message is not None:
        return {"kind": None, "what": "CMake stopped with an error.", "step": lines[message][1], "names": [], "line": lines[message][0],
                "evidence": [line.strip() for _, _, line in lines[message:message + 6]], "next": "The lines after the first one say what is missing or wrong."}
    return {"kind": None, "what": "Portwright doesn't know this error." if errors else "The log shows no clear error.", "step": (errors or lines)[-1][1], "names": [], "line": errors[0][0] if errors else None,
            "evidence": [line for _, _, line in (errors if len(errors) < 6 else errors[:2] + errors[-3:])] or [line.strip() for _, _, line in lines[-5:]],
            "next": "One of these lines probably shows the cause. The full log has more around it."}


def render_explanation(result):
    short = [line if len(line) <= 300 else line[:297] + "..." for line in result["evidence"]]
    output = ["PORTWRIGHT EXPLAIN", result["what"], ""]
    if result["step"] and result["step"] != "UNKNOWN STEP":
        output.append(f"Step: {result['step']}")
    if result["line"]:
        output.append(f"Line {result['line']} of the log:")
    output += [f"  {line}" for line in short]
    if result["names"]:
        output += ["", "Failed tests:", *(f"  {name}" for name in result["names"][:10])]
        if len(result["names"]) > 10:
            output.append(f"  and {len(result['names']) - 10} more")
    output += ["", f"Next: {result['next']}", "", "This is a likely reading of the log, not proof. Nothing was run."]
    return "\n".join(output) + "\n"
