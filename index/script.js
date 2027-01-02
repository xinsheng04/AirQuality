// Look up a dashboard element by its identifier.
const dashboard = id => document.getElementById(id);
// Convert a Unix timestamp into the user's local time.
const localTime = row => new Date(row.ts * 1000).toLocaleTimeString();
// Format a fan state for display.
const percent = pwm => pwm == null ? '—' : Math.round(pwm * 100 / 255) + '%';
const fanState = row => row?.pwm != null ? percent(row.pwm) : row?.fan == null ? 'NULL' : row.fan ? 'ON' : 'OFF';
// Format a gate sensor state for display.
const gateState = value => value == null ? 'NULL' : value ? 'Busy' : 'Clear';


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
  const duty = percent(row.pwm);
  const cards = [
    ['Current PM2.5 (µg/m³)', row.pm25],
    [forecast + ' [µg/m³]', row.forecast],
    ['Pollution Trend (µg/m³/min)', row.slope],
    ['Tunnel Occupancy', row.cars ?? 'Uncertain'],
    // [row.traffic ? 'Entries / Exits since ' + localTime({ ts: row.traffic.since }) : 'Entries / Exits',
    //  live && row.traffic ? row.traffic.entries + ' / ' + row.traffic.exits : '— / —'],
    ['Entrance Sensor status', gateState(row.entry_blocked)],
    ['Exit Sensor status', gateState(row.exit_blocked)],
    // ['Entrance / Exit Sensors', [row.entry_blocked, row.exit_blocked].map(gateState).join(' / ')],
    ['Temperature (°C)', row.temperature],
    ['Relative Humidity (%)', row.humidity],
    ['Suggested Fan Speed', live ? percent(row.auto_pwm) : null],
    ['Applied Fan Speed', live ? duty : null],
    ['LED Light Status', live ? lampLabel(settings.outputs[row.ack?.led]) : null]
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
                    percent(row.auto_pwm), (row.issuer === 'MANUAL' ? 'Manual ' : 'Auto ') + fanState(row)];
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
    `Unhealthy for sensitive Groups ≥ ${moderate} — Severely unhealthy > ${severe} µg/m³`;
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

for (const pwm of settings.pwm_levels) {
  const button = element('button', pwm === 0 ? 'Off' : percent(pwm));
  button.dataset.duty = String(pwm);
  button.disabled = true;
  document.querySelector('.fan-actions').append(button);
}
const buttons = [...document.querySelectorAll('[data-duty]')];
let saving = false;
let revision = 0;
function showFan(value, row, live) {
  const manual = value != null;
  dashboard('fan-mode').textContent = manual ? 'Manual — ' + percent(value) : 'Automatic';
  for (const button of buttons) {
    button.disabled = saving || (button.dataset.duty !== 'auto' && (!live || row.pm25 == null));
    button.setAttribute('aria-pressed', button.dataset.duty === (manual ? String(value) : 'auto'));
  }
  dashboard('fan-note').textContent = !live ? 'Waiting for live data' :
    row.pm25 == null ? 'PM unavailable — fan deactivated' :
    row.manual_pwm !== value ? 'Waiting for next reading' :
    !row.ack ? 'Waiting for device acknowledgement' :
    manual ? 'Manual fan control' : 'Automatic fan control';
}
for (const button of buttons) button.onclick = async () => {
  if (saving) return;
  saving = true;
  ++revision;
  buttons.forEach(b => b.disabled = true);
  const pwm = button.dataset.duty === 'auto' ? null : Number(button.dataset.duty);
  dashboard('fan-note').textContent = 'Saving…';
  try {
    const result = await fetch('./api/fan', {
      method: 'POST', headers: {'Content-Type':'application/json', 'X-Fan-Control':'1'},
      body: JSON.stringify({pwm}), signal: AbortSignal.timeout(settings.timeout_ms)
    });
    if (!result.ok) throw new Error();
    const data = await fetchJson('./api');
    saving = false;
    render(data);
  } catch {
    dashboard('fan-note').textContent = 'Setting unconfirmed. Checking again…';
  } finally {
    saving = false;
    ++revision;
  }
};

function render({ broker, now, rows, manual_pwm }) {
  // Update status, details, history, and chart from the API response.
  const row = rows[0];
  const live = Boolean(broker && row && row.live_sample && row.fan != null && now - row.ts < settings.stale_seconds);
  showFan(manual_pwm, row, live);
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
  const response = await fetch(path, { signal: AbortSignal.timeout(settings.timeout_ms) });
  if (!response.ok) throw new Error(response.statusText);
  return response.json();
}

async function update() {
  // Refresh telemetry, then schedule the next poll.
  try {
    const before = revision;
    const data = await fetchJson('./api');
    if (!saving && before === revision) render(data);
  } catch {
    dashboard('status').textContent = 'Disconnected';
    clearTelemetry('Dashboard offline');
    buttons.forEach(b => b.disabled = true);
    dashboard('fan-mode').textContent = 'Control unavailable';
    dashboard('fan-note').textContent = '';
  } finally {
    setTimeout(update, settings.poll_ms);
  }
}

update();
