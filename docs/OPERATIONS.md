# Operations

## Logs

RailWave Pi services write to the systemd journal. There are no project-managed flat log files by default.

Useful log commands:

```bash
journalctl -u rtl_airband.service --since today
journalctl -u vox@freq160545.service -u vox@freq161265.service --since today
journalctl -u train-recorder-sync.service --since today
journalctl -u train-recorder-health.service -u train-recorder-cleanup.service --since today
journalctl -u train-recorder-dashboard.service -u train-recorder-wifi-check.service --since today
```

Follow live recorder activity:

```bash
journalctl -u rtl_airband.service -u vox@freq160545.service -u vox@freq161265.service -f
```

Use the status summary for a quick read-only health view before digging through logs:

```bash
sudo /opt/train-recorder/Scripts/status_summary.sh
```

The summary reads recent journal history to report last saves, sync and cleanup success, clipping warnings, pending local MP3s, and disk usage. The lookback windows are controlled by:

```text
CLIPPING_WINDOW_MINUTES=1440
CLIPPING_WARN_COUNT=50
CLIPPING_WARN_MAX_SAMPLES=1000000
JOURNAL_WINDOW_MINUTES=10080
```

Set those in `/etc/train-recorder/common.env` if the default windows or clipping warning thresholds are too short or too noisy for your site. A value of `0` disables the matching clipping threshold. Clipping counts remain visible even when they are below the warning threshold.

## Recording Sample Diagnostics

Use the recording diagnostics report when tuning SOX volume or VOX settings:

```bash
sudo /opt/train-recorder/Scripts/recording_diagnostics.py
sudo /opt/train-recorder/Scripts/recording_diagnostics.py --json
```

The report scans recent local MP3 files under `OUTPUT_ROOT`, grouped by each channel `OUTPUT_SUFFIX`, and runs bounded `soxi`/`sox stat` checks on the newest samples. Because rclone usually moves recordings quickly, it also reads recent recorder journal `Saved ...` events so save counts and byte totals remain visible after local files are gone.

Use the text output for a quick tuning check. Use `--json` when comparing counts, byte totals, durations, RMS amplitude, and peak amplitude over time.

Defaults:

```text
RECORDING_DIAGNOSTICS_LOOKBACK_HOURS=24
RECORDING_DIAGNOSTICS_JOURNAL_HOURS=24
RECORDING_DIAGNOSTICS_MAX_FILES=20
```

When local sample counts are zero but recent saves are nonzero, rclone has already moved the MP3s. That is normal on healthy offload-enabled installs.

## RTLSDR-Airband Squelch Tuning

Quiet channels can false-open auto squelch during noise or interference events. For `161.265`, the current production setting is:

```yaml
channels:
  - name: freq161265
    squelch_snr_threshold: 15
```

The generator also supports optional per-channel `squelch_threshold`, `bandwidth`, and `ctcss` fields. Tune one channel at a time and use `site_config.sh diff` before `apply` so manual live changes do not drift from `/etc/train-recorder/site.yaml`.

## Doctor Check

Run the doctor check when validating an install or investigating a recorder that looks unhealthy:

```bash
sudo /opt/train-recorder/Scripts/site_config.sh doctor
```

The standalone script can also be run directly:

```bash
sudo /opt/train-recorder/Scripts/doctor.sh
```

The doctor command is read-only. It reports `ok`, `warn`, and `fail` lines for common installation and runtime issues:

- core service and timer state
- configured `vox@...` services and PulseAudio monitor sources
- writable recording and temp paths
- root-owned recordings or directories
- PulseAudio system-mode groups and accidental per-user PulseAudio
- required packages and tools
- rclone reachability and recent sync success
- legacy `vox.service`/`vox2.service`
- PCP services that can fill `/var/log` tmpfs
- raspiBackup recorder stop/start hooks
- recent SOX clipping warnings

Warnings do not make the command fail, but any `fail` line exits with status `1`.

