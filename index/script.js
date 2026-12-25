// Look up the dashboard element with the requested HTML id.
const el = id => document.getElementById(id);
// Translate the preview and firmware LED codes for display.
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
// Convert the VM's Unix seconds into the viewer's local time.
const clock = sample => new Date(sample.ts * 1000).toLocaleTimeString();
// Format a simulated demand percentage. This is not a motor measurement.
const fan = percent => percent == null ? '—' : percent + '%';
// A missing response does not mean the relay is off.
const relay = value => value == null ? '—' : value ? 'ON' : 'OFF';
// The submit event supplies the form. Preview uses one sample and cannot command the board.
el('caseform').onsubmit = async function previewScenario(event) {
  event.preventDefault();
  try {
    // The response is a hypothetical decision. It has no history for a forecast.
    let reading = await (await fetch('./preview?' + new URLSearchParams(new FormData(event.target)))).json();
    el('preview').textContent = [reading.mode, label[reading.led], fan(reading.fanspeed) + ' simulated', reading.reason, reading.pic, reading.quality].join(' · ');
  } catch {
    el('preview').textContent = 'Preview unavailable'
  }
};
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
    el('status').textContent = !broker ? 'MQTT disconnected' : live ? '● Live' : reading ? 'Stale' : 'Waiting for data';
    if (!reading) return;
    el('mode').textContent = live ? reading.mode : 'Telemetry offline';
    el('reason').textContent = clock(reading) + ' · ' + (live ? reading.reason : 'Last sample shown below. Current outputs unknown.');
    el('mode').style.color = live ? ({
      G: '#75e2cf', g: '#75e2cf', R: '#ff9797'
    }[reading.led] || '#ffcc76') : '#c3d4df';
    el('quality').textContent = live ? reading.quality : '';
    el('pic').textContent = live ? 'PIC · ' + reading.pic : '';
    // Each card pairs a title k with a value v. Gate flags map to Busy or Clear.
    // The PWM value comes from the model. ack is the board's LED reply.
    el('cards').innerHTML = [
      ['PM2.5 · µg/m³', reading.pm25],
      ['Forecast · 30 s', reading.forecast],
      ['Trend · µg/m³/min', reading.slope],
      ['Vehicles inside', reading.cars ?? 'Uncertain'],
      ['In / out', reading.in + ' / ' + reading.out],
      ['Entrance / exit', [reading.entry_blocked, reading.exit_blocked].map(v => v ? 'Busy' : 'Clear').join(' / ')],
      ['Temperature · °C', reading.temperature],
      ['Humidity · %', reading.humidity],
      ['Demand', live ? fan(reading.fanspeed) : null],
      ['Relay request', live ? relay(reading.fan) : null],
      ['GPIO applied', live ? (reading.ack ? relay(reading.ack.fan) : 'Pending') : null],
      ['LED accepted', live ? label[reading.ack?.led] : null]
    ].map(([k, v]) => '<article>' + k + '<strong>' + fmt(v) + '</strong></article>').join('');
    // Each decision a becomes a table row. Format missing cells x as a dash.
    el('log').innerHTML = rows.slice(0, 12).map(a => '<tr>' + [clock(a), a.pm25, a.forecast, a.cars, a.mode, fan(a.fanspeed), relay(a.fan), relay(a.ack?.fan), label[a.ack?.led]].map(x => '<td>' + fmt(x) + '</td>').join('') + '</tr>').join('');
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
    el('legend').textContent = 'Oldest first · ' + rows.length + ' samples · limit ' + limit + ' · upper boundary ' + high;
  } catch {
    el('quality').textContent = '';
    el('pic').textContent = '';
    el('status').textContent = 'Disconnected';
    el('mode').textContent = 'Dashboard offline';
    el('reason').textContent = 'Outputs unknown';
    el('cards').replaceChildren()
  } finally {
    setTimeout(update, 2500)
  }
}
update()