# Security

Report security problems privately through [GitHub's security advisories](https://github.com/kim-fung/portwright/security/advisories/new), not in a public issue. Don't include passwords or personal files.

## What Portwright does with your files

- `inspect`, `check` and `suggest` only read. They never run, load or change your app or project.
- For a folder on your PC, nothing goes over the network. For a public GitHub repository, `check` reads from GitHub, the Microsoft Store and PyPI.
- In the browser version, your files stay on your PC.
- The GitHub Actions step runs Portwright on the machine that builds your app and sends nothing anywhere.

`suggest` can write a GitHub Actions job. Read it before you use it: a copied job can have the same permissions and secrets as the original.
