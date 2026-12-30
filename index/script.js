// Look up a dashboard element by its identifier.
const dashboard = id => document.getElementById(id);
// Convert a Unix timestamp into the user's local time.
const localTime = row => new Date(row.ts * 1000).toLocaleTimeString();
// Format a fan state for display.
const fanState = row => row?.fan == null ? 'NULL' : row.fan ? 'ON' : 'OFF';
// Format a gate sensor state for display.
const gateState = value => value == null ? 'NULL' : value ? 'Busy' : 'Clear';
const bootstrapTimeoutMs = 5000;
let settings;

function element(tag, text) {
  // Create a text-safe DOM element for dashboard values.
  const node = document.createElement(tag);
  node.textContent = text ?? 'NULL';
  return node;
}

function lampLabel(output) {
  // Describe a warning lamp and whether it is blinking.
  if (!output) return null;
  const name = output.lamp[0].toUpperCase() + output.lamp.slice(1);
  return output.blink ? name + ' blinking' : name;
}

function renderCards(row, live) {
  // Render the current measurement and command summary cards.
  const forecast = 'Predicted PM2.5 (' + settings.forecast_seconds + 's)';
  dashboard('forecast-header').textContent = forecast;
  const output = settings.outputs[row.led];
  const duty = output ? Math.round(output.pwm * 100 / 255) + '%' : null;
  const cards = [
    ['Current PM2.5 (µg/m³)', row.pm25],
    [forecast + ' [µg/m³]', row.forecast],
    ['Pollution Trend (µg/m³/min)', row.slope],
    ['Tunnel Occupancy', row.cars ?? 'Uncertain'],
    ['Total Entries / Exits', (row.in ?? 'NULL') + ' / ' + (row.out ?? 'NULL')],
    ['Entrance / Exit Sensors', [row.entry_blocked, row.exit_blocked].map(gateState).join(' / ')],
    ['Temperature (°C)', row.temperature],
    ['Relative Humidity (%)', row.humidity],
    ['Fan Command', live ? fanState(row) : null],
    ['Fan PWM Target', live ? duty : null],
    ['Fan Acknowledgement', live ? (row.ack ? fanState(row.ack) : 'Pending') : null],
    ['Warning Light Status', live ? lampLabel(settings.outputs[row.ack?.led]) : null]
  ];
  dashboard('cards').replaceChildren(...cards.map(([name, value]) => {
    const card = element('article', name);
    card.append(element('strong', value));
    return card;
  }));
}

function renderLog(rows) {
  // Render recent telemetry as table rows.
  dashboard('log').replaceChildren(...rows.slice(0, settings.log_rows).map(row => {
    const tr = document.createElement('tr');
    const values = [localTime(row), row.pm25, row.forecast, row.cars, row.mode,
                    fanState(row), fanState(row.ack)];
    tr.append(...values.map(value => element('td', value)));
    return tr;
  }));
}

function renderChart(rows) {
  // Draw PM2.5 samples and threshold lines as an SVG chart.
  const { moderate, severe } = settings.pm25;
  const values = rows.map(row => row.pm25).filter(value => Number.isFinite(value));
  const ceiling = Math.max(severe * 1.15, ...values);
  const chartY = (value) => { 
    return Number.isFinite(value) ? 155 - 140 * value / ceiling : null;
  };
  let svg = [0, moderate, severe].map(value => {
    const y = chartY(value);
    return `<text x="0" y="${y + 4}">${value}</text>
            <path d="M38 ${y} H900" stroke="#ae7558" stroke-dasharray="6 4"/>`;
  }).join('');

  let previous;
  rows.slice().reverse().forEach(({ pm25, ts }, i) => {
    if (pm25 == null) {
      previous = null;
      return;
    }
    const x = 40 + 850 * i / Math.max(rows.length - 1, 1);
    const y = chartY(pm25);
    if (y === null) return;
    if (previous && ts - previous.ts < settings.max_gap_seconds) {
      svg += `<line x1="${previous.x}" y1="${previous.y}" x2="${x}" y2="${y}" stroke="#08796e" stroke-width="3"/>`;
    }
    svg += `<circle cx="${x}" cy="${y}" r="3" fill="#08796e"/>`;
    previous = { x, y, ts };
  });
  dashboard('plot').innerHTML = svg;
  dashboard('legend').textContent =
    `Oldest first — ${rows.length} samples — moderate ≥ ${moderate} — severe > ${severe} µg/m³`;
}

function clearTelemetry(message) {
  // Reset the dashboard when telemetry is unavailable.
  dashboard('status').classList.remove('live');
  dashboard('mode').dataset.lamp = 'off';
  dashboard('mode').textContent = message;
  dashboard('reason').textContent = 'Current outputs unknown.';
  dashboard('quality').textContent = '';
  dashboard('pic').textContent = '';
  for (const id of ['cards', 'plot', 'log']) dashboard(id).replaceChildren();
  dashboard('legend').textContent = 'Waiting for measurements';
}

function render({ broker, now, rows }) {
  // Update status, details, history, and chart from the API response.
  const row = rows[0];
  const live = Boolean(broker && row && row.fan != null && now - row.ts < settings.stale_seconds);
  const status = dashboard('status');
  status.classList.toggle('live', live);
  if (!broker) status.textContent = 'MQTT disconnected';
  else if (!row) status.textContent = 'Waiting for data';
  else status.textContent = live ? 'Live' : 'Stale';

  if (!row) return clearTelemetry('No telemetry available');
  dashboard('mode').textContent = live ? row.mode : 'Telemetry offline';
  dashboard('mode').dataset.lamp = live ? settings.outputs[row.led]?.lamp ?? 'off' : 'off';
  dashboard('reason').textContent = localTime(row) + ' — ' +
    (live ? row.reason : 'Last sample shown below. Current outputs unknown.');
  dashboard('quality').textContent = live ? row.quality : '';
  dashboard('pic').textContent = live ? 'PIC: ' + row.pic : '';
  renderCards(row, live);
  renderLog(rows);
  renderChart(rows);
}

async function fetchJson(path) {
  // Fetch one JSON endpoint with the configured timeout.
  const response = await fetch(path, { signal: AbortSignal.timeout(settings?.timeout_ms ?? bootstrapTimeoutMs) });
  if (!response.ok) throw new Error(response.statusText);
  return response.json();
}

async function update() {
  // Refresh settings and telemetry, then schedule the next poll.
  try {
    settings ??= await fetchJson('./constants.json');
    render(await fetchJson('./api'));
  } catch {
    dashboard('status').textContent = 'Disconnected';
    clearTelemetry('Dashboard offline');
  } finally {
    setTimeout(update, settings?.poll_ms ?? bootstrapTimeoutMs);
  }
}

update();
