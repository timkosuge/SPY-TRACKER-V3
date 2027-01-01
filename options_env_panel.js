(function () {
  const LOOK = {
    bad: ['BAD DAY TO BUY OPTIONS', 'var(--red)'],
    mixed: ['AN ORDINARY DAY FOR BUYING OPTIONS', 'var(--yellow)'],
    good: ['BETTER THAN USUAL FOR BUYING OPTIONS', 'var(--green)'],
  };
  const usd = v => v == null ? '—' : '$' + Number(v).toFixed(2);
  const pct = v => v == null ? '—' : Math.round(v) + '%';
  const longDay = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
  const shortDay = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  const color = level => (LOOK[level] || [null, 'var(--text3)'])[1];
  const small = (t, c) => `<div style="font-family:'Orbitron',monospace;font-size:9px;letter-spacing:1px;color:${c || 'var(--text3)'};">${t}</div>`;
  const note = t => `<div style="font-size:11px;color:var(--text3);line-height:1.6;margin-top:8px;">${t}</div>`;

  function liveSession(D, lv) {
    if (!lv || !lv.available || lv.session_date !== D.next_session || lv.open == null) return null;
    const out = { open: lv.open, gap: lv.open - D.prior_close, traveled: lv.high - lv.low, over: !lv.session_live, opening: null };
    const bars = lv.rawBars || [];
    if (bars.length) {
      const end = bars[0].t + D.opening_minutes * 60;
      if (bars[bars.length - 1].t >= end) {
        const first = bars.filter(b => b.t < end);
        out.opening = Math.max(...first.map(b => b.h ?? b.c)) - Math.min(...first.map(b => b.l ?? b.c));
      }
    }
    return out;
  }

  function reading(D, live) {
    const M = D.minutes;
    if (live && live.opening != null && M) {
      const share = live.opening / D.priced_dollars;
      const key = share <= M.narrow_at_or_below ? 'narrow' : share >= M.wide_at_or_above ? 'wide' : 'middle';
      const g = M.groups[key];
      return { stage: 'opening', key, level: g.level, rate: g.fell_short, like: `of the ${g.n} sessions, out of the last ${M.sessions}, with a first half hour like this` };
    }
    const flat = live ? Math.abs(live.gap) < D.flat_gap_dollars : null;
    const signs = D.signs_before_open + (flat ? 1 : 0);
    const row = (live ? D.after_open : D.before_open)[signs];
    return { stage: live ? 'open' : 'before', signs, flat, level: row.level, rate: row.fell_short, like: `of the ${row.fell_short.n.toLocaleString()} sessions since ${D.first.slice(0, 4)} with ${signs} warning sign${signs === 1 ? '' : 's'}` };
  }

  function steps(D, R) {
    const M = D.minutes;
    const boxes = R.stage === 'opening'
      ? [['wide', 'WIDE', `${usd(M.wide_at_or_above * D.priced_dollars)} or more`], ['middle', 'MIDDLE', 'in between'], ['narrow', 'NARROW', `${usd(M.narrow_at_or_below * D.priced_dollars)} or less`]]
        .map(([k, t, sub]) => ({ on: k === R.key, title: t, sub, r: M.groups[k].fell_short, level: M.groups[k].level }))
      : (R.stage === 'open' ? D.after_open : D.before_open).map(r => ({ on: r.signs === R.signs, title: `${r.signs} SIGN${r.signs === 1 ? '' : 'S'}`, sub: '', r: r.fell_short, level: r.level }));
    return `<div style="margin:12px 0 4px;">${small(R.stage === 'opening' ? 'HOW OFTEN SPY MOVED LESS THAN PRICED, BY SIZE OF THE FIRST HALF HOUR' : 'HOW OFTEN SPY MOVED LESS THAN PRICED, BY NUMBER OF WARNING SIGNS')}
      <div style="display:grid;grid-template-columns:repeat(${boxes.length},minmax(0,1fr));gap:5px;margin-top:6px;max-width:620px;">${boxes.map(b => `<div style="padding:8px 4px;text-align:center;border:${b.on ? '2px' : '1px'} solid ${b.on ? color(b.level) : 'var(--border)'};border-radius:4px;background:var(--bg3);${b.on ? '' : 'opacity:0.6;'}">
        <div style="font-family:'Orbitron',monospace;font-size:8px;color:${b.on ? 'var(--text)' : 'var(--text3)'};">${b.title}</div>
        <div style="font-family:'Share Tech Mono',monospace;font-size:19px;color:${color(b.level)};margin:2px 0;">${pct(b.r.rate)}</div>
        ${b.sub ? `<div style="font-size:10px;color:var(--text3);">${b.sub}</div>` : ''}</div>`).join('')}</div></div>`;
  }

  function signRows(D, live, R) {
    const by = Object.fromEntries(D.signs.map(s => [s.id, s]));
    const lo = D.prior_close - D.flat_gap_dollars, hi = D.prior_close + D.flat_gap_dollars;
    const flat = live ? Math.abs(live.gap) < D.flat_gap_dollars : null;
    const near = by.near_high.value;
    const rows = [
      [by.near_high.on, 'SPY closed within 1% of its 20-day high', near === 0 ? 'It closed at the high.' : `It closed ${near.toFixed(1)}% below it.`],
      [by.undermoving.on, 'SPY has been moving less than options priced', `Over the last 5 sessions it moved ${by.undermoving.value}% of what was priced.`],
      [by.calm_front.on, 'Options expect the next 9 days to be quiet', `The 9-day volatility index is ${by.calm_front.value}% of the VIX. Under 90% counts.`],
      [flat, 'SPY opens close to the prior close', live ? `It opened ${usd(Math.abs(live.gap))} ${live.gap < 0 ? 'below' : 'above'} the close of ${usd(D.prior_close)}.` : `Known at 8:30 AM CT. An open between ${usd(lo)} and ${usd(hi)} counts.`],
    ];
    return rows.map(([on, name, why]) => `<div style="display:grid;grid-template-columns:54px 1fr;gap:10px;align-items:baseline;padding:8px 0;border-top:1px solid rgba(255,255,255,0.05);">
      <div style="font-family:'Orbitron',monospace;font-size:11px;color:${on == null ? 'var(--text3)' : on ? 'var(--red)' : 'var(--green)'};">${on == null ? 'WAIT' : on ? 'YES' : 'NO'}</div>
      <div><div style="font-size:13px;color:var(--text);">${name}</div><div style="font-size:11px;color:var(--text3);margin-top:1px;">${why}</div></div></div>`).join('');
  }

  function openingLine(D, live) {
    const M = D.minutes;
    if (!M) return '';
    const narrow = M.narrow_at_or_below * D.priced_dollars, wide = M.wide_at_or_above * D.priced_dollars;
    const g = M.groups;
    return `<div class="panel" style="margin-bottom:12px;border-left:4px solid var(--cyan);">
      ${small('THE 9:00 AM CT CHECK', 'var(--cyan)')}
      <div style="font-size:13px;color:var(--text);line-height:1.7;margin-top:6px;">${live && live.opening != null ? `SPY covered ${usd(live.opening)} from high to low in the first half hour.` : 'How far SPY travels from high to low in the first half hour says more than all four signs, so it takes over the reading above at 9:00 AM CT.'}</div>
      <div style="font-size:13px;line-height:1.8;margin-top:4px;color:var(--text2);">
        <div><span style="color:var(--red);">${usd(narrow)} or less:</span> SPY finished short of what was priced ${pct(g.narrow.fell_short.rate)} of the time.</div>
        <div><span style="color:var(--green);">${usd(wide)} or more:</span> only ${pct(g.wide.fell_short.rate)} of the time.</div>
      </div></div>`;
  }

  function hourCost(D) {
    const M = D.minutes;
    if (!M) return '';
    const worst = Math.max(...M.times.map(t => Math.abs(t.hour_cost_pct)));
    return `<div class="panel" style="margin-bottom:12px;border-left:4px solid var(--purple);">
      ${small('WHAT ONE HOUR OF HOLDING TAKES, BY TIME OF DAY', 'var(--purple)')}
      <div style="margin-top:8px;max-width:620px;">${M.times.map(t => `<div style="display:grid;grid-template-columns:150px 1fr 48px;gap:8px;align-items:center;padding:4px 0;">
        <div style="font-size:12px;color:var(--text2);">${t.label}</div>
        <div style="height:12px;background:rgba(255,255,255,0.04);border-radius:2px;"><div style="height:12px;width:${(Math.abs(t.hour_cost_pct) / worst * 100).toFixed(0)}%;background:var(--red);opacity:0.75;border-radius:2px;"></div></div>
        <div style="font-family:'Share Tech Mono',monospace;font-size:14px;color:var(--text);text-align:right;">${t.hour_cost_pct.toFixed(1)}%</div></div>`).join('')}</div>
      ${note(`Average result of buying at that time and selling an hour later, as a percent of what was paid, over the last ${M.sessions} sessions. It uses an at-the-money call and put together, one trading day from expiry, so direction cancels out and what is left is the cost of holding.`)}</div>`;
  }

  function recordChart(D) {
    const rows = [...(D.record || [])].reverse();
    if (!rows.length) return '';
    const top = Math.max(...rows.map(r => Math.max(r.priced, r.traveled))) * 1.08;
    const W = Math.max(300, Math.min(760, panelWidth('optionsEnvContent', 620))), H = 190, L = 34, B = 24, T = 8, cW = W - L - 6, cH = H - T - B, step = cW / rows.length;
    const y = v => T + cH - v / top * cH;
    const txt = (x, yy, s, a) => `<text x="${x.toFixed(1)}" y="${yy.toFixed(1)}" text-anchor="${a}" font-size="10" fill="var(--text3)" font-family="Share Tech Mono,monospace">${s}</text>`;
    const tick = top > 12 ? 5 : 2;
    let g = '';
    for (let v = 0; v < top; v += tick) g += `<line x1="${L}" x2="${W - 6}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" stroke="rgba(255,255,255,0.06)"/>` + txt(L - 5, y(v) + 3, '$' + v, 'end');
    rows.forEach((r, i) => {
      const x = L + i * step;
      g += `<rect x="${(x + step * 0.18).toFixed(1)}" y="${y(r.traveled).toFixed(1)}" width="${(step * 0.64).toFixed(1)}" height="${(T + cH - y(r.traveled)).toFixed(1)}" fill="${r.fell_short ? 'var(--red)' : 'var(--green)'}" opacity="0.7"><title>${shortDay(r.date)}: moved ${usd(r.traveled)}, priced ${usd(r.priced)}</title></rect>`;
      g += `<line x1="${(x + 2).toFixed(1)}" x2="${(x + step - 2).toFixed(1)}" y1="${y(r.priced).toFixed(1)}" y2="${y(r.priced).toFixed(1)}" stroke="var(--text)" stroke-width="2"/>`;
      if (i % 5 === 0 || i === rows.length - 1) g += txt(x + step / 2, H - 7, shortDay(r.date), i === 0 ? 'start' : i === rows.length - 1 ? 'end' : 'middle');
    });
    const short = rows.filter(r => r.fell_short).length;
    return `<div class="panel" style="margin-bottom:12px;">
      ${small(`WHAT WAS PRICED AGAINST WHAT SPY MOVED, LAST ${rows.length} SESSIONS`, 'var(--cyan)')}
      <svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" style="max-width:100%;height:auto;display:block;margin-top:8px;">${g}</svg>
      ${note(`White line: the move options priced for that session. Bar: how far SPY traveled from high to low. Red bars came up short, ${short} of ${rows.length}.`)}</div>`;
  }

  function evidence(D) {
    const th = h => `<th style="font-family:'Orbitron',monospace;font-size:8px;color:var(--text3);text-align:left;padding:5px 8px;border-bottom:1px solid var(--border);">${h}</th>`;
    const td = (v, c) => `<td style="padding:5px 8px;color:${c || 'var(--text2)'};border-bottom:1px solid rgba(255,255,255,0.05);">${v}</td>`;
    const table = (title, heads, rows) => `<div class="panel" style="margin-bottom:12px;">${small(title, 'var(--cyan)')}<div style="overflow-x:auto;margin-top:6px;"><table style="width:100%;border-collapse:collapse;font-size:12px;"><thead><tr>${heads.map(th).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.join('')}</tr>`).join('')}</tbody></table></div></div>`;
    const ladder = (title, list) => table(title, ['WARNING SIGNS', 'SESSIONS', 'MOVED LESS THAN PRICED', 'MIDDLE SESSION MOVED'], list.map(r => [td(r.signs, 'var(--text)'), td(r.fell_short.n.toLocaleString()), td(pct(r.fell_short.rate), color(r.level)), td(r.median_travel == null ? '—' : `${Math.round(r.median_travel * 100)}% of priced`)]));
    const M = D.minutes;
    const opening = M ? table(`FIRST HALF HOUR, LAST ${M.sessions} SESSIONS`, ['FIRST HALF HOUR', 'SESSIONS', 'MOVED LESS THAN PRICED', 'AN HOUR OF HOLDING COST', `RIGHT SIDE GAINED ${D.target_gain_pct}% WITHIN AN HOUR`],
      [['narrow', `Narrow, up to ${Math.round(M.narrow_at_or_below * 100)}% of the day's priced move`], ['middle', 'Middle'], ['wide', `Wide, ${Math.round(M.wide_at_or_above * 100)}% or more`]].map(([k, t]) => { const g = M.groups[k]; return [td(t, 'var(--text)'), td(g.n), td(pct(g.fell_short.rate), color(g.level)), td(`${Math.abs(g.hour_cost_pct).toFixed(1)}%`), td(pct(g.right_side_win_pct))]; })) : '';
    return opening + ladder(`BEFORE THE OPEN, THREE SIGNS, SINCE ${D.first.slice(0, 4)}`, D.before_open) + ladder(`AFTER THE OPEN, FOUR SIGNS, SINCE ${D.first.slice(0, 4)}`, D.after_open)
      + `<div class="panel" style="margin-bottom:12px;">${small('HOW IT IS MEASURED', 'var(--cyan)')}<div style="font-size:12px;color:var(--text2);line-height:1.7;margin-top:6px;">
        <p style="margin:0 0 7px;">The priced move is the prior close times the 9-day volatility index, adjusted to at-the-money SPY options and scaled to one session. SPY's move is the session's high less its low.</p>
        <p style="margin:0 0 7px;">A bad day is one where SPY came up short ${D.bad_rate}% of the time or more. A better day is under ${D.good_rate}%. All sessions together come up short ${pct(D.all_sessions.rate)} of the time.</p>
        <p style="margin:0;">Hourly costs and gains are calculated from SPY's minute prices with volatility held at the prior close and two cents each way for the bid-ask spread on each contract. They are estimates, not recorded option trades. The right side is whichever of the call or the put gained the ${D.target_gain_pct}%.</p></div></div>`;
  }

  function render() {
    const el = document.getElementById('optionsEnvContent');
    if (!el) return;
    const D = typeof OPTIONS_ENV !== 'undefined' ? OPTIONS_ENV : null;
    if (!D || !D.available) { el.innerHTML = '<div class="no-data">No reading: the 9-day volatility index has not been recorded for the last session.</div>'; return; }
    const live = liveSession(D, window._spyIntraday);
    const R = reading(D, live);
    const past = live && live.traveled >= D.priced_dollars;
    const [title, col] = past ? ['SPY HAS ALREADY MOVED MORE THAN OPTIONS PRICED', 'var(--green)'] : LOOK[R.level] || ['NOT ENOUGH SESSIONS LIKE THIS ONE', 'var(--text3)'];
    const stage = { before: 'BEFORE THE OPEN', open: 'SINCE THE OPEN', opening: 'AFTER THE FIRST HALF HOUR' }[R.stage];
    const E = D.event;
    const tile = (label, value) => `<div>${small(label)}<div style="font-family:'Share Tech Mono',monospace;font-size:22px;color:var(--text);margin-top:2px;">${value}</div></div>`;
    el.innerHTML = `
      <div class="panel" style="border-left:4px solid ${col};margin-bottom:12px;">
        ${small(`${longDay(D.next_session).toUpperCase()} · ${stage}`)}
        <div style="font-family:'Orbitron',monospace;font-size:18px;letter-spacing:1px;line-height:1.35;color:${col};margin:6px 0;">${title}</div>
        <div style="font-size:13px;color:var(--text2);line-height:1.6;">SPY moved less than options priced on ${pct(R.rate.rate)} ${R.like}. Across all sessions it is ${pct(D.all_sessions.rate)}.</div>
        ${E ? `<div style="font-size:13px;color:var(--cyan);line-height:1.6;margin-top:4px;">${E.name.charAt(0).toUpperCase() + E.name.slice(1)} that day. On those days SPY came up short ${pct(E.fell_short.rate)} of the time (${E.fell_short.n} sessions).</div>` : ''}
        <div style="display:flex;gap:28px;flex-wrap:wrap;margin-top:12px;">
          ${tile('MOVE OPTIONS PRICE FOR THE DAY', usd(D.priced_dollars))}
          ${live ? tile(live.over ? 'SPY MOVED, HIGH TO LOW' : 'SPY HAS MOVED SO FAR, HIGH TO LOW', usd(live.traveled)) : ''}
        </div>
        ${steps(D, R)}
      </div>
      ${openingLine(D, live)}
      <div class="panel" style="margin-bottom:12px;">${small('WARNING SIGNS THAT OPTIONS WILL LOSE THEIR PREMIUM')}<div style="margin-top:6px;">${signRows(D, live, R)}</div></div>
      ${hourCost(D)}
      ${recordChart(D)}
      ${evidenceFold('oeEvidence', 'SHOW THE NUMBERS BEHIND THIS', evidence(D))}`;
  }
  window.optionsEnvReading = (D, lv) => { const live = liveSession(D, lv); return { live, ...reading(D, live) }; };
  window.renderOptionsEnv = render;
})();
