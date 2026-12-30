# Contributing

## Maintainer and access

Collin Schupman (@collinschupman) is the sole maintainer and decides which
changes are merged and released. Contributions are welcome through pull requests
from forks. The [CODEOWNERS](CODEOWNERS) file identifies the maintainer for all
files; GitHub repository permissions control who can push or merge changes.

## Branches

`main` contains the cross-platform development code. A passing CI run alone does
not establish real-device release readiness. The shared repository has two
active feature branches:

- `feature/dsp-v2` for audio processing and listening experiments.
- `feature/architecture` for desktop hosts, UI, settings, lifecycle, and
  packaging.

Use a detached worktree to test both together without mixing their histories or
maintaining a third feature branch.

For contributions from forks, use short-lived branches and submit a pull request
against `main`:

- `feature/<short-name>` for new functionality
- `fix/<short-name>` for bug fixes

Delete short-lived branches after they are merged.

## Development flow

Fork the repository on GitHub and clone your fork. Configure the original
repository as the upstream remote:

```bash
git clone https://github.com/YOUR-USERNAME/ear-tuner.git
cd ear-tuner
git remote add upstream https://github.com/collinschupman/ear-tuner.git
```

Start new work from the latest upstream `main` branch:

```bash
git fetch upstream
git switch main
git merge --ff-only upstream/main
git switch -c feature/descriptive-name
```

Keep commits focused, push your branch to your fork, and open a pull request
against this repository's `main` branch:

```bash
git push -u origin feature/descriptive-name
```

The maintainer reviews and merges accepted changes and creates Semantic
Versioning tags when preparing releases.

## Checks

Install dependencies as described in the
[developer guide](../docs/DEVELOPERS.md) and run the checks relevant to your
changes before requesting review. Include the commands and results in your pull
request, and state what you could not run.

The Linux CI workflow runs the following checks, including Decky packaging:

```bash
pnpm install --frozen-lockfile
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
pnpm run format:check
.venv/bin/python -m unittest discover -s src/tests -t src -v
pnpm test
pnpm run package:decky
```

`pnpm run package:decky` requires Linux or SteamOS and PipeWire development
files; it cannot complete on macOS or Windows. It builds and tests the native
target separately, then packages the tracked release executable. Validate that
executable against the source before releasing it.

For native and desktop changes, also use the platform-specific build, test, and
real-device validation steps in the [native](../native/README.md),
[macOS](../docs/MACOS.md), and [Windows](../docs/WINDOWS.md) guides. The Windows
workflow builds and tests the Windows native and desktop components. Automated
tests do not replace live audio validation.

CI also runs RealtimeSanitizer checks for native audio callbacks. CodeQL scans
C++, JavaScript/TypeScript, and Python on pull requests and `main`, and weekly
for newly detected issues. GitHub Actions must be pinned to full commit SHAs;
Dependabot maintains those pins. Routine minor and patch dependency updates are
grouped, while major updates remain separate for review.

See the [developer guide](../docs/DEVELOPERS.md) for setup and source layout.
Release packaging and real-device validation are maintainer tasks; see the
[release checklist](../docs/RELEASE_CHECKLIST.md).

## Pull requests

Keep pull requests small enough to review, explain user-visible and DSP behavior
changes, and include focused tests. Avoid mixing unrelated refactors with a
behavioral change. Update documentation when commands, settings, APIs, or audio
behavior change.

Report security vulnerabilities privately using the
[security policy](../SECURITY.md), not public issues or discussions.
