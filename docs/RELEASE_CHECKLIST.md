# Shared source release checklist

## Desktop app

Test the downloaded package, not a development build. Record the release tag,
OS, output device and result for each step. Mark blocked steps separately from
passes. A successful build or offline benchmark does not verify playback.

- [ ] Verify the archive checksum and follow the
      [setup guide](README.md#desktop-app) from a clean profile. Record signing,
      permission or launch blockers.
- [ ] With stereo headphones at low volume, check the initial power and strength
      against the release notes. Confirm unprocessed playback first.
- [ ] Try Voices on Weak on one side and None on the other. Swap sides, then
      bypass. Confirm the controls and what you hear agree.
- [ ] Stop processing, change outputs and reconnect the headphones. Verify that
      status and playback recover. On Windows restore physical playback first.
- [ ] Quit fully, confirm normal playback without the app, then relaunch and
      check the saved profile. Repeat after an extended listening session.
- [ ] Have a second person follow the guide without coaching. Record where they
      got stuck and whether they could restore normal sound without help.
- [ ] Navigate without a mouse. Verify per-ear labels, mode selection, Escape,
      focus return, and status changes with a screen reader and at 200% zoom.
      Check controller navigation separately on the target hardware.
- [ ] With a game running, record the device, sample rate, buffer size,
      duration, callback timing distribution, missed deadlines and any audible
      dropouts. Do not substitute offline DSP averages for live measurements.

## Decky handoff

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