For PulseAudio access, `pulse-access` is the required group for the system-mode socket checks. Missing `pulse` group membership is reported as a warning because existing installs can function correctly with `pulse-access` while still differing from the installer's preferred group set.

For automation or dashboard use, emit machine-readable JSON:

```bash
sudo /opt/train-recorder/Scripts/site_config.sh doctor --json
```

## Deploy Validation

After pulling a new commit or changing deployed scripts, run the read-only deploy validator:

```bash
sudo /opt/train-recorder/Scripts/validate_deploy.sh
```

It checks the deployed git commit and worktree, core services, recorder channel services, timers, doctor, dashboard endpoints when enabled, the Wi-Fi/network check, the operator summary, and recent warning-level journal entries. It exits nonzero when required validation fails.

For unattended host recovery planning, see [WATCHDOG.md](WATCHDOG.md). Enable the Raspberry Pi hardware watchdog only after reviewing the rollback path and soaking the current service restart behavior.

## Web Dashboard

The optional dashboard is a read-only Flask app backed by the same status JSON:

```bash
sudo apt install python3-flask
sudo systemctl status train-recorder-dashboard.service
```

By default it listens on port `8080`:

```text
http://<pi-address>:8080/
```

The dashboard exposes `/api/status` for the raw JSON payload. It is designed for trusted LAN use only. Do not expose it directly to the internet without a separate authentication and TLS layer such as a VPN or reverse proxy.

For SSH, password, firewall, and dashboard exposure guidance, see [SECURITY.md](SECURITY.md).

The dashboard includes host, IP, Wi-Fi SSID, service, timer, storage, sync, latest Wi-Fi/network-check status, recent journal save counts, and threshold-aware SOX clipping status. If the dashboard service was already running when scripts were updated, restart it so it loads the latest code:

```bash
sudo systemctl restart train-recorder-dashboard.service
```

### v1.6.0 dashboard preview

[Desktop overview](assets/dashboard-overview.png) · [30-day recording patterns](assets/dashboard-trends.png) · [Dark theme](assets/dashboard-dark.png) · [Mobile overview](assets/dashboard-mobile.png). All use simulated data.

- **Overview** shows the recorder, channel activity, stream, network, sync and recent incidents. Choose 6, 12 or 24 hours of recording activity. Hover, tap or focus a bar group for the logged saves in that hour. Each save represents one completed file. Log rotation, restarts and short journal lookbacks can reduce counts. A zero means a successful probe found no saves for the hour. A missing sample is unknown. The current hour is partial. The journal does not report airtime.
- **Trends** shows 24 hours, 7 days or 30 days of channel saves, temperature, signal, pending uploads, network health, clipping and service activity. Save counts are totals. Other metrics weight each available observation equally. The charts group observations into one, six or 24 hours respectively. An active service sample indicates that systemd reported the service active at collection time. Missing hours cannot establish uptime. Groups without samples are shaded.
- **Diagnostics** shows recent job times, stream coverage, network recovery state, storage, watchdog data, software versions and checks. The channel comparison checks configured names, monitor presence and disabled units. Use `site_config.sh diff` to compare the generated configuration with deployed files.

**Recording patterns** on Trends compares today so far with yesterday and lists daily totals across the available archive, including channels since removed. Dates use the browser’s local time. The archive holds at most 720 hourly bins, so the first and last dates can be partial. An observed hour has at least one channel count. It can contain gaps or partial channel coverage. The busiest hour and weekday heatmap follow the selected period. Each cell averages combined saves for that weekday and hour, ignoring missing observations and including observed zeros. A dash indicates no observations. Scroll the table sideways on narrow screens.

**Hourly CSV** downloads the selected period with UTC hour starts, sample counts, total and per-channel saves, and metric means. Boolean means are fractions from 0 to 1. Absent hours have no row and unavailable values are blank. **Events CSV** on Overview downloads the matching entries from the latest 20 incidents. Choose a category to narrow the list. Both exports run in the browser.

