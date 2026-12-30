"use strict";
const $ = (id) => document.getElementById(id);
const colors = ["var(--channel1)", "var(--channel2)", "var(--channel3)", "var(--channel4)"];
const color = (index) => colors[index % colors.length];
const pages = { overview: "Recorder overview", trends: "Trends", diagnostics: "Diagnostics" };
const statuses = { ok: "Healthy", warn: "Warning", fail: "Failure" };
const date = (iso) => (iso ? new Date(iso).toLocaleString() : "Unknown");
const unit = (value, suffix = "") => (value == null ? "Unknown" : value + suffix);
const flag = (value) => (value == null ? "Unknown" : value ? "Yes" : "No");
function channelLabel(c) {
  const frequency = c.frequency_mhz ? c.frequency_mhz + " MHz" : c.name;
  return c.display_name ? c.display_name + " · " + frequency : frequency;
}
let current,
  hours,
  loadingTrends = false;

function duration(s) {
  if (s == null) return "Unknown";
  const m = Math.floor(s / 60),
    h = Math.floor(m / 60),
    d = Math.floor(h / 24);
  if (d) return d + "d " + (h % 24) + "h";
  if (h) return h + "h " + (m % 60) + "m";
  return m ? m + "m" : s + "s";
}
const ago = (s) => (s == null ? "Unknown" : duration(s) + " ago");
function bytes(n) {
  if (n == null) return "Unknown";
  const i = Math.max(0, Math.min(4, Math.floor(Math.log2(n || 1) / 10)));
  return +(n / 1024 ** i).toFixed(1) + " " + ["B", "KB", "MB", "GB", "TB"][i];
}

// Service names, log text and SSIDs are untrusted. Keep all data out of HTML.
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function row(label, value, state) {
  const node = el("div", null, "row");
  node.append(el("span", label), state ? el("span", value, "status " + state) : el("b", value ?? "Unknown"));
  return node;
}
function panel(title, rows) {
  const node = el("article");
  node.append(el("h2", title), ...rows);
  return node;
}
const paths = {
  uptime: "M12 8v5l3 2 M21 12a9 9 0 1 1-9-9 9 9 0 0 1 9 9",
  radio: "M8 8q-4 4 0 8 M16 8q4 4 0 8 M5 5q-7 7 0 14 M19 5q7 7 0 14 M14 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0",
  network: "M2 8q10-9 20 0 M5 12q7-7 14 0 M8 16q4-4 8 0 M12 20h.1",
  sync: "M3 10a9 9 0 0 1 15-4l3 3 M21 4v5h-5 M21 14a9 9 0 0 1-15 4l-3-3 M3 20v-5h5",
};
function metric(icon, title, value, note) {
  const node = el("article", null, "metric"),
    body = el("div");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  for (const [k, v] of Object.entries({
    d: paths[icon],
    stroke: "currentColor",
    fill: "none",
    "stroke-width": 1.9,
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
  }))
    path.setAttribute(k, v);
  svg.append(path);
  body.append(el("small", title), el("strong", value), el("small", note));
  node.append(svg, body);
  return node;
}
function channel(c, i) {
  const node = el("article", null, "channel"),
    head = el("div", null, "heading");
  node.style.setProperty("--series", color(i));
  const name = el("h3", c.frequency_mhz || c.name);
  if (c.frequency_mhz) name.append(el("small", " MHz"));
  const recent = c.last_save?.age_seconds;
  let state = "Monitoring",
    level = "ok";
  if (!c.service?.ok) {
    state = "Offline";
    level = "fail";
  } else if (!c.pulse_source_exists) {
    state = "Check audio";
    level = "fail";
  } else if (c.clipping?.ok === false) {
    state = "Clipping";
    level = "warn";
  } else if (recent != null && recent < 60) state = "Just saved";
  else if (c.recent_recordings?.hourly_saves?.length && c.recent_recordings.hourly_saves.every((n) => n === 0)) {
    state = "Quiet";
    level = "";
  }
  const label = c.display_name || "Channel " + String(i + 1).padStart(2, "0");
  head.append(el("div", label, c.display_name ? "channel-name" : "label"), el("span", state, "pill " + level));
  const stats = el("div", null, "stats");
  const saves = c.recent_recordings?.hourly_saves;
  const count = saves?.some(Number.isFinite) ? saves.reduce((sum, n) => sum + n, 0) : null;
  for (const [k, v] of [
    ["Saves logged", unit(count)],
    ["Last save", ago(c.last_save?.age_seconds)],
  ]) {
    const item = el("div");
    item.append(el("small", k), el("strong", v));
    stats.append(item);
  }
  const clip = c.clipping || {};
  node.append(
    head,
    name,
    stats,
    row("Clipping", unit(clip.count, " events"), clip.ok == null ? "" : clip.ok ? "ok" : "warn"),
  );
  return node;
}

