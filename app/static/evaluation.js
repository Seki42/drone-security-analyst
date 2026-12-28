// A read-only offline snapshot. Expanding this panel never starts a replay or a model call.
const byId = id => document.getElementById(id);
const panel = byId('evaluation');
const message = byId('eval-message');
const datasets = {original: 'Original', holdout: 'Holdout'};
const methods = {stateless: 'Stateless', contextual: 'Contextual'};
let snapshot, loading = false;

function node(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}

function validate(data) {
  if (!Number.isInteger(data.passes) || data.passes < 1 || !Number.isFinite(Date.parse(data.measured_at))
      || typeof data.environment !== 'string') throw Error();
  for (const key of Object.keys(datasets)) {
    const set = data[key];
    if (!Number.isInteger(set.frames) || set.frames < 1 || !Number.isInteger(set.scenarios)
        || set.scenarios < 1 || set.stateless.episodes !== set.contextual.episodes) throw Error();
    for (const method of Object.keys(methods)) {
      const m = set[method];
      const counts = [m.episodes,m.on_time,m.late,m.missed,m.early,m.duplicate,m.false,m.emitted,
        m.cited,m.correct_visits,m.visit_tracks];
      if (!counts.every(n => Number.isInteger(n) && n >= 0) ||
          m.on_time + m.late + m.missed !== m.episodes ||
          m.on_time + m.late + m.early + m.duplicate + m.false !== m.emitted ||
          m.cited > m.emitted || m.correct_visits > m.visit_tracks ||
          m.samples !== data.passes * set.frames ||
          ![m.mean_ms,m.p95_ms].every(n => Number.isFinite(n) && n >= 0)) throw Error();
    }
  }
  return data;
}

function selectDataset(key) {
  const set = snapshot[key];
  for (const button of byId('eval-sets').children) {
    button.setAttribute('aria-pressed',String(button.dataset.key === key));
  }
  byId('eval-scope').textContent = set.scenarios+' scenarios · '+set.contextual.episodes+' expected incidents';
  const max = Math.max(set.stateless.emitted,set.contextual.emitted,1);
  const bars = Object.entries(methods).map(([method,title]) => {
    const amount = set[method].emitted;
    const row = document.createElement('div');
    const track = document.createElement('div');
    track.setAttribute('aria-hidden','true');
    const fill = document.createElement('i');
    fill.style.width = (amount * 100 / max)+'%';
    track.append(fill);
    row.append(node('span',title),track,node('strong',amount));
    return row;
  });
  byId('eval-bars').replaceChildren(...bars);
  const ctx = set.contextual;
  byId('eval-mean').textContent = ctx.mean_ms.toFixed(2);
  byId('eval-p95').textContent = 'P95 · '+ctx.p95_ms.toFixed(2)+' ms';
  byId('eval-timing').textContent = 'Mean over '+snapshot.passes+' passes · '+ctx.samples+
    ' timings. Includes SQLite writes. Excludes network and AI.';
  const ratio = (a,b) => b ? a+' / '+b : '—';
  const rows = [
    ['Incidents detected',m=>ratio(m.on_time+m.late,m.episodes)],
    ['Late detections',m=>m.late],
    ['Missed incidents',m=>m.missed],
    ['Duplicate alerts',m=>m.duplicate],
    ['Premature alerts',m=>m.early],
    ['False alerts',m=>m.false],
    ['Valid alert citations',m=>ratio(m.cited,m.emitted)],
    ['Correct visit counts',m=>ratio(m.correct_visits,m.visit_tracks)]
  ];
  byId('eval-rows').replaceChildren(...rows.map(([label,value]) => {
    const row = document.createElement('tr');
    const heading = node('th',label);
    heading.scope = 'row';
    row.append(heading,node('td',value(set.stateless)),node('td',value(ctx)));
    return row;
  }));
}

async function loadEvaluation() {
  if (!panel.open || loading || snapshot) return;
  loading = true;
  message.textContent = 'Loading offline measurements…';
  try {
    const response = await fetch('/static/evaluation.json',{cache:'no-cache',signal:AbortSignal.timeout(5000)});
    if (!response.ok) throw Error();
    snapshot = validate(await response.json());
    byId('eval-sets').replaceChildren(...Object.entries(datasets).map(([key,title]) => {
      const button = node('button',title+' · '+snapshot[key].frames+' frames');
      button.type = 'button';
      button.dataset.key = key;
      button.onclick = () => selectDataset(key);
      return button;
    }));
    byId('eval-system').textContent = snapshot.environment+' · '+snapshot.measured_at.slice(0,10)+' UTC';
    selectDataset('holdout');
    message.hidden = true;
    byId('eval-report').hidden = false;
  } catch {
    snapshot = null;
    const retry = node('button','Retry');
    retry.type = 'button';
    retry.onclick = loadEvaluation;
    message.replaceChildren('Offline results unavailable. ',retry);
  } finally {
    loading = false;
  }
}

panel.addEventListener('toggle',loadEvaluation);
