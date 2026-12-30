# Architecture

RailWave Pi is the product name for this project. Installed paths, generated config directories, and systemd unit names still use the existing `train-recorder` identifiers for compatibility with deployed systems.

## Signal Flow

```text
RTL-SDR dongle
  -> RTLSDR-Airband
      -> 160.545 MHz NFM
          -> PulseAudio sink: myfreq1sink
          -> Broadcastify/Icecast mixer output
      -> 161.265 MHz NFM
          -> PulseAudio sink: myfreq2sink

PulseAudio monitor sources
  -> SOX VOX recorder services
      -> temporary MP3s in /mnt/ramdisk
      -> /home/pi/Recordings/YYYY/MM-Mon/DD-Day/*.mp3
      -> rclone move to OneDrive
```

## Why This Architecture

RTLSDR-Airband is excellent at receiving multiple nearby NFM channels from one RTL-SDR and streaming to Broadcastify. Its native MP3 file output was tested on the target Pi with versions 5.1.1 and 5.2.0, but it did not create files reliably in this deployment. The PulseAudio plus SOX recorder path has run reliably for a long time, so the project keeps that as the production architecture and hardens the surrounding scripts and services.

## Runtime Pieces

`install.sh` is a conservative Raspberry Pi installer. It can install prerequisite packages, optionally build RTLSDR-Airband from source, copy project files, seed missing local configs, install systemd units, configure PulseAudio access groups, and set up optional tmpfs mounts. On a fresh install it prepares the host but skips service start prompts until `/etc/train-recorder/site.yaml` exists, so services are not started against placeholder config.

`site_config.sh` manages site-specific generated configuration. It is a small shell wrapper over `site_config.py`, which holds the testable Python implementation for parsing, generation, plan, diff, apply, and doctor dispatch. It requires PyYAML (`python3-yaml` on Debian/Raspberry Pi OS) so `/etc/train-recorder/site.yaml` is always parsed with a real YAML parser. It can run an interactive wizard, generate `rtl_airband.conf`, `system.pa`, `common.env`, `sync.env`, and channel env files from `site.yaml`, show an apply plan, show redacted diffs, reconcile live `vox@...` services, and run the doctor checks. `apply` is the activation step for generated installs: it enables/restarts PulseAudio, RTLSDR-Airband, the configured recorder services, and the train-recorder timers. It also removes stale generated channel env files and disables the sync timer when `rclone_remote` is removed so the live config converges back to local-only mode. The YAML file is the desired state; generated files are artifacts. If `site.yaml` already exists, the wizard uses it as the default source for prompts and preserves sensitive Broadcastify values without printing them. Per-channel RTLSDR-Airband options such as `squelch_snr_threshold`, `squelch_threshold`, `bandwidth`, and `ctcss` live in each `channels` entry and are generated into the matching `rtl_airband.conf` channel block.

`rtl_airband.service` starts RTLSDR-Airband and reads the installed RTL-Airband config. It uses `Restart=on-failure` with a 30 second delay and systemd start-rate limiting, so transient SDR or PulseAudio disruption gets a few recovery attempts without hiding a persistent bad config or missing dongle. It is also `PartOf=pulseaudio.service`, so an explicit PulseAudio restart recycles RTLSDR-Airband.

`pulseaudio.service` starts PulseAudio in system mode. The included `system.pa` creates two null sinks named `myfreq1sink` and `myfreq2sink`; their `.monitor` sources are used by SOX. It uses `Restart=on-failure` with one delayed retry in a 10 minute start-limit window. Recorder appliances should not also run the per-user `pi` PulseAudio service/socket; the installer can mask those user units so SOX and RTLSDR-Airband consistently use the system-mode server.

`vox@.service` is the templated recorder unit. Each instance loads `common.env` and `/etc/train-recorder/%i.env`, then runs `vox_record.sh`. For example, `vox@freq160545.service` records from `myfreq1sink.monitor` and names files with `_160.545`.

`sync.sh` is a small rclone helper for moving completed recordings to a configured remote. It runs as `pi` so it can reuse the existing rclone/OneDrive tokens under `/home/pi/.config/rclone`. It uses a short minimum-age guard before moving files so rclone does not race a just-closed SOX recording.

