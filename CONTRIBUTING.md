# Contributing

Thank you for helping. You don't need to write code: a report that says "Portwright got my app wrong" is one of the most useful things you can send.

## Report a wrong result

[Open a check report](https://github.com/kim-fung/portwright/issues/new?template=check-report.md) with the repository, what Portwright said and what is true. We turn each confirmed mistake into a test.

## Change the code

Portwright needs Python 3.11 or newer and has no other dependencies.

```powershell
git clone https://github.com/kim-fung/portwright
cd portwright
py -m pip install -e .
python -m unittest discover -s tests
```

| Part | Where |
| --- | --- |
| Rules for each kind of app | `portwright/frameworks/` |
| How the smallest change is chosen | `portwright/check.py` |
| Patches | `portwright/frameworks/*_suggest.py` and `electron_builder.py` |
| Built files | `portwright/inspection.py` and `pe.py` |
| Website | `site/`. Run `python scripts/build_site.py build/site --serve 8000` to preview it. |

## What makes a good rule

- **It has evidence.** Point to a file and line. For a package, open the newest version and look for Arm64 files.
- **It was tried.** If a rule says that Windows or a compiler behaves in some way, build a small example and run it.
- **It stays quiet when unsure.** Use `review` for something that may not matter. Use `blocker` only if a native build can't work until it is solved.
- **Its patch is safe.** A suggestion must never change what x64 or x86 users get without saying so. If a project is unusual, refuse and explain why.
- **It has a test** that fails without your change.

Please don't add rules for one specific app. Put what you learned from an app in `case-studies/`.

## Pull requests

Describe the problem, the smallest change that solves it, and how you checked it. The [experimental workflow](docs/workflow.md) for coding agents has stricter rules: don't weaken its approval, source-scope, artifact-identity or Examiner checks.
