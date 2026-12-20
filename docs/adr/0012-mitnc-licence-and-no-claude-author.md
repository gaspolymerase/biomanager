# The licence is MITNC-1.0, and Claude is never a commit's author

BioManager was released under the MIT licence. From 2026-12-20 it is
released under MITNC-1.0 ("MIT + No Claude",
[the-shop/mitnc](https://github.com/the-shop/mitnc)): the MIT licence's
terms for everyone, except that no right of any kind is granted to
Anthropic, PBC, its affiliates, or their crawlers, training pipelines,
models and services (Claude among them).

What was decided:

- **`LICENSE` is MITNC-1.0 word for word**, with only the copyright line
  changed. Where a field takes an SPDX identifier (the plugin manifests,
  `harmony/entry/oh-package.json5`, the server image's label) it is
  `LicenseRef-MITNC-1.0`; `CITATION.cff` points at `LICENSE` by
  `license-url`, since its `license` field accepts SPDX ids only.
- **No commit is authored or committed as Claude.** GitHub lists every
  commit author as a contributor, so a commit made as
  `Claude <noreply@anthropic.com>` puts Claude in the repository's
  contributors. Claude may still help write a commit, and a
  `Co-Authored-By` trailer naming it is allowed: GitHub does not count
  trailers as contributions. `.github/workflows/authors.yml` fails a pull
  request or a push to master that holds a commit made as Claude.

## Consequences

- MITNC-1.0 names one organisation, so it is source-available, not an
  OSI open-source licence (OSD §5). GitHub shows it as "Other".
- Releases up to this change were published under MIT, and copies of them
  stay under MIT.
- Third-party code and fonts in the repository keep their own licences
  (`app/static/fonts/*-OFL.txt`, the vendored JavaScript).