// Points are aligned by time. A null value means no sample, never a zero.
function chart(series, points, suffix = "") {
  const container = el("div"),
    legend = el("div", null, "legend");
  series.forEach((name, i) => {
    const item = el("span"),
      swatch = el("i");
    swatch.style.background = color(i);
    item.append(swatch, name);
    legend.append(item);
  });
  container.append(legend);
  const values = points.flatMap((p) => p.values).filter(Number.isFinite);
  if (!values.length) {
    container.append(el("p", "No samples in this period."));
    return container;
  }
  const min = Math.min(...values);
  const low = min < 0 ? Math.floor((min - 1) / 4) * 4 : 0;
  const high = suffix === "%" ? 100 : Math.max(0, Math.ceil(Math.max(...values) / 4) * 4, low === 0 ? 4 : 0);
  const plot = el("div", null, "plot"),
    axis = el("div", null, "axis"),
    bars = el("div", null, "bars");
  const tip = el("div", null, "tip");
  tip.hidden = true;
  for (let i = 0; i <= 4; i++) axis.append(el("span", high - (i * (high - low)) / 4));
  points.forEach((p, index) => {
    const group = el("div", null, "group");
    group.tabIndex = 0;
    const text = [
      p.label,
      ...p.values.map((v, j) => series[j] + ": " + (v == null ? "No sample" : +v.toFixed(1) + suffix)),
    ].join("\n");
    group.setAttribute("aria-label", text);
    group.setAttribute("role", "img");
    p.values.forEach((v, j) => {
      const bar = el("i");
      bar.style.background = color(j);
      if (v != null) bar.style.height = ((v - low) * 100) / (high - low) + "%";
      group.append(bar);
    });
    if (p.values.every((v) => v == null)) group.classList.add("missing");
    const step = Math.ceil(points.length / 4);
    if ((index % step === 0 && points.length - index > step * 0.8) || index === points.length - 1)
      group.append(el("span", p.tick, "tick"));
    const show = () => {
      tip.textContent = text;
      tip.hidden = false;
      tip.style.left =
        Math.max(
          0,
          Math.min(
            plot.clientWidth - tip.offsetWidth,
            group.getBoundingClientRect().left - plot.getBoundingClientRect().left - tip.offsetWidth / 2,
          ),
        ) + "px";
    };
    group.onfocus = group.onmouseenter = show;
    group.onblur = group.onmouseleave = () => {
      tip.hidden = true;
    };
    group.onclick = () => {
      group.focus();
      show();
    };
    group.onkeydown = (e) => {
      if (e.key === "Escape") tip.hidden = true;
    };
    bars.append(group);
  });
  plot.append(axis, bars, tip);
  container.append(plot);
  return container;
}
const clock = (t) => t.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
function activity() {
  if (!current) return;
  const channels = current.channels,
    count = +$("period").value;
  const end = channels[0]?.recent_recordings?.hourly_end_epoch;
  const points = Array.from({ length: count }, (_, i) => {
    const t = new Date((end - (count - i) * 3600) * 1000);
    return {
      tick: clock(t),
      label: clock(t) + " – " + clock(new Date(+t + 3600000)),
      values: channels.map((c) => c.recent_recordings?.hourly_saves?.[24 - count + i] ?? null),
    };
  });
  const focus = [...$("activity").querySelectorAll(".group")].indexOf(document.activeElement);
  $("activity").replaceChildren(
    chart(channels.map(channelLabel), points),
    el("small", "Hourly saves · current hour in progress. Shading marks missing data."),
  );
  if (focus >= 0) $("activity").querySelectorAll(".group")[focus]?.focus({ preventScroll: true });
}
function diagnostics(d, h, s, net) {
  const rows = (items) => Object.entries(items).map(([k, v]) => row(k, v));
  const clip = (c) => (c ? c.count + " events · " + c.max_samples + " peak samples" : "Unknown");
  const services = [
    ...d.services,
    d.runtime.dashboard?.service,
    ...d.timers,
    ...d.channels.map((c) => c.service),
  ].filter(Boolean);
  const configuration = d.channels.map((c) => {
    const notes = [];
    if (!c.configured_name) notes.push("Channel name unavailable");
    else if (c.configured_name !== c.name) notes.push("Name mismatch");
    if (!c.pulse_source_exists) notes.push("Monitor missing");
    if (c.service?.enabled === "disabled") notes.push("Service disabled");
    return row(c.name, notes.join(" · ") || "Matches runtime", notes.length ? "warn" : "ok");
  });
  const pending = d.storage.pending_recordings,
    summary = d.history?.summary || {};
  $("details").replaceChildren(
    panel(
      "Services & timers",
      services.map((v) =>
        row(v.name, v.active + " / " + v.enabled, v.ok ? "ok" : v.enabled === "disabled" ? "" : "fail"),
      ),
    ),
    panel(
      "Network",
      rows({
        Host: d.host,
        "IP addresses": d.network.ip_addresses.join(", ") || "None",
        "Wi-Fi": d.network.wifi_ssid || "Unknown",
        Signal: unit(h.signal_dbm, " dBm"),
        "Last probe": date(net.generated_at),
        "Remote checked": date(d.rclone.as_of || (d.rclone.configured ? d.generated_at : null)),
        "Last failure": date(net.last_failure?.generated_at),
        "Failure details": net.last_failure?.summary || "None recorded",
        "Confirmed losses": net.remedy?.loss_count,
        "Recovery stage": net.remedy?.stage,
        Remote: d.rclone.configured ? (d.rclone.reachable ? "Reachable" : "Unreachable") : "Local only",
      }),
    ),
    panel(
      "Broadcastify · 24 hours",
      rows({
        "Last observed": s.state,
        "As of": date(s.as_of),
        "Last connected": date(s.last_connected),
        "Last loss": date(s.last_loss),
        Retries: s.retries_24h,
        "Observed availability": unit(s.availability_pct_observed, "%"),
        Disconnected: duration(s.downtime_s_24h),
        "Unknown time": duration(s.unknown_s_24h),
      }),
    ),
    panel(
      "Hardware",
      rows({
        Board: h.model,
        Revision: h.revision,
        Boot: date(h.boot_time),
        CPU: unit(h.temperature_c, " °C"),
        "RAM used": unit(h.mem_used_mib) + " / " + unit(h.mem_total_mib, " MiB"),
        "Swap used": unit(h.swap_used_mib) + " / " + unit(h.swap_total_mib, " MiB"),
        "Undervoltage · now / since boot": flag(h.undervoltage) + " / " + flag(h.undervoltage_since_boot),
        "Throttled · now / since boot": flag(h.throttled) + " / " + flag(h.throttled_since_boot),
        Watchdog: h.watchdog_state,
        "Configured / actual": unit(h.watchdog_config) + " / " + unit(h.watchdog_timeout_s, " s"),
        "Watchdog boot status": h.watchdog_bootstatus,
        "Storage errors · 24h": h.storage_errors_24h,
        "USB events · 24h": h.usb_events_24h,
      }),
    ),
    panel("Storage & jobs", [
      ...d.storage.filesystems.map((f) =>
        row(f.path, f.exists ? f.used_percent + "% used · " + bytes(f.free_bytes) + " free" : "Missing"),
      ),
      row("Pending MP3s", pending.count + " · " + bytes(pending.total_bytes)),
      ...Object.entries(d.events).map(([name, v]) => row("Last " + name, ago(v?.age_seconds))),
    ]),
    panel("Audio", [
      row("Pulse sources", d.pulse.sources.length),
      row("Clipping", clip(d.clipping)),
      ...d.channels.flatMap((c) => [
        row(channelLabel(c), c.pulse_monitor || "Missing", c.pulse_source_exists ? "ok" : "fail"),
        row("Clipping", clip(c.clipping)),
        row(
          "Logged saves · " + unit(c.recent_recordings?.window_minutes, " min"),
          unit(c.recent_recordings?.count) + " · " + bytes(c.recent_recordings?.total_bytes),
        ),
      ]),
    ]),
    panel(
      "History",
      rows({
        "Latest sample": date(summary.latest_generated_at),
        Snapshots: summary.snapshots,
        "Operational failures": summary.operational_failure_snapshots,
        "Operational warnings": summary.operational_warning_snapshots,
        "Network failures": summary.wifi_failure_snapshots,
        "Clipping warnings": summary.clipping_warning_snapshots,
        "Peak backlog": summary.max_pending_recordings,
      }),
    ),
    panel("Software", rows(d.software || {})),
    panel("Channel configuration", [
      ...configuration,
      el(
        "p",
        "Checks channel names, monitor presence and disabled recorder units. Use site_config.sh diff for a full comparison.",
      ),
    ]),
    panel(
      "Checks",
      d.checks.map((c) => row(c.name, c.message, c.ok ? "ok" : c.level)),
    ),
  );
}
function render(d) {
  current = d;
  if (hours && !$("trends").hidden) renderTrends();
  const { hardware: h = {}, stream: s = {}, incidents = [] } = d.reliability || {};
  const net = d.network.latest_check,
    pending = d.storage.pending_recordings;
  $("host").textContent = d.site || d.host;
  $("identity").textContent = [d.identity?.location, d.identity?.description].filter(Boolean).join(" · ");
  $("generated").textContent = "Updated " + clock(new Date(d.generated_at));
  $("overall").textContent = statuses[d.overall] || "Unknown";
  $("overall").className = "pill " + d.overall;
  $("issues").replaceChildren(
    ...d.checks.filter((c) => !c.ok).map((c) => el("div", c.name + " · " + c.message, "notice " + c.level)),
  );
  $("metrics").replaceChildren(
    metric("uptime", "Uptime", duration(d.runtime.uptime_seconds), "Since last boot"),
    metric(
      "radio",
      "Broadcastify",
      s.state ? s.state[0].toUpperCase() + s.state.slice(1) : "Unknown",
      s.availability_pct_observed == null
        ? "No observed time"
        : unit(s.availability_pct_observed, "%") + " of " + duration(86400 - (s.unknown_s_24h ?? 0)) + " observed",
    ),
    metric(
      "network",
      "Network",
      net.stale || Date.parse(d.generated_at) - Date.parse(net.generated_at) > 900000
        ? "Stale"
        : statuses[net.overall] || "Unchecked",
      h.signal_dbm == null ? d.network.wifi_ssid || "No signal data" : h.signal_dbm + " dBm · Wi-Fi",
    ),
    metric(
      "sync",
      "Last sync",
      d.rclone.configured ? ago(d.events.sync?.age_seconds) : "Local only",
      pending.count + " MP3s pending",
    ),
  );
  $("channels").dataset.count = d.channels.length;
  $("channels").replaceChildren(...d.channels.map(channel));
  if (!d.channels.length) $("channels").append(el("p", "No channels configured."));
  activity();
  $("recordings").replaceChildren(
    ...d.channels.map((c) => row(channelLabel(c), c.recent_recordings?.latest?.name || "No saves logged")),
  );
  const hardware = [
    row("CPU temperature", unit(h.temperature_c, " °C")),
    row("RAM used", unit(h.mem_used_mib) + " / " + unit(h.mem_total_mib, " MiB")),
    row("Watchdog", h.watchdog_state || "Unknown", h.watchdog_state === "active" ? "ok" : ""),
  ];
  $("health").replaceChildren(
    ...d.services.map((v) =>
      row(v.name.replace(".service", ""), v.active, v.ok ? "ok" : v.enabled === "disabled" ? "" : "fail"),
    ),
    row(
      "Cloud storage",
      d.rclone.configured ? (d.rclone.reachable ? "Reachable" : "Unreachable") : "Local only",
      d.rclone.configured ? (d.rclone.reachable ? "ok" : "fail") : "",
    ),
    ...hardware,
  );
  renderEvents(incidents);
  diagnostics(d, h, s, net);
}
function category(label) {
  if (/network|wi-fi/i.test(label)) return "Network";
  if (/stream|broadcastify|icecast/i.test(label)) return "Stream";
  if (/recorder|pulse|sdr/i.test(label)) return "Recording";
  if (/storage|sync|onedrive/i.test(label)) return "Storage";
  if (/voltage|usb|throttl|temperature/i.test(label)) return "Hardware";
  return "System";
}
function renderEvents(events) {
  const filter = $("filter").value;
  const incidents = events.filter((i) => !filter || category(i.event) === filter);
  $("export-events").disabled = !incidents.length;
  $("export-events").onclick = () =>
    download("events", [["Time", "Category", "Event"], ...incidents.map((i) => [i.time, category(i.event), i.event])]);
  const scroll = $("events").scrollTop;
  $("events").replaceChildren(
    ...incidents.map((i) => {
      const event = el("div", null, "event"),
        body = el("div", i.event);
      if (/fail|disconnected|fault|warning|under|error|retry|throttled/i.test(i.event))
        event.classList.add("attention");
      body.append(el("small", date(i.time)));
      event.append(body);
      return event;
    }),
  );
  if (!incidents.length) $("events").append(el("p", filter ? "No matching recent events." : "No incidents recorded."));
  $("events").scrollTop = scroll;
}
$("filter").onchange = () => renderEvents(current?.reliability?.incidents || []);

