// Look up the dashboard element with the requested HTML id.
const el = id => document.getElementById(id);
// Translate the firmware LED codes for display.
const label = {
  G: 'Green',
  g: 'Green blinking',
  R: 'Red',
  Y: 'Yellow',
  y: 'Yellow blinking',
  X: 'Off'
};
// Preserve zero readings. Only missing values get a dash.
const fmt = value => value ?? '—';
// Normalize separators in current and historical controller messages.
const displayText = value => value?.replace(/\s*\u00b7\s*/g, ' — ');
// Convert the VM's Unix seconds into the viewer's local time.
const clock = sample => new Date(sample.ts * 1000).toLocaleTimeString();
// A missing response does not mean the relay is off.
const relay = value => value == null ? '—' : value ? 'ON' : 'OFF';
// Never leave old output states visible when the controller is unavailable.
function clearTelemetry(message) {
  el('status').classList.remove('live');
  el('mode').style.color = '';
  el('mode').textContent = message;
  el('reason').textContent = 'Current outputs unknown.';
  el('quality').textContent = '';
  el('pic').textContent = '';
  for (const id of ['cards', 'plot', 'log']) el(id).replaceChildren();
  el('legend').textContent = 'Waiting for measurements';
}
// Poll after the previous request finishes so slow responses cannot overlap.
async function update() {
  try {
    // now is VM time in seconds. rows lists the newest decisions first.
    // limit and high mark the two PM thresholds on the graph.
    // reading is the latest row. live becomes false after 15 seconds without a sample.
    let {
      broker, now,
      rows,
      limit,
      high
    } = await (await fetch('./api', {
      signal: AbortSignal.timeout(4500)
    })).json(), reading = rows[0], live = broker && reading && reading.fan != null && now - reading.ts < 15;
    el('status').textContent = !broker ? 'MQTT disconnected' : live ? 'Live' : reading ? 'Stale' : 'Waiting for data';
    el('status').classList.toggle('live', Boolean(live));
    if (!reading) return clearTelemetry('No telemetry available');
    el('mode').textContent = live ? displayText(reading.mode) : 'Telemetry offline';
    el('reason').textContent = clock(reading) + ' — ' + (live ? displayText(reading.reason) : 'Last sample shown below. Current outputs unknown.');
    el('mode').style.color = live ? ({
      G: '#75e2cf', g: '#75e2cf', R: '#ff9797'
    }[reading.led] || '#ffcc76') : '#c3d4df';
    el('quality').textContent = live ? displayText(reading.quality) : '';
    el('pic').textContent = live ? 'PIC: ' + displayText(reading.pic) : '';
    // Each card pairs a title k with a value v. Gate flags map to Busy or Clear.
    el('cards').innerHTML = [
      ['Current PM2.5 (µg/m³)', reading.pm25],
      ['Predicted PM2.5 (30s) [µg/m³]', reading.forecast],
      ['Pollution Trend (µg/m³/min)', reading.slope],
      ['Tunnel Occupancy', reading.cars ?? 'Uncertain'],
      ['Total Entries / Exits', fmt(reading.in) + ' / ' + fmt(reading.out)],
      ['Entrance / Exit Sensors', [reading.entry_blocked, reading.exit_blocked].map(v => v == null ? '—' : v ? 'Busy' : 'Clear').join(' / ')],
      ['Temperature (°C)', reading.temperature],
      ['Relative Humidity (%)', reading.humidity],
      ['Fan Command', live ? relay(reading.fan) : null],
      ['Fan Relay Status', live ? (reading.ack ? relay(reading.ack.fan) : 'Pending') : null],
      ['Warning Light Status', live ? label[reading.ack?.led] : null]
    ].map(([k, v]) => '<article>' + k + '<strong>' + fmt(v) + '</strong></article>').join('');
    // Each decision a becomes a table row. Format missing cells x as a dash.
    el('log').innerHTML = rows.slice(0, 12).map(a => '<tr>' + [clock(a), a.pm25, a.forecast, a.cars, displayText(a.mode), relay(a.fan), relay(a.ack?.fan)].map(x => '<td>' + fmt(x) + '</td>').join('') + '</tr>').join('');
    // top is the chart ceiling. y converts concentration v into a vertical pixel.
    // prev stores the last valid point so a missing sample breaks the line.
    let top = Math.max(high * 1.15, ...rows.map(a => a.pm25)),
      y = v => 155 - 140 * v / top,
      prev;
    // Build the SVG grid at zero and both thresholds. v is the grid concentration.
    let svg = [0, limit, high].map(v => '<text x="0" y="' + (y(v) + 4) + '">' + v + '</text><path d="M38 ' + y(v) + ' H900" stroke="#ae7558" stroke-dasharray="6 4"/>').join('');
    // Draw oldest first. a is the sample, i its position and x its horizontal pixel.
    rows.reverse().forEach((a, i) => {
      let x = 40 + 850 * i / Math.max(rows.length - 1, 1);
      if (a.pm25 != null) {
        if (prev && a.ts - prev.ts < 12) svg += '<line x1="' + prev.x + '" y1="' + prev.y + '" x2="' + x + '" y2="' + y(a.pm25) + '" stroke="#08796e" stroke-width="3"/>';
        svg += '<circle cx="' + x + '" cy="' + y(a.pm25) + '" r="3" fill="#08796e"/>';
        prev = {
          x,
          y: y(a.pm25),
          ts: a.ts
        }
      } else prev = null
    });
    el('plot').innerHTML = svg;
    el('legend').textContent = 'Oldest first — ' + rows.length + ' samples — limit ' + limit + ' — upper boundary ' + high;
  } catch {
    el('status').textContent = 'Disconnected';
    clearTelemetry('Dashboard offline');
  } finally {
    setTimeout(update, 2500)
  }
}
update()
