# Which popular apps have an Arm64 version?

[See the page](https://kim-fung.github.io/portwright/apps/). It is updated every week.

- `list.json`: the apps, with links to problems that we reported.
- `status.json`: the answers when this was last changed by hand. The weekly ones are in the [`app-status` branch](https://github.com/kim-fung/portwright/tree/app-status).

## How it works

Portwright reads the latest GitHub release of each project. It opens the downloads and looks at the processor that the app was made for. It doesn't run them.

A wrong answer is unfair to a project, so these rules apply:

- **What is in a file counts for more than its name.** The page says so when we only have the name.
- **"No Arm64 download" needs proof.** Every Windows download is labelled for another processor, or we opened one and nothing hints at Arm64.
- **We tell the project first.** A problem with an Arm64 version is shown only when there is a public report about it.
- **"Not sure" is a normal answer.** If an Arm64 download disappears, the page says this until a person has looked.

If a project releases several things separately, add `tag` with the start of the right one, for example `"tag": "desktop-"`.

To correct an automatic answer, add `answer` to the app in `list.json`. With a `version`, it stops counting when a newer version is out:

```json
"answer": {"version": "v1.2.0", "status": "none", "reason": "Why, in one or two sentences."}
```

## Add an app or fix an answer

[Open an issue](https://github.com/kim-fung/portwright/issues/new?title=App%20status%3A%20), or add a line to `list.json`, with all five values:

```json
{"repo": "owner/name", "name": "My App", "about": "Notes", "group": "Writing and notes", "stars": 1200}
```

An app needs a public GitHub repository with Windows downloads in its releases, and at least 1,000 stars. Is it your project, and do you want it off the list? Tell us, and we remove it.

To try it:

```
python scripts/app_status.py status.json --only owner/name
```