function renderTrends() {
  if (!hours) return;
  const range = +$("range").value,
    step = range === 24 ? 1 : range === 168 ? 6 : 24;
  const end = Math.floor((Date.parse(current?.generated_at) || Date.now()) / 3600000) + 1;
  const rows = hours.filter((r) => r.epoch / 3600 >= end - range && r.epoch / 3600 < end);
  patterns(rows, end);
  const buckets = Array.from({ length: range / step }, (_, i) => {
    const start = end - range + i * step,
      t = new Date(start * 3600000);
    return {
      label: t.toLocaleString(),
      tick: step === 1 ? clock(t) : t.toLocaleDateString([], { day: "numeric", month: "short" }),
      rows: rows.filter((r) => r.epoch / 3600 >= start && r.epoch / 3600 < start + step),
    };
  });
  const samples = rows.reduce((sum, r) => sum + r.samples, 0);
  $("coverage").textContent = samples
    ? samples +
      " samples across " +
      rows.filter((r) => r.samples > 0).length +
      " of " +
      range +
      " hours · " +
      step +
      "h groups · Shading marks missing samples."
    : "No history yet. Check the status history timer.";
  const channels = current?.channels || [];
  const activityPanel = panel("Recordings by channel", [
    chart(
      channels.map(channelLabel),
      buckets.map((b) => ({
        ...b,
        values: channels.map((c) => {
          const counts = b.rows.map((r) => r.saves?.[c.name]).filter(Number.isFinite);
          return counts.length ? counts.reduce((sum, n) => sum + n, 0) : null;
        }),
      })),
    ),
    el("small", "Totals include logged saves only. Gaps can reduce counts."),
  ]);
  const metrics = [
    ["CPU temperature", "temperature_c", " °C"],
    ["Wi-Fi signal", "signal_dbm", " dBm"],
    ["Pending recordings", "pending_recordings", " MP3s"],
    ["Network · healthy samples", "network_ok", "%"],
    ["Clipping · samples below thresholds", "clipping_ok", "%"],
  ];
  const names = new Set(rows.flatMap((r) => Object.keys(r.metrics).filter((k) => k.endsWith(".service"))));
  for (const name of names) {
    const channel = current?.channels.find((c) => c.service?.name === name);
    const title = channel?.display_name ? channelLabel(channel) : name.replace(".service", "");
    metrics.push([title + " · active samples", name, "%"]);
  }
  $("charts").replaceChildren(
    activityPanel,
    ...metrics.map(([title, key, suffix]) => {
      function mean(records) {
        let sum = 0,
          n = 0;
        for (const r of records) {
          const pair = r.metrics[key];
          if (pair) {
            sum += pair[0];
            n += pair[1];
          }
        }
        return n ? (sum / n) * (suffix === "%" ? 100 : 1) : null;
      }
      const avg = mean(rows);
      return panel(title, [
        chart(
          [avg == null ? "No reading" : "Mean " + +avg.toFixed(1) + suffix],
          buckets.map((b) => ({ ...b, values: [mean(b.rows)] })),
          suffix,
        ),
      ]);
    }),
  );
}

