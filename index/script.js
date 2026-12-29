dashboard// Look up the dashboard element with the requested HTML id.
const dashboard = id => document.getElementById(id);
// Translate the firmware LED codes for display.
const label = {
  G: 'Green',
  g: 'Green blinking',
  R: 'Red',
  Y: 'Yellow',
  y: 'Yellow blinking',
  X: 'Off'
};
// NULL is returned for missing values.
const existingOrNull = (value) => { 
  return value ?? 'NULL'; 
};

// Normalize separators in current and historical controller messages.
const displayText = (value) => { 
  return value?.replace(/\s*\u00b7\s*/g, ' NULL '); 
};

// Convert the VM's Unix seconds into the viewer's local time.
const unixToLocaleTime = (sample) => {
  return new Date(sample.ts * 1000).toLocaleTimeString(); 
};

// Determine the fan PWM duty percentage from the sample. Return null if the fan is off.
// showDuty determines whether to return the duty percentage or just a simple ON/OFF state.
function fanState(sample, showDuty = false) {
  if (sample?.fan == null) return 'NULL';
  if (!showDuty) return sample.fan ? 'ON' : 'OFF';
  if (!sample.fan) return '0%';

  switch (sample.led) {
    case 'g': return '50%';
    case 'Y': return '75%';
    case 'R': return '100%';
    default: return 'NULL';
  }
}

// Update the historical records table header.
const fanHeader = document.querySelector('table th:nth-child(7)');
if (fanHeader) fanHeader.textContent = 'Fan Acknowledgement';

// Clear all telemetry fields.
function clearTelemetry(message) {
  dashboard('status').classList.remove('live');
  dashboard('mode').style.color = '';
  dashboard('mode').textContent = message;
  dashboard('reason').textContent = 'Current outputs unknown.';
  dashboard('quality').textContent = '';
  dashboard('pic').textContent = '';
  for (const id of ['cards', 'plot', 'log']) dashboard(id).replaceChildren();
  dashboard('legend').textContent = 'Waiting for measurements';
}

// Poll after the previous request finishes so slow responses cannot overlap.
async function update() {
  try {
    let {
      broker, now, rows, limit, high
    } = await (await fetch('./api', {
      signal: AbortSignal.timeout(4500)
    })).json(), reading = rows[0], live = broker && reading && reading.fan != null && now - reading.ts < 15;
    dashboard('status').textContent = !broker ? 'MQTT disconnected' : live ? 'Live' : reading ? 'Stale' : 'Waiting for data';
    dashboard('status').classList.toggle('live', Boolean(live));
    if (!reading) return clearTelemetry('No telemetry available');
    dashboard('mode').textContent = live ? displayText(reading.mode) : 'Telemetry offline';
    dashboard('reason').textContent = unixToLocaleTime(reading) + ' — ' + (live ? displayText(reading.reason) : 'Last sample shown below. Current outputs unknown.');
    dashboard('mode').style.color = live ? ({
      G: '#75e2cf', g: '#75e2cf', R: '#ff9797'
    }[reading.led] || '#ffcc76') : '#c3d4df';
    dashboard('quality').textContent = live ? displayText(reading.quality) : '';
    dashboard('pic').textContent = live ? 'PIC: ' + displayText(reading.pic) : '';
    // Each card pairs a title k with a value v. Gate flags map to Busy or Clear.
    dashboard('cards').innerHTML = [
      ['Current PM2.5 (µg/m³)', reading.pm25],
      ['Predicted PM2.5 (30s) [µg/m³]', reading.forecast],
      ['Pollution Trend (µg/m³/min)', reading.slope],
      ['Tunnel Occupancy', reading.cars ?? 'Uncertain'],
      ['Total Entries / Exits', existingOrNull(reading.in) + ' / ' + existingOrNull(reading.out)],
      ['Entrance / Exit Sensors', [reading.entry_blocked, reading.exit_blocked].map(v => v == null ? 'NULL' : v ? 'Busy' : 'Clear').join(' / ')],
      ['Temperature (°C)', reading.temperature],
      ['Relative Humidity (%)', reading.humidity],
      ['Fan Command', live ? fanState(reading) : null],
      ['Fan PWM Target', live ? fanState(reading, true) : null],
      ['Fan Acknowledgement', live ? (reading.ack ? fanState(reading.ack) : 'Pending') : null],
      ['Warning Light Status', live ? label[reading.ack?.led] : null]
    ].map(([k, v]) => '<article>' + k + '<strong>' + existingOrNull(v) + '</strong></article>').join('');
    // Each decision a becomes a table row. Format missing cells x as a dash.
    dashboard('log').innerHTML = rows.slice(0, 12).map(a => '<tr>' + [clock(a), a.pm25, a.forecast, a.cars, displayText(a.mode), fanState(a.fan), fanState(a.ack?.fan)].map(x => '<td>' + fmt(x) + '</td>').join('') + '</tr>').join('');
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
    dashboard('plot').innerHTML = svg;
    dashboard('legend').textContent = 'Oldest first — ' + rows.length + ' samples — limit ' + limit + ' — upper boundary ' + high;
  } catch {
    dashboard('status').textContent = 'Disconnected';
    clearTelemetry('Dashboard offline');
  } finally {
    setTimeout(update, 2500)
  }
}
update()
