# Shared source release checklist

This repository supplies the shared code and Linux executable. The
[Decky plugin release checklist](https://github.com/collinschupman/decky-ear-tuner-plugin/blob/main/docs/RELEASE_CHECKLIST.md)
tracks distributed archives, device testing, and store review. A change here
does not automatically update the plugin.

Before handing a revision to the plugin repository:

- [ ] Run the [contributor checks](../.github/CONTRIBUTING.md), including native
      tests, and verify CI, Windows desktop, and CodeQL results.
- [ ] Rebuild the Linux backend after native changes. Record the source commit,
      toolchain, shared library requirements, and SHA-256. Review
      [third-party notices](THIRD_PARTY_NOTICES.md) and dependency audits.
- [ ] Publish the reviewed revision and update the plugin's shared source pin.
      Verify the executable inside the Decky CLI ZIP against the reviewed hash.

The
[Decky beta 2 release](https://github.com/collinschupman/decky-ear-tuner-plugin/releases/tag/v0.1.0-beta.2)
uses shared revision `471ddff`. It is not a desktop release.
