# Roadmap

Completed:

- Initial SOX volume tuning to reduce clipping while preserving intelligibility. Per-channel `SOX_VOLUME` overrides are supported, and the current production config lowers `freq160545` one notch below the shared default.
- Recording sample diagnostics for recent MP3 count, duration, size, RMS amplitude, and peak amplitude.
- Per-channel RTLSDR-Airband squelch options in generated config, with `161.265` now using `squelch_snr_threshold: 15` after additional soak tuning.
- Dashboard history separates operational warnings from clipping trend warnings.
- Production SOX/PulseAudio architecture soak tested on the original recorder Pi with templated `vox@...` services, rclone sync, health checks, cleanup, and raspiBackup adjustments.
- Fresh Raspberry Pi OS Trixie minimal install validated on a Raspberry Pi 3, including package install, site configuration, recording, and rclone sync.
- Dynamic health and status reports based on configured `VOX_CHANNELS`.
- Templated `vox@...` recorder services for channel-specific recorder instances.
- Conservative Raspberry Pi installer with optional prerequisite installation and RTLSDR-Airband source build.
- Generated site configuration workflow with `site_config.sh wizard`, `generate`, `plan`, `diff`, `apply`, and `doctor`.
- Wizard defaults sourced from existing `/etc/train-recorder/site.yaml`, with sensitive Broadcastify values masked in prompts.
- Daily empty-directory cleanup service with summarized journal output.
- Documentation refresh for the current generated-config workflow.
- Log and retention policy notes for long-running installs.
- Sanitized sample recording directory tree and filename format documentation.
- Automated shell linting with GitHub Actions and ShellCheck.
- `site_config.sh apply` preflight checks, redacted generated-file diffs, and clearer restore notes.
- Broadcastify/Icecast placeholder validation before applying generated RTLSDR-Airband config.
- PulseAudio system-mode access and per-user PulseAudio disablement documented and handled by the installer.
- `/var/log` tmpfs and PCP disablement guidance for SD-card-friendly long-running installs.
- v1.1 doctor command, `site_config.sh doctor` alias, diagnostics bundle doctor output, installer validation flow, and release validation on both known Pi installs.
- Dashboard foundation with `site_config.sh doctor --json`, reusable status JSON collection, optional read-only Flask dashboard, dashboard systemd unit, and diagnostics bundle status JSON.
- Wi-Fi/network check first pass with JSON state, check-only timer, manual conservative remedy mode, dashboard/status integration, and diagnostics bundle capture.
- Dashboard operator-summary polish after real use, with clearer failure, warning, recency, network, and pending-recording display.
- Read-only post-deploy validator for repeatable commit, service, timer, doctor, dashboard, Wi-Fi/network, summary, and warning-log checks.
- Hardware watchdog planning notes for conservative host-level recovery, service policy review, soak testing, and rollback.
- Dashboard history first pass with rolling JSON snapshots and 24-hour trend summaries.
- `site_config.sh` refactored into a testable Python module with unit coverage for parsing, planning, apply reconciliation, and status helpers.
- `site_config.sh apply` now cleans up stale generated channel env files and disables sync cleanly when `rclone_remote` is removed.
- Failure-oriented `site_config.sh apply` tests for missing runtime paths, partial file update failures, `systemctl` failures, stale non-file targets, and restore-note output.
- Python CI coverage for unit tests plus Ruff lint and format checks alongside ShellCheck.
- PyYAML-only `site_config.sh` parsing, with `install.sh` ensuring `python3-yaml` is installed.
- Conservative `pulseaudio.service` and `rtl_airband.service` restart policies with systemd rate limiting.
- Real-Pi smoke testing for forced PulseAudio and RTLSDR-Airband crashes, including successful recovery and clean deploy validation afterward.
- `validate_deploy.sh` now warns when the systemd host hardware watchdog is disabled.
- Wi-Fi/network remedy mode now supports opt-in reboot after repeated core connectivity failures, with a success-cleared latch to avoid reboot loops during persistent outages.
- RailWave Pi branding, logo integration, and dashboard header updates are in place while deployed `train-recorder` paths and unit names remain stable for compatibility.

Release readiness:

- v1.0.0 tagged and released.
- v1.1.0 tagged and released.
- v1.2.0 release notes prepared after an 18-hour clean dashboard soak on the fresh Trixie Pi.
- v1.3.0 tagged and released with dashboard history, recording diagnostics, watchdog/security docs, and per-channel RTLSDR-Airband squelch generation.
- v1.4.0 tagged and released with Python site_config refactor, broader test coverage, PyYAML-only site parsing, Ruff CI, apply hardening, and conservative core-service restart policies.
- Continue using [RELEASE.md](RELEASE.md) before future tags.

