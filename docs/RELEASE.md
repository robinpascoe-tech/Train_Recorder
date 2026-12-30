# Release Checklist

Use this checklist before tagging a public release.

## Standard Release Flow

1. Confirm the working tree is clean and current:

   ```bash
   git status --short --branch
   git log --oneline --decorate -n 5
   ```

2. Run local checks:

   ```bash
   bash -n Scripts/*.sh
   shellcheck --external-sources --exclude=SC1090,SC1091 Scripts/*.sh
   python3 -m unittest discover -s tests -p 'test_*.py' -v
   ruff check Scripts tests
   ruff format --check Scripts tests
   ```

3. Confirm GitHub Actions passes on `main`, including ShellCheck, Python tests, Ruff and the [Chromium dashboard checks](../README.md#development-notes).

4. Confirm public docs are current:

   - [INSTALL.md](INSTALL.md)
   - [OPERATIONS.md](OPERATIONS.md)
   - [ARCHITECTURE.md](ARCHITECTURE.md)
   - [SECURITY.md](SECURITY.md)
   - [WATCHDOG.md](WATCHDOG.md)
   - [HARDWARE.md](HARDWARE.md)
   - [ROADMAP.md](ROADMAP.md)

5. Confirm examples and generated references are sanitized:

   - `Config/*.example`
   - `Config/site.example.yaml`
   - sanitized recording tree in [OPERATIONS.md](OPERATIONS.md#recording-retention)

6. Run a final secret scan and manual review:

   - no real Broadcastify/Icecast passwords
   - no real mountpoints if considered private
   - no rclone tokens
   - no SSH keys or passwords
   - no generated recordings
   - no live `site.yaml`, `rtl_airband.conf`, or `rclone.conf`

7. Validate known recorder installs when practical:

   ```bash
   sudo /opt/train-recorder/Scripts/site_config.sh doctor
   sudo /opt/train-recorder/Scripts/validate_deploy.sh
   sudo /opt/train-recorder/Scripts/collect_diagnostics.sh
   ```

   Doctor should report zero failures, and deploy validation should report zero required failures. Warnings may still be acceptable when they are understood and documented, such as optional `pulse` group membership warnings on a working system-mode PulseAudio install.

8. Update [CHANGELOG.md](../CHANGELOG.md):

   - move only the matching release’s `Unreleased` entries to the new version
   - add the release date
   - keep later development entries under `Unreleased`

9. Create and push the tag:

   ```bash
   git tag -a vX.Y.Z -m "RailWave Pi vX.Y.Z"
   git push origin vX.Y.Z
   ```

   If local filesystem permissions block annotated tag creation, fix the local `.git` permissions first. A lightweight tag is acceptable only when the release notes and GitHub release clearly identify the release commit.

10. Create the GitHub release from the tag. Include the tested hardware/OS summary, important validation notes, and any known limitations.

## v1.6.0 validation before tagging

For Phase 2.5, run the [local checks](../README.md#development-notes) and [simulator](../README.md#dashboard-simulator) before field testing. Confirm that changing a simulated condition updates the corresponding status, that Healthy restores it and that production serves no simulation controls. Check CSV values against the selected period and filtered events, verify mobile heatmap scrolling and exit monitor mode. Run the deploy validator with the new favicon present on the test installation.

The local suite exercises a year of hourly observations in weekly batches, 720-hour retention, malformed files, interrupted replacement, concurrent readers, clock rollback and a 25-hour local day. These accelerated checks leave SD card endurance, systemd startup and real service recovery for field testing.

An earlier development build passed staged testing on the two-channel Pi using a temporary directory and Flask’s test client. The page, static assets and four JSON endpoints returned HTTP 200. Local Chromium tests used simulated data with one through four channels. A separate four-channel simulation covered 720 hours. These checks leave the following field tests outstanding.

- Test upgrading a v1.5.0 installation on accessible hardware. Preserve existing site settings and verify both old and new configurations before applying any changes.
- Run the deploy validator. Check each dashboard asset, the overview, status, history and trend responses, both optional timers where enabled, and the diagnostics archive.
- Confirm a real save appears once, survives the next history checkpoint and remains after a controlled test reboot. Compare hour boundaries and gaps against retained logs.
- Observe dashboard latency, CPU, memory, state size and recording continuity as the archive grows. Review at least one full daily cycle, then complete the production soak before tagging.
- Verify reception separately on the intended multi-channel hardware. Browser layout tests cannot establish RF coverage or SDR capacity.

## v1.5.0 validation before tagging

The reliability changes in `9d97b3d` entered production soak testing on 2026-12-29. All 38 tests passed locally and on the Pi at deployment. The dashboard restarted while RTLSDR-Airband and both VOX processes retained their PIDs. Doctor reported zero failures and warnings. The next scheduled network check passed all five probes with no actions.

Before tagging, review the proposed seven-day soak alongside the standard checks above.

- Check both recording channels, sync runs and any unexplained boots or recovery actions. The default snapshot window is one day, so review it during the soak.
- Verify that `reliability.stream.as_of` advances after a history run. Compare unknown time with observed availability and review recent events for connection losses.
- Confirm `wifi-check.json` shows the expected recovery stage and loss count. Review the isolated ping, cooldown and reboot tests without interrupting the production network.
- Check the diagnostics archive for `configs/incidents.json` and review sensitive data before sharing. Record any gaps in the [incident evidence](OPERATIONS.md#incident-evidence-and-stream-estimates).

## Current Known Installs

- Original production Pi: upgraded production SOX/PulseAudio architecture, templated `vox@...` services, rclone sync, cleanup, and health timers.
- Fresh Raspberry Pi OS Trixie Pi: validated from a minimal install through package setup, site configuration, recording, rclone sync, doctor, diagnostics bundle collection, dashboard, Wi-Fi/network check timer, status history, and recording diagnostics.
- The current Trixie Pi deployment uses `freq161265` desired and live RTLSDR-Airband config both at `squelch_snr_threshold = 15`, with PyYAML-backed site configuration, Python/Ruff CI checks, RuntimeWatchdogSec enabled, deploy-validation watchdog checks, and opt-in Wi-Fi remedy reboot gating available but still disabled by default.

## Historical Release Notes

- v1.0.0 established the production SOX/PulseAudio architecture, generated site configuration workflow, conservative installer, templated recorder services, rclone sync, cleanup, documentation, MIT license, and shell lint workflow.
- v1.1.0 added the doctor command, `site_config.sh doctor`, doctor output in diagnostics bundles, installer validation flow, and production-tested doctor behavior for PulseAudio group warnings.
- v1.2.0 added machine-readable status JSON, the optional read-only Flask dashboard, the optional Wi-Fi/network health check, dashboard dependency handling, dashboard operator-summary polish, and the read-only deploy validator.
- v1.3.0 added dashboard uptime/history, recording diagnostics, hardware watchdog documentation and phase 1 deployment notes, security hardening docs, per-channel RTLSDR-Airband squelch generation, and the soaked `161.265` SNR squelch setting.
- v1.4.0 added the testable Python `site_config.py` implementation, broader Python unit coverage, Ruff lint/format CI, PyYAML-only site parsing, `site_config.sh apply` hardening, and conservative PulseAudio/RTLSDR-Airband restart rate limiting validated on the Trixie Pi.
- RTLSDR-Airband native MP3 recording was tested with versions 5.1.1 and 5.2.0 but is not the production recording path because it did not produce reliable file output on the target Pi.
