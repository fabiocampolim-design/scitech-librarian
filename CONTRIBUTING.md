# Contributing to SciTech Librarian

Report defects or propose a contribution in an [issue](https://github.com/fabiocampolim-design/scitech-librarian/issues). For a provider problem, include a minimal example, the provider's exact archived query and the relevant error. Keep credentials and private research exports out of reports. [Security reporting](SECURITY.md) · [Code of Conduct](CODE_OF_CONDUCT.md)

## Code and data

- Keep the runtime compatible with Python 3.9+ and its standard library. Optional tools may enhance PDF output.
- Use documented APIs and respect access entitlements. For a new backend, submit its configuration and show how its Boolean queries and counts compare with the provider interface. [Configuration examples](docs/FUTURE_BACKENDS.md)
- Add a failing test for a behavior change, then run the offline suites. Use synthetic data or suitably licensed samples. [Source terms](docs/THIRD_PARTY.md)
- Keep console and audit logs in English. Translate report labels in `i18n.py` and preserve records and query strings as received.

## Verify a change

```sh
python tests/test_librarian.py
python tests/test_run_archives.py -v
python -m unittest discover -s tests -p "test_project*.py" -v
python tests/test_githubify_conformance.py -v
python -m pyflakes .
```

Install `pyflakes` in your development environment. CI runs these checks on Linux, Windows and macOS with Python 3.9 and 3.13. The conformance suite skips the byte comparison when the maintainer's private reference file is unavailable.

## Update documentation

The README gets a researcher to a first result. The [manual](docs/USER_MANUAL.md) explains workflows. The [command reference](AGENTS.md) covers every public CLI option. Update the reference and CLI help together.

For README or manual edits, update the four translations (pt-BR, es, de, fr). Keep commands, example data and flags identical across languages. Stamp translations after reviewing their meaning, then rebuild the HTML and PDF manuals.

```sh
python docs/build_manual.py --stamp-translations
python docs/build_manual.py
```

Submit a focused pull request with a changelog entry. Contributions use Apache-2.0. Keep SPDX headers on Python files. The maintainer handles version changes, release tags and publication.