Future ideas:

- Continue soaking the Raspberry Pi hardware watchdog configuration before adding any service-level `WatchdogSec=` notification policy or automatically enabling Wi-Fi remedy reboots on production timers.
- During a maintenance window, deliberately exhaust the `pulseaudio.service` and `rtl_airband.service` start-limit bursts on test or physically accessible hardware to confirm repeated failures stop retrying as intended.
- Continue monitoring SOX clipping warnings after longer soaks and adjust per-channel gain if needed.
- Add dashboard surfacing for unusually long recordings, repeated false-opens, or other per-channel anomaly signals to make squelch tuning more proactive.
- Add a `site_config.sh` export/import or backup helper for portable sanitized site definitions and easier recorder replacement.
- Add an optional authenticated dashboard deployment pattern, such as documented reverse-proxy examples for Tailscale, Caddy, or nginx.
- Add a bootstrap/provisioning checklist or script for fresh Pi setup in WSL-backed development environments so new recorder builds are more repeatable.
- Add optional runtime-only cleanup guidance for removing build dependencies after RTLSDR-Airband is built.
- Add more hardware examples from other locations and antenna/SDR combinations.

## Proposed development sequence after v1.4.0

Keep the proven RTLSDR-Airband, PulseAudio, SOX, RAM disk and rclone pipeline, historical MP3 paths and names, and current gain and squelch settings. Leave native recording experimental. Preserve deployed train-recorder identifiers and a read-only dashboard.

### v1.5.0 — Unattended reliability

Deployed for soak testing in `9d97b3d`. The release tag is pending [validation](RELEASE.md#v150-validation-before-tagging).

- Staged network recovery now separates confirmed connectivity losses from application failures and isolated gateway warnings. Reboot remains opt-in.
- The history timer saves a bounded incident timeline across boots. Doctor, diagnostics and the dashboard report Pi hardware, watchdog evidence and estimated single-stream connectivity with unknown time.
- The remaining work is to review the production soak. Reserve disruptive watchdog and restart-limit tests for accessible test hardware.

Independent offline alerts remain a follow-up. A frozen recorder cannot report its own outage. Select an external observer and notification channel before enabling outbound reporting.

### v1.6.0 — Operator dashboard

Implemented on `develop/v1.6.0` and pending field validation. See the [dashboard preview](OPERATIONS.md#v160-dashboard-preview).

- **Phase 1 completed.** Batched status queries, shared cache, immediate page shell, lighter refresh responses, stale monitoring checks, persistent channel activity, deployment checks, diagnostics archives and automated Chromium coverage.
- **Phase 2 completed.** Configurable site identity and channel labels, software inventory, light and dark themes, system appearance and configurable refresh. Channel states indicate monitoring, quiet periods, recent saves and faults. [SOX buffering tests](HARDWARE.md#v160-activity-indicator-investigation) ruled out file growth as a reliable live indicator.
- **Phase 2.5 completed locally.** Added the [offline simulator](../README.md#dashboard-simulator), synthetic failure and recovery exercises, archive endurance tests, daily summaries, busiest hour, weekday heatmap, recent event filtering, CSV downloads, monitor mode and a favicon.
- **Phase 3 pending.** Staged Pi and simulated history checks passed. Validate the upgrade, real reboot persistence, sustained performance and recording continuity using the [release checklist](RELEASE.md#v160-validation-before-tagging). Keep the dashboard private and read-only.

Full desired-state comparison remains available through `site_config.sh diff`. Consider authenticated proxy examples in a future update.

### v1.7.0 — Recording analytics

Build on the hourly save counts already available in v1.6.0. Investigate a reliable VOX activity signal and capture duration metadata before rclone moves files. Evaluate a small SQLite store with batched writes and configurable retention for channel, time, duration, bytes, peak and RMS levels, clipping and upload outcome. Extend the existing traffic summaries with airtime, utilization and audio quality. Flag short bursts, stuck squelch, unusually quiet or clipped audio, activity changes and prolonged silence for operator review. Leave tuning manual.

### v1.8.0 — Multiple sites and replacement

Aggregate private read-only JSON endpoints into a site list with recorder, stream, sync and last transmission. Integrate independent outage alerts (email, push or existing monitoring). Add backup, export, restore and verify commands with sanitized portable exports, protected secret-bearing backups, dependency inventory, site comparisons and a board replacement checklist with post-restore checks.