`train-recorder-health.service` runs `Scripts/health_check.sh` as a one-shot check. The optional timer can run it periodically and write results to the journal. Health checks verify shared services, writable paths, each configured `vox@...` service, each channel's PulseAudio source, per-channel recent-save policy, and recent successful sync runs. The local recent-recording check is disabled by default because rclone normally drains `/home/pi/Recordings` shortly after files are created. Quiet channels can set `HEALTH_CHECK_RECENT_SAVE=false` in their channel env file.

`train-recorder-sync.service` and `train-recorder-sync.timer` provide an optional systemd-native rclone move job.

`train-recorder-cleanup.service` and `train-recorder-cleanup.timer` remove empty local date directories once a day. Empty directory cleanup is kept separate from the 5-minute rclone move job to avoid repeatedly deleting and recreating the current day's folder tree. Cleanup walks deepest-first, so an empty `Year/Month/Day` branch can be removed in one run, and logs a summary count instead of every deleted path.

`status_summary.sh` is a read-only operator report. It summarizes service state, last recording saves, recent sync and cleanup success, pending local MP3s, threshold-aware clipping warnings, and disk usage.

`recording_diagnostics.py` is a read-only sample-quality report. It scans recent local MP3s by channel suffix and uses `soxi`/`sox stat` on a bounded number of newest files to summarize durations, sizes, RMS amplitude, and peak amplitude for volume and VOX tuning. It also summarizes recent journal save events so activity remains visible after rclone moves local files.

`validate_deploy.sh` is a read-only post-deploy validation checklist. It combines git state, core services, timers, doctor, dashboard endpoints, Wi-Fi/network status, operator summary, and recent warning-level logs into one repeatable command.

`doctor.sh` is the read-only install and runtime validation command. The preferred entry point is `site_config.sh doctor`, which delegates to the standalone doctor script. It checks services, timers, configured channel sources, writable paths, ownership, required tools, rclone reachability, legacy services, PCP, raspiBackup hooks, and SOX clipping against configurable thresholds.

`status_json.py` is the machine-readable status collector used by `site_config.sh doctor --json` and the optional dashboard. It reports the same operational surface in JSON so future tools do not need to parse human-readable doctor output. It also summarizes recent recorder save events from the journal so the dashboard can show channel activity even after rclone moves MP3s away.

`status_history.py` records compact rolling snapshots from `status_json.py` to `/var/lib/train-recorder/status-history.json`. The optional `train-recorder-status-history.timer` runs it every 5 minutes so the dashboard can show 24-hour trend summaries without a database. Clipping counts remain a trend metric, while clipping warning samples follow the configured thresholds.

The same timer calls `reliability.update()` before collecting a snapshot. It reads the current boot’s journal and saves up to 512 fixed-label events plus collection state in `/var/lib/train-recorder/incidents.json`. This separate file survives reboots on persistent storage. Its event limit and the stream’s 24-hour calculation window are independent of `STATUS_HISTORY_RETENTION_HOURS`.