async function getJSON(path) {
  const response = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout(45000) });
  if (!response.ok) throw new Error(response.status);
  return response.json();
}
async function loadTrends() {
  if (loadingTrends) return;
  loadingTrends = true;
  try {
    hours = await getJSON("/api/trends");
    renderTrends();
  } catch {
    $("coverage").textContent = "History unavailable. Refresh to retry.";
    $("charts").replaceChildren();
    $("patterns").hidden = true;
    hours = null;
  } finally {
    loadingTrends = false;
  }
}
function navigate() {
  const key = location.hash.slice(1);
  const page = Object.hasOwn(pages, key) ? key : "overview";
  for (const name of Object.keys(pages)) $(name).hidden = name !== page;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#" + page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  $("title").textContent = pages[page];
  if (page === "trends") loadTrends();
  window.scrollTo(0, 0);
}
async function refresh() {
  if ($("refresh").disabled) return;
  $("refresh").disabled = true;
  try {
    const data = await getJSON("/api/overview");
    render(data);
    receivedAt = Math.min(Date.now(), Date.parse(data.generated_at) || Date.now());
    $("freshness").hidden = true;
    $("error").hidden = true;
    checkFreshness();
  } catch {
    $("freshness").hidden = true;
    $("overall").className = "pill warn";
    $("overall").textContent = current ? "Status stale" : "Unavailable";
    $("error").textContent = current
      ? "Refresh failed. Showing the last response from " + date(current.generated_at) + "."
      : "Status unavailable. Use refresh to retry.";
    $("error").hidden = false;
    $("generated").textContent = "Update failed";
  } finally {
    $("refresh").disabled = false;
  }
}
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
let refreshTimer, trendsTimer, receivedAt;
function setTheme() {
  const value = $("theme").value;
  document.documentElement.dataset.theme = value === "system" ? (systemDark.matches ? "dark" : "light") : value;
}
function schedule() {
  clearInterval(refreshTimer);
  clearInterval(trendsTimer);
  const seconds = Number($("interval").value);
  if (!seconds) return;
  refreshTimer = setInterval(() => {
    if (!document.hidden) refresh();
  }, seconds * 1000);
  trendsTimer = setInterval(() => {
    if (!document.hidden && !$("trends").hidden) loadTrends();
  }, 300000);
}
for (const [key, apply] of [
  ["theme", setTheme],
  ["interval", schedule],
]) {
  const select = $(key);
  const pref = "railwave." + key;
  try {
    const saved = localStorage.getItem(pref);
    if ([...select.options].some((o) => o.value === saved)) select.value = saved;
  } catch {
    /* Preferences can still change when browser storage is disabled. */
  }
  select.onchange = () => {
    try {
      localStorage.setItem(pref, select.value);
    } catch {
      /* Session only. */
    }
    apply();
  };
  apply();
}
systemDark.addEventListener("change", setTheme);
document.addEventListener("click", (e) => {
  if (!$("preferences").contains(e.target)) $("preferences").open = false;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("preferences").open) {
    $("preferences").open = false;
    $("preferences").querySelector("summary").focus();
  }
});
$("refresh").onclick = () => {
  refresh();
  if (!$("trends").hidden) loadTrends();
};
$("period").onchange = activity;
$("range").onchange = renderTrends;
window.addEventListener("hashchange", navigate);
navigate();
refresh();
function checkFreshness() {
  if (receivedAt && Date.now() - receivedAt > 900000 && $("error").hidden) {
    $("freshness").textContent = "This view is over 15 minutes old. Refresh for current readings.";
    $("freshness").hidden = false;
    $("overall").textContent = "Status stale";
    $("overall").className = "pill warn";
  }
}
setInterval(checkFreshness, 30000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    checkFreshness();
    if (Number($("interval").value)) $("refresh").click();
  }
});

