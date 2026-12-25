# Third test: fingerprints

A separate AI agent picked 50 apps that we hadn't used before and worked out the right answer for each one. We publish the fingerprints of its files here before we run `check` on the apps and before we open the answers. After the test, we'll publish the files themselves. Anyone can then compare the fingerprints and see that nothing was changed.

```text
457be16f44cbbbbca98d5ec079f9e83315f4a794b5d3a9ceee4fa5d2cdc99619  key.json
dd590a30ad3b75e5a0109c171781df4648889c7057dff5522339fe39761fdf58  hidden-repos.txt
14b92f49e9331de6174421c16345f24df11077c26de0575b9efcb418049e7d0a  rule.md
```

These are SHA-256 hashes of the answers, the list of apps with their commits, and the rules for picking and judging them.

## The reports

On 25 December 2026 we ran `check` once on all 50 apps, with version 0.4.0 and with the new version ([commit `e9638ac`](https://github.com/kim-fung/portwright/commit/e9638ac)). We publish both reports here before we open the answers:

```text
53dc2c90c6bb46b883014a89deefc020e7942a8654ede4f2ca8b362d2b270c9f  validation-3-predictions.txt
22cee5a3308c31a39a61c91d1ecdefe623e06f8794698ac1a7c243af849f4121  validation-3-predictions-v0.4.0.txt
```

## The files

After the test, we published the files that belong to the first fingerprints, with clearer names: [`key.json`](validation-3-answers.json), [`hidden-repos.txt`](validation-3-apps.txt) and [`rule.md`](validation-3-rules.md). [Read the results](validation.md#third-test-25-december-2026).