`reliability.report()` combines live hardware probes with saved incident and stream data. The Flask dashboard serves the report under `reliability` in `/api/status`. The `/api/history` endpoint serves rolling snapshots. Dashboard requests and doctor reads never advance the journal sample. See [Incident evidence and stream estimates](OPERATIONS.md#incident-evidence-and-stream-estimates).

The dashboard serves its HTML shell without waiting for recorder probes. Concurrent requests share a locked status cache with a ten-second default lifetime. The status collector batches unit properties and relevant journal messages. Dashboard requests can reuse a matching rclone check up to 15 minutes old. Doctor and the scheduled history collector probe rclone directly.

| Read-only endpoint | Data |
| --- | --- |
| `/api/overview` | Dashboard status and summary without the snapshot array. |
| `/api/status` | Full dashboard status including recent snapshots. |
| `/api/history` | Snapshot history and summary. |
| `/api/trends` | Hourly metrics as sum and sample-count pairs, plus per-channel save totals where available. |

The [development simulator](../README.md#dashboard-simulator) is a separate loopback application. Only that process registers the scenario form and its POST handler. The deployed dashboard computes daily summaries, heatmaps and downloads in the browser using the existing overview and trend responses.

The history timer is the only scheduled writer of the [hourly archives](OPERATIONS.md#dashboard-history). Counts use the channel identifier and UTC hour. Each repeated journal scan advances counts only past the latest saved timestamp for that channel and hour. Browsers render timestamps in local time. The overview merges newer observations in memory. The timer validates hourly rows and replaces files atomically. If a clock rollback puts saved hours ahead of the current window, it defers replacing the affected hourly archive until the clock catches up. A corrupt file can leave gaps beyond the remaining journal or snapshot window.

`wifi_check.py` stores the latest probes, last failure and recovery state in `/var/lib/train-recorder/wifi-check.json`. The optional Wi-Fi timer defaults to check-only mode. The recovery decision uses `remedy.loss_count` separately from the general `summary.consecutive_failures` counter. See [Wi-Fi and network check](OPERATIONS.md#wi-fi-and-network-check) for the conditions that permit a reconnect or reboot.

`collect_diagnostics.sh` gathers a sanitized support bundle. It includes doctor output, status JSON, service states, timers, journals, package versions, PulseAudio state, storage usage, recording counts, rclone checks, and redacted copies of RailWave Pi configs.

The recorder, sync, and cleanup services run as `pi:pi`. This keeps PulseAudio access, generated MP3 ownership, and rclone credentials in one user context.

## Configuration

Recorder settings should be generated from `/etc/train-recorder/site.yaml` for new installs. The generated environment files under `/etc/train-recorder` remain readable and can still be edited directly for quick troubleshooting:

```text
site.yaml        Desired site configuration used by `site_config.sh`.
common.env       Shared output, temp, SOX, silence, and channel-list settings.
freq160545.env   First recorder channel settings.
freq161265.env   Second recorder channel settings.
sync.env         Optional rclone settings.
```

The legacy wrapper scripts still provide defaults for the original two channels, but the environment files and `vox@.service` are the preferred path for new installs. Each recorder service loads `common.env` first and its channel-specific env file second, so channel files can override shared values such as `SOX_VOLUME`.

`health_check.sh`, `status_summary.sh`, `validate_deploy.sh`, `doctor.sh`, and `status_json.py` read `VOX_CHANNELS` and then source each channel env file, so they do not need to be regenerated when channels are added or removed.

## Deployed Layout

```text
/opt/train-recorder        Repository-backed application files.
/etc/train-recorder        Local environment files and tunable settings.
/usr/local/etc             Live RTLSDR-Airband config.
/etc/pulse/system.pa       PulseAudio system-mode sink config.
/home/pi/Recordings        Local recording spool before rclone moves files.
/mnt/ramdisk               Temporary SOX output files.
/home/pi/.config/rclone    pi user's OneDrive authentication.
```

## Changing Channels

Use `site_config.sh` for channel add, remove, or frequency changes:

```bash
sudo /opt/train-recorder/Scripts/site_config.sh wizard
sudo /opt/train-recorder/Scripts/site_config.sh generate
sudo /opt/train-recorder/Scripts/site_config.sh plan
sudo /opt/train-recorder/Scripts/site_config.sh diff
sudo /opt/train-recorder/Scripts/site_config.sh apply
sudo /opt/train-recorder/Scripts/site_config.sh doctor
```

The wizard updates `/etc/train-recorder/site.yaml`. `generate` writes a preview under `/tmp/train-recorder-generated`, `plan` shows which `vox@...` services would be enabled or disabled, `diff` shows redacted generated-file differences, and `apply` backs up replaced files before enabling/restarting PulseAudio, RTLSDR-Airband, the configured recorder instances, and train-recorder timers. Finish with `doctor` to validate the running install.

Manual channel changes are still possible, but every layer must agree: PulseAudio null sinks, RTLSDR-Airband channel outputs, `common.env` `VOX_CHANNELS`, channel env files, and enabled `vox@...` units.