**Enter monitor mode** in display preferences hides navigation and requests fullscreen for the current view. Press Escape or use **Exit monitor mode** to return. The compact view works even if the browser blocks fullscreen. Choose an automatic refresh interval before leaving a monitor unattended.

Use the sliders button next to Refresh to choose Light, Dark or Follow system (default). Refresh choices are 15 seconds, 30 seconds (default), one minute, five minutes and manual. Preferences are saved in local browser storage when available. Hidden tabs pause automatic polling. Manual mode still loads the page and retrieves trends on opening that tab. Use Refresh to request an update. A cached response can be reused for ten seconds.

A failed request marks the last response stale. A view older than 15 minutes also warns, even in manual mode. If the network or history sample is stale, inspect its timer and recent service logs. A stale dashboard alone cannot establish that the recorder stopped.

| Channel state | What the operator can infer |
| --- | --- |
| Monitoring | Recorder service is active and its PulseAudio source is present. |
| Just saved | A completed save appeared within 60 seconds of the sample. |
| Quiet | All 24 displayed hourly bins contain zero saves. Check sample coverage before assuming radio silence. |
| Clipping | The channel crossed a configured clipping warning threshold. |
| Check audio | The recorder is active but its monitor source is missing. |
| Offline | The service did not report an active state. |

SOX can keep an empty MP3 open while waiting and buffer writes during reception. These states do not establish live transmission start or duration.

### Site identity and versions

The heading uses `DASHBOARD_SITE_NAME` from the dashboard service environment, then generated `site.name`, then the hostname. Optional `site.location` and `site.description` appear below the title. These are visible to LAN clients. The service never needs access to the secret-bearing YAML.

Diagnostics reports RailWave Pi, OS, kernel, Python, Flask, available Debian package versions and the RTLSDR-Airband startup banner. Git branch and commit are available in a Git checkout. A copied install or missing startup log can leave fields unknown. Version probes are cached for the dashboard process lifetime. Restart the dashboard after software upgrades.

### Channel layout and display names

On desktop, one channel fills the available channel area, two or three share one row, and four form a two-by-two grid. At widths of 700 pixels and below, cards stack vertically.

To label a channel, add `display_name` to its existing entry in `/etc/train-recorder/site.yaml`. Keep the other settings in place. For example, the start of an entry might look like this.

```yaml
channels:
  - name: freq160545
    display_name: "ONR Dispatcher"
    frequency_mhz: 160.545
```

The wizard also supports this field. Quote labels in YAML to keep values like `ON` as text. Omit the field or leave it blank to use numbered cards and frequency labels. The display name appears in dashboard data and diagnostics, so keep it public-safe. It leaves service identifiers, audio routing, stream selection and recording filenames unchanged.

Follow the [site configuration workflow](INSTALL.md) to generate, plan, diff and apply, then run doctor. Schedule the apply step for a maintenance window because it restarts recorder services. The dashboard reads the generated channel settings on its next uncached refresh.

## Dashboard History

The optional dashboard history timer records compact status snapshots for a rolling local view:

```bash
sudo systemctl enable --now train-recorder-status-history.timer
```

The history file is:

```text
/var/lib/train-recorder/status-history.json
```

The dashboard reads this file to show sample freshness, operational warning trends, Wi-Fi failures, pending-recording peaks, and clipping trends. Clipping is displayed separately from operational warnings so a known audio-level tuning issue does not hide current service health. Clipping samples are counted as a trend, while the warning color follows `CLIPPING_WARN_COUNT` and `CLIPPING_WARN_MAX_SAMPLES`. The history file is intentionally small JSON, not a database. The default retention window is 24 hours and can be changed with:

```text
STATUS_HISTORY_RETENTION_HOURS=24
```

The history timer maintains two additional archives in `/var/lib/train-recorder`, each covering up to 720 hours independently of snapshot retention.