function download(name, rows) {
  function quote(value) {
    let s = String(value ?? "");
    if (typeof value === "string" && /^\s*[=+@-]/.test(s)) s = "'" + s;
    return '"' + s.replaceAll('"', '""') + '"';
  }
  const csv = rows.map((r) => r.map(quote).join(",")).join("\r\n") + "\r\n";
  const link = el("a");
  link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  link.download = "railwave-" + name + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

function total(r) {
  const values = Object.values(r.saves || {}).filter(Number.isFinite);
  return values.length ? values.reduce((a, b) => a + b, 0) : null;
}

function patterns(rows, end) {
  $("patterns").hidden = !hours.length;
  const names = [...new Set(rows.flatMap((r) => Object.keys(r.saves || {})))].sort();
  const metrics = [...new Set(rows.flatMap((r) => Object.keys(r.metrics)))].sort();
  $("export-stats").disabled = !rows.length;
  $("export-stats").onclick = () =>
    download("hourly", [
      ["Hour UTC", "Samples", "Logged saves", ...names.map((n) => "Saves " + n), ...metrics.map((k) => "Mean " + k)],
      ...rows.map((r) => [
        new Date(r.epoch * 1000).toISOString(),
        r.samples,
        total(r),
        ...names.map((n) => r.saves?.[n]),
        ...metrics.map((k) => {
          const pair = r.metrics[k];
          return pair?.[1] ? pair[0] / pair[1] : null;
        }),
      ]),
    ]);
  // Calendar boundaries follow the viewer's timezone, including 23/25-hour days.
  const days = new Map();
  const today = new Date((end - 1) * 3600000);
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  for (const r of hours) {
    if (r.epoch >= end * 3600 || total(r) == null) continue;
    const key = new Date(r.epoch * 1000).toDateString();
    const d = days.get(key) || { count: 0, n: 0 };
    d.count += total(r);
    d.n++;
    days.set(key, d);
  }
  const description = (d) => (d ? d.count + " saves · " + d.n + "h observed" : "No data");
  $("daily").replaceChildren(...[...days].reverse().map(([k, d]) => row(k, description(d))));
  const cells = Array.from({ length: 7 }, () => Array.from({ length: 24 }, () => []));
  let peak = null;
  for (const r of rows) {
    const count = total(r);
    if (count == null) continue;
    const t = new Date(r.epoch * 1000);
    cells[(t.getDay() + 6) % 7][t.getHours()].push(count);
    if (count > 0 && (!peak || count > peak.count)) peak = { count, t };
  }
  $("comparison").replaceChildren(
    row("Today", description(days.get(today.toDateString()))),
    row("Yesterday", description(days.get(yesterday.toDateString()))),
    row(
      "Busiest hour in period",
      peak
        ? peak.t.toLocaleString([], {
            month: "short",
            day: "numeric",
            hour: "numeric",
            minute: "2-digit",
            timeZoneName: "short",
          }) +
            " · " +
            peak.count +
            " saves"
        : "No logged saves",
    ),
  );
  const mean = (a) => (a.length ? a.reduce((s, n) => s + n, 0) / a.length : null);
  const max = Math.max(1, ...cells.flat().map(mean));
  const table = el("table"),
    head = table.insertRow();
  table.setAttribute("aria-label", "Average recordings by weekday and local hour");
  head.append(el("th", "Hour"));
  for (let i = 0; i < 24; i++) head.append(el("th", String(i).padStart(2, "0")));
  cells.forEach((day, i) => {
    const tr = table.insertRow();
    tr.append(el("th", ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][i]));
    for (const values of day) {
      const td = tr.insertCell(),
        v = mean(values);
      td.textContent = v == null ? "–" : String(+v.toFixed(1));
      td.title = values.length + " observed hours";
      if (v != null) td.style.setProperty("--intensity", Math.round(6 + (34 * v) / max) + "%");
    }
  });
  $("heat").replaceChildren(table);
}

function monitor(active) {
  document.body.classList.toggle("monitor", active);
  $("exit-monitor").hidden = !active;
  $("preferences").open = false;
  if (active) $("exit-monitor").focus();
  else $("preferences").querySelector("summary").focus();
}
$("monitor").onclick = async () => {
  monitor(true);
  try {
    await document.documentElement.requestFullscreen?.();
  } catch {
    /* Keep compact view if fullscreen is unavailable. */
  }
};
$("exit-monitor").onclick = () => {
  monitor(false);
  if (document.fullscreenElement) document.exitFullscreen();
};
document.addEventListener("fullscreenchange", () => {
  if (!document.fullscreenElement) monitor(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("exit-monitor").hidden) $("exit-monitor").click();
});