| File | Contents |
| --- | --- |
| `hourly-history.json` | Completed hours of sample counts and sums. The current partial hour comes from recent snapshots. |
| `recording-hours.json` | Per-channel counts and the newest observed save timestamp in each hour. No recording filenames or audio. |

The timer merges newly observed saves without counting the same journal window twice. A reboot preserves checkpointed counts on persistent storage. A sudden power loss before the next five-minute run can lose unsampled events. A clock rollback or reusing a channel identifier for a different frequency can affect counts. The overview combines the archive with current journal events. Latest filenames and last saves depend on retained journal entries.

Trends loads `/api/trends` on opening and refreshes every five minutes while visible with automatic refresh enabled. It uses the timer archives, so counts may trail the overview until the next run. Existing snapshots supply backlog and check history. Hardware and service readings start with the updated collector.

Inspect the history directly:

```bash
sudo /opt/train-recorder/Scripts/status_history.py --json --no-write
```

## Wi-Fi and Network Check

For a read-only probe, run the following command. It skips all recovery actions and leaves the stored counters, reboot latch and last failure unchanged.

```bash
sudo /opt/train-recorder/Scripts/wifi_check.py --json --no-write-state
```

For ongoing monitoring, enable the five-minute timer. It saves results to `/var/lib/train-recorder/wifi-check.json`. A normal manual run also updates this file, even with `--json`. The most recent `last_failure` remains visible after recovery. Use `overall` and `generated_at` to assess current health.

```bash
sudo systemctl enable --now train-recorder-wifi-check.timer
```

The timer defaults to check-only mode. Set `WIFI_CHECK_REMEDY=true` in `/etc/train-recorder/common.env` to enable recovery. A manual `sudo /opt/train-recorder/Scripts/wifi_check.py --remedy` also enables it for that run. Either can interrupt remote access.

### Recovery decisions

An enabled but inactive dashboard fails its application check. A disabled, inactive dashboard is optional. The checker retries a failed DNS lookup once. A successful check of a configured rclone remote rules out network recovery, even if another check fails. Otherwise the following rules apply.

| Observation | Result in remedy mode |
|---|---|
| The default gateway exists but only its ping fails | Report `warn` and exit successfully. Check whether the router accepts ICMP. |
| Only DNS, the active dashboard API or rclone fails | Report the failed check. Leave Wi-Fi alone. |
| No assigned IP address or no default gateway | Count a confirmed loss and consider recovery. |
| Gateway ping and both DNS attempts fail | Count a confirmed loss and consider recovery. |

Each eligible run tries one step. The first uses `wpa_cli reconnect` when available. The next step, or the fallback when `wpa_cli` is missing, uses the first active provider in order — NetworkManager to connect `wlan0`, dhcpcd to renew its configuration, or a wpa_supplicant restart. After an action the checker waits three seconds and repeats the probes. Recovery stages have a ten-minute cooldown.

Reboot is disabled by default. Even with `WIFI_CHECK_ALLOW_REBOOT=true`, a later eligible run must see continued loss after both stages and the cooldown. The threshold `WIFI_CHECK_REBOOT_FAILURE_THRESHOLD` defaults to three consecutive confirmed losses, tracked by `remedy.loss_count`. Three failed timer runs alone do not authorize a reboot. The checker must save the latch before requesting a reboot. A fully successful check clears it.

## Incident evidence and stream estimates

The [history timer](#dashboard-history) samples the current boot’s journal every five minutes and atomically replaces `/var/lib/train-recorder/incidents.json`. It keeps up to 512 events across boots. Changing snapshot retention does not change this limit. The dashboard and JSON report show up to 20 recent events. Text doctor shows five. Dashboard timestamps use browser local time and doctor uses UTC.

### Investigating an outage

1. Run `sudo /opt/train-recorder/Scripts/site_config.sh doctor`. Compare boot time with the last incident. A boot marker records a restart but cannot establish the cause. A power cut can erase events since the last sample.
2. Compare current and since-boot undervoltage and throttling flags. Check temperature, signal, memory, swap, storage errors and USB events. An unavailable probe means unknown. The [watchdog fields](WATCHDOG.md#reading-watchdog-evidence) help verify host protection.
3. Check `reliability.stream.as_of` in `site_config.sh doctor --json` or the dashboard’s `/api/status`. If missing or stale, inspect the collector before diagnosing the feed.

```bash
systemctl list-timers --all train-recorder-status-history.timer
journalctl -u train-recorder-status-history.service -n 30 --no-pager
```

For one Broadcastify stream, RTLSDR-Airband journal messages indicate connection changes and retries. They cannot verify what listeners heard. The estimate covers the 24 hours ending at `as_of`. Compare these fields together.

| Field | Meaning |
|---|---|
| `state` | Last observed state. It becomes `unknown` after a boot change or when the sample is over 15 minutes old or in the future. |
| `downtime_s_24h` | Seconds observed disconnected. |
| `unknown_s_24h` | Seconds without an established state, including time before the first observation and gaps after a restart. |
| `availability_pct_observed` | Connected time divided by observed time. JSON returns `null` if the whole window is unknown. |

For example, 100% availability with 23 hours unknown means just one hour of observed connectivity. Retained events and available journal entries limit the estimates. A truncated journal sample or collection gap over 15 minutes can leave the state unknown until another stream event.

## Diagnostics Bundle

For support or deeper troubleshooting, collect a sanitized diagnostics bundle:

```bash
sudo /opt/train-recorder/Scripts/collect_diagnostics.sh
```

The script writes a timestamped `.tar.gz` under `/tmp` by default. It includes the saved incident record at `configs/incidents.json`, both hourly archives when present, doctor output, status JSON, service states, timers, recent journals, package versions, PulseAudio sinks/sources, disk and log usage, recording counts and permissions, rclone reachability checks, and redacted copies of RailWave Pi configs.

Known sensitive fields such as Broadcastify passwords, mountpoints, rclone tokens, and generic token/secret values are redacted from copied configs. Still review the bundle before sharing it publicly.

Useful overrides:

```bash
SINCE="6 hours ago" sudo /opt/train-recorder/Scripts/collect_diagnostics.sh
OUT_DIR=/home/pi sudo /opt/train-recorder/Scripts/collect_diagnostics.sh
```

## Journal Retention

Long-running Raspberry Pi installs should cap journal size so logs cannot slowly fill the SD card. This is handled by systemd-journald, not by logrotate.

Check current journal disk usage:

```bash
journalctl --disk-usage
```

Create a local journald override:

```bash
sudo mkdir -p /etc/systemd/journald.conf.d
sudo nano /etc/systemd/journald.conf.d/train-recorder.conf
```

Recommended starting point for a small Raspberry Pi SD card:

```ini
[Journal]
SystemMaxUse=200M
SystemKeepFree=1G
MaxRetentionSec=30day
Compress=yes
```

Apply the change:

```bash
sudo systemctl restart systemd-journald
journalctl --disk-usage
```

For very small cards, lower `SystemMaxUse` to `100M`. For troubleshooting-heavy sites, raise it to `500M` or remove `MaxRetentionSec` and rely on size limits only.

## Log tmpfs and PCP

Some Raspberry Pi installs mount `/var/log` as tmpfs to reduce SD card wear:

```fstab
tmpfs /var/log tmpfs defaults,noatime,nosuid,size=64m 0 0
```

This is a good fit for a recorder appliance, but it makes log volume more important because `/var/log` has a fixed RAM-backed size. Check it during soak tests:

```bash
df -h /var/log
sudo du -h --max-depth=2 /var/log | sort -h | tail -40
journalctl --disk-usage
```

If `/var/log` is full, first find the large writers before increasing the tmpfs size. On Raspberry Pi OS images that include Performance Co-Pilot, PCP can create large archives under:

```text
/var/log/pcp
```

PCP is not required for RailWave Pi. Unless you intentionally use PCP metrics, disable it and remove its tmpfs logs:

```bash
sudo systemctl disable --now pmcd pmlogger pmie pmproxy
sudo rm -rf /var/log/pcp
sudo systemctl restart systemd-journald
sudo systemctl restart rsyslog
df -h /var/log
```

After cleanup, confirm the recorder stack stayed active:

```bash
systemctl is-active rtl_airband.service pulseaudio.service vox@freq160545.service vox@freq161265.service
sudo /opt/train-recorder/Scripts/status_summary.sh
```

If `/var/log` still fills after PCP is disabled, inspect the largest files and tune the service that owns them. Increase the tmpfs size only after confirming the growth is expected.

## One-Time Cleanup

If the journal is already too large, vacuum it after setting a policy:

```bash
sudo journalctl --vacuum-time=30d
sudo journalctl --vacuum-size=200M
journalctl --disk-usage
```

Vacuuming removes old journal entries only. It does not affect recordings, rclone state, or service configuration.

## Recording Retention

The local recording spool is usually short-lived because `train-recorder-sync.timer` runs rclone every 5 minutes and moves completed MP3 files to the configured remote. The local cleanup timer removes empty date directories once a day.

Completed recordings are stored under `OUTPUT_ROOT` in a dated tree. A sanitized example:

```text
/home/pi/Recordings/
`-- 2026/
    `-- 06-Jun/
        |-- 06-Sat/
        |   |-- 2026-06-06_08-15-30_160.545.mp3
        |   |-- 2026-06-06_10-42-18_160.545.mp3
        |   `-- 2026-06-06_14-05-09_161.265.mp3
        `-- 07-Sun/
            |-- 2026-06-07_09-12-44_160.545.mp3
            `-- 2026-06-07_11-33-02_160.545.mp3
```

The filename format is:

```text
YYYY-MM-DD_HH-MM-SS_<output_suffix>.mp3
```

`output_suffix` comes from the channel env file or `site.yaml`; the example channels use `_160.545` and `_161.265`. rclone preserves the same relative directory structure at the destination.

Recording retention should normally be managed at the destination, for example in OneDrive or another rclone remote. Avoid deleting local files by age on the Pi unless you have intentionally disabled rclone offload or are using the Pi as the long-term archive.

If the Pi is the long-term archive, define a separate retention policy before enabling deletion. At minimum, decide:

- how many days or months of MP3 files to keep locally
- whether retention applies to all channels or only high-volume channels
- whether files must be confirmed on the remote before local deletion
- how much free space must remain on the SD card

Do not add `--delete-empty-src-dirs` to the frequent rclone move job. The daily cleanup service already handles empty directories with less churn.

## rclone Token Maintenance

rclone stores OneDrive OAuth tokens in the `pi` user's config file:

```text
/home/pi/.config/rclone/rclone.conf
```

rclone normally refreshes OneDrive access automatically while using the remote. The config file timestamp may change during normal operation because rclone writes refreshed token data back to that file.

If sync starts failing with authentication or expired-token errors, first confirm the failure is really from rclone:

```bash
journalctl -u train-recorder-sync.service --since today
sudo -u pi rclone lsd onedrive:
```

If the remote cannot authenticate, reconnect it as the `pi` user:

```bash
sudo -u pi rclone config reconnect onedrive:
```

On a headless Pi, answer no when asked to use a web browser on the Pi. When prompted, run the authorize command on a Windows, Ubuntu, or other desktop machine with a browser:

```bash
rclone authorize "onedrive"
```

Log in to Microsoft, copy the returned token, and paste it back into the Pi's `config_token>` prompt.

After reconnecting, test the remote and service:

```bash
sudo -u pi rclone lsd onedrive:
sudo systemctl start train-recorder-sync.service
journalctl -u train-recorder-sync.service --since "5 minutes ago"
```

Avoid `sudo rclone config reconnect ...` unless the sync service has intentionally been changed to run as root. A root-owned rclone token will not help `train-recorder-sync.service` when that service runs as `pi`.
