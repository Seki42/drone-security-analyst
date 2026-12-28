import {icon} from './icons.js';
import {drawSite, anchors} from './site.js';

const $ = id => document.getElementById(id);
const all = query => document.querySelectorAll(query);
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
function button(label, cls, action) {
  const node = el('button', cls, label);
  node.type = 'button';
  node.onclick = action;
  return node;
}
const empty = message => el('div','empty',message);
const pad = n => String(n).padStart(2,'0');
const frameName = id => 'Frame ' + pad(id);
const titles = {R1:'After-hours presence', R3:'Low battery', R4:'Potential smoke'};
const ended = alert => alert.rule_id === 'R3' ? 'Battery recovered' : 'Evidence ended';
const recordStatus = alert => alert.status === 'active' ? 'Active' : ended(alert);
const sessionKey = 'drone-run';
let run, scenarios, reviewing = null, playing = false, busy = false, timer, view = 'surveillance';
let archiveRevision = 0, detailRevision = 0, answerRevision = 0, filters = {}, shown = 0;
let composed = null, composing = false, summaryRevision = 0;
function offset() {
  const minutes = run.offset_minutes;
  return (minutes < 0 ? '-' : '+') + pad(Math.floor(Math.abs(minutes)/60)) + ':' + pad(Math.abs(minutes)%60);
}
function localTime(iso) {
  return new Date(new Date(iso).getTime() + run.offset_minutes * 60000).toISOString().slice(0,19);
}
function time(iso) { return localTime(iso).slice(11); }
function stamp(iso) { return localTime(iso).replace('T',' ') + ' ' + offset(); }
function siteTime(input) {
  return input.length === 16 ? input + ':00' + offset() : input + offset();
}

async function api(path, body) {
  const options = {signal: AbortSignal.timeout(12000), cache:'no-store'};
  if (body) Object.assign(options, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const response = await fetch('/api/' + path, options);
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail;
    const message = Array.isArray(detail) ? detail.map(e=>e.field.replace('body.','') + ' — ' + e.message).join(' ') : detail;
    throw Object.assign(new Error(message || 'Request failed (' + response.status + ').'), {status:response.status});
  }
  return response.json();
}
const path = (suffix, id = run.run_id) => 'runs/' + id + '/' + suffix;
function fail(error) {
  pause();
  $('error').firstElementChild.textContent = error.message + ' Check the local service and retry.';
  $('error').hidden = false;
}
function pause() {
  playing = false;
  clearTimeout(timer);
  controls();
}
function controls() {
  $('scenario').disabled = busy || !run;
  if (!run) return;
  const done = run.cursor >= run.fixture_frame_count;
  const play = $('play');
  play.hidden = $('step').hidden = $('speed').hidden = !run.fixture_frame_count;
  play.replaceChildren(icon(playing?'pause':'play'), playing?'Pause':done?'Replay':run.cursor?'Resume':'Start');
  play.disabled = !run.fixture_frame_count || (busy && !playing);
  for (const secondary of all('.secondary-play')) {
    secondary.hidden = play.hidden;
    secondary.disabled = play.disabled;
    secondary.replaceChildren(icon(playing?'pause':'play'),play.textContent+' · '+run.cursor+'/'+run.fixture_frame_count);
  }
  $('step').disabled = busy || done;
  $('reset').disabled = $('add').disabled = busy;
  $('compose').disabled = busy || composing;
  $('speed').disabled = !run.fixture_frame_count;
  $('status').textContent = reviewing?'Review':playing?'Playing':!run.cursor?'Ready':done?'Indexed':'Paused';
  $('status').className = 'status ' + (reviewing?'review':playing?'playing':'');
  $('progress').textContent = run.fixture_frame_count && run.cursor <= run.fixture_frame_count ?
    pad(run.cursor) + ' / ' + pad(run.fixture_frame_count) : run.cursor + ' indexed';
}
async function fresh(scenario) {
  const created = await api('runs',{scenario_id:scenario});
  return created.run_id;
}
async function sync(id) {
  const data = await api(path('dashboard',id));
  if (run?.run_id !== id || run.cursor !== data.cursor) {
    summaryRevision++;
    composed = null;
    composing = false;
  }
  if (run?.run_id !== id) {
    reviewing = null;
    filters = {};
    $('filters').reset();
    $('event-search').value = '';
    $('kind').value = 'all';
    $('question').value = '';
    hideAnswer();
    $('detail').close();
    detailRevision++;
    archiveRevision++;
    $('results').replaceChildren();
  }
  run = data;
  $('question').placeholder = run.ai_enabled ? 'Ask about synthetic evidence · AI assisted…' : 'Ask about objects, visits or alerts…';
  $('question').title = run.ai_enabled ?
    'Synthetic questions only. Groq may interpret conversational wording. Answers come from this run.' :
    'Search processed evidence with local rules.';
  const incident = $('detail').dataset.incident;
  if ($('detail').open && incident && run.alerts.some(a=>a.alert_id===incident)) incidentDetail(incident);
  sessionStorage.setItem(sessionKey,id);
  $('scenario').value = run.scenario_id;
  $('loading').hidden = $('error').hidden = true;
  redraw();
}
async function change(action) {
  if (busy) return;
  busy = true;
  controls();
  try {
    await action();
  } catch(error) {
    if (run) $('scenario').value = run.scenario_id;
    fail(error);
  } finally {
    busy = false;
    controls();
  }
}
async function initialize() {
  pause();
  await change(async () => {
    scenarios = await api('scenarios');
    $('scenario').replaceChildren(...scenarios.map(s=>new Option(s.title,s.scenario_id)));
    const saved = sessionStorage.getItem(sessionKey);
    if (saved) {
      try { await sync(saved); return; }
      catch(error) { if (error.status !== 404) throw error; }
    }
    await sync(await fresh(scenarios.find(s=>s.scenario_id==='routine')?.scenario_id || scenarios[0].scenario_id));
  });
}
function switchRun(id) {
  pause();
  change(async () => sync(await fresh(id)));
}
async function advance() {
  clearTimeout(timer);
  await change(async () => {
    if (run.cursor >= run.fixture_frame_count) await sync(await fresh(run.scenario_id));
    await api(path('step'),{expected_cursor:run.cursor});
    await sync(run.run_id);
    if (run.cursor >= run.fixture_frame_count) pause();
  });
  if (playing) timer = setTimeout(advance,1800 / Number($('speed').value));
}

function showTab(name) {
  view = name;
  all('[data-tab]').forEach(tab => {
    if (tab.dataset.tab === view) tab.setAttribute('aria-current','page');
    else tab.removeAttribute('aria-current');
  });
  hideAnswer();
  if (run) redraw();
  window.scrollTo(0,0);
}
function redraw() {
  for (const id of ['surveillance','intelligence','archive']) $(id).hidden = id !== view;
  $('alert-count').textContent = run.active_alerts.length;
  $('alert-count').hidden = !run.active_alerts.length;
  controls();
  if (view === 'surveillance') {
    showFrame(reviewing || run.latest_frame);
    renderInsights();
    renderTimeline();
  } else if (view === 'intelligence') {
    renderSummary();
    renderEvents();
  } else {
    $('timezone').textContent = run.property_timezone + ' · UTC' + offset();
    archive(false);
  }
}
function showOrigin(id,source) {
  const labels = {ai_composed:'AI-composed · verified facts',ai_interpreted:'AI-interpreted · local evidence',
    deterministic:'Rule-based',fallback:'Rule-based · AI fallback'};
  $(id).textContent = labels[source] || '';
  $(id).dataset.ai = String(source === 'ai_composed' || source === 'ai_interpreted');
}
function renderSummary() {
  const result = composed || run.summary;
  $('summary').textContent = result.summary;
  $('summary-refs').replaceChildren(...references(result.evidence));
  $('summary-refs').parentElement.hidden = !run.cursor;
  $('compose').hidden = !run.ai_enabled || !run.cursor || result.source === 'ai_composed';
  $('compose').disabled = composing || busy;
  $('compose').textContent = composing ? 'Composing…' : 'Generate AI summary';
  showOrigin('summary-source',run.cursor ? result.source || 'deterministic' : '');
}
async function composeSummary() {
  if (!run?.cursor || composing || busy) return;
  pause();
  composing = true;
  const revision = ++summaryRevision;
  renderSummary();
  try {
    const result = await api(path('summary'),{});
    if (revision === summaryRevision && result.cursor === run.cursor) composed = result;
  } catch {
    if (revision === summaryRevision) composed = {...run.summary,source:'fallback'};
  } finally {
    if (revision === summaryRevision) {
      composing = false;
      renderSummary();
    }
  }
}
function showFrame(frame) {
  $('latest').hidden = !reviewing;
  $('clock').textContent = frame ? stamp(frame.timestamp) : '';
  $('frame').disabled = !frame;
  $('frame').textContent = frame ? frameName(frame.frame_id) : 'Standby';
  $('frame').onclick = () => frameDetail(frame.frame_id);
  $('caption').textContent = frame?.caption || (run.fixture_frame_count?'Start replay or step through the synthetic frames.':'Add a synthetic frame to begin.');
  $('telemetry').replaceChildren(...metrics(frame?.telemetry));
  $('objects-title').textContent = frame ? frameName(frame.frame_id) + ' observations' : 'Observations';
  const items = frame?.observations || [];
  $('objects').replaceChildren(...items.map(obs=>observation(obs,frame)));
  if (!items.length) $('objects').append(empty(frame?'No supported observations in this frame.':'Waiting for the first processed frame.'));
  $('zones').replaceChildren();
  for (const zone of run.zones) {
    const points = anchors[zone];
    if (!points) continue;
    const local = items.filter(o => o.object_zone === zone);
    const drone = frame?.telemetry.drone_zone === zone;
    const marker = button(zone,'zone',()=>zoneDetail(zone,frame,local));
    if (points[1]>70) marker.classList.add('lower');
    marker.style.left = points[0] + '%';
    marker.style.top = points[1] + '%';
    if (drone) {
      marker.classList.add('drone');
      const droneMark = el('span','drone-icon','Drone');
      droneMark.prepend(icon('drone'));
      marker.append(droneMark);
    }
    if (local.length) {
      marker.classList.add('occupied');
      const tokens = el('span','tokens');
      const first = local[0];
      const tag = el('span','tag',(first.track_id || first.object_type) + (local.length>1?' +'+(local.length-1):''));
      tag.prepend(icon(first.object_type));
      tokens.append(tag);
      marker.append(tokens);
    }
    marker.title = 'Inspect ' + zone;
    $('zones').append(marker);
  }
}
function metrics(t) {
  const values = [
    ['location','Drone zone',t?.drone_zone,''],['height','Altitude',t?.altitude_m,' m'],
    ['speed','Speed',t?.speed_mps,' m/s'],['compass','Heading',t?.heading_deg,'°'],['battery','Battery',t?.battery_pct,'%']
  ];
  return values.map(([symbol,title,value,unit])=>{
    const metric = el('div','metric');
    const label = el('small','',title);
    label.prepend(icon(symbol));
    metric.append(label,el('strong','',value == null?'—':value + unit));
    return metric;
  });
}
function observation(obs,frame,inspect=true) {
  const row = inspect ? button('','item',()=>frameDetail(frame.frame_id)) : el('div','item');
  const copy = el('span');
  copy.append(el('strong','',obs.descriptor + (obs.track_id ? ' · '+obs.track_id : '')),
    el('span','muted',[obs.action,obs.object_zone || 'Zone unknown',!obs.track_id && obs.object_type!=='smoke'?'Track unknown':''].filter(Boolean).join(' · ')));
  if (inspect && !reviewing && obs.track_id) {
    const track = run.tracks.find(t=>t.track_id===obs.track_id && t.last_seen.frame_id===frame.frame_id);
    const presence = run.presence.find(p=>p.track_id===obs.track_id);
    if (presence) copy.append(el('span','accent',presence.duration_seconds + ' s continuous · ' + run.loiter_seconds + ' s threshold'));
    else if (track?.visit_count) copy.append(el('span','accent',track.visit_count + (track.visit_count===1?' visit':' visits') + ' · first seen ' + time(track.first_seen.timestamp)));
  }
  row.append(icon(obs.object_type),copy);
  return row;
}
function renderInsights() {
  const panel = $('insights');
  const alerts = run.active_alerts.length ? run.active_alerts : run.alerts.slice(-1);
  panel.replaceChildren();
  panel.classList.toggle('multiple', alerts.length>1);
  const prioritized = alerts.slice().sort((a,b)=>Number(b.severity==='HIGH')-Number(a.severity==='HIGH'));
  for (const alert of prioritized) {
    const active = alert.status==='active';
    const card = button('','incident ' + (active?alert.severity.toLowerCase():'ended'),()=>incidentDetail(alert.alert_id));
    card.append(el('span','severity '+alert.severity,alert.severity + ' · ' + recordStatus(alert)),
      el('strong','',titles[alert.rule_id] + ' ↗'),
      el('small','wrap',alert.rule_id+' · '+time(alert.triggered_at)+' · '+alert.zone+' · '+frameName(alert.frame_id)));
    if (alert===prioritized[0]) {
      card.append(el('span','wrap',active?alert.reason:alert.resolution.reason),
        el('span','muted',active?alert.recommendation:closureNote(alert)));
    }
    panel.append(card);
  }
  if (!alerts.length) {
    const quiet = el('div','quiet');
    const repeat = run.events.findLast(e=>e.kind==='repeat_visit');
    quiet.append(icon('shield'),el('strong','','No alerts yet'),el('p','',run.cursor?'No alert thresholds reached in the processed frames.':'Start the patrol to monitor activity and safety conditions.'));
    panel.append(quiet);
    if (repeat) panel.append(button(repeat.message,'incident ended',()=>eventDetail(repeat)));
  }
}
function closureNote(alert) {
  return alert.rule_id === 'R3' ? 'Telemetry exceeded the recovery threshold.' : 'Physical conditions remain unverified.';
}
function review(frame) {
  reviewing = frame;
  showTab('surveillance');
}
function eventRow(event, compact) {
  const incident = run.alerts.find(a=>a.alert_id===event.alert_id);
  const action = () => {
    if (incident) incidentDetail(incident.alert_id);
    else if (compact) seek(event.frame_id);
    else eventDetail(event);
  };
  const row = button('','row',action);
  let message = event.message;
  if (incident) {
    const explanation = event.kind==='alert_opened' && incident.resolution ?
      'Triggered at '+time(incident.triggered_at)+' · ended at '+time(incident.resolved_at) : message;
    message = titles[incident.rule_id] + ' · ' + recordStatus(incident) + ' — ' + explanation;
  }
  const clock = el('time','',time(event.timestamp));
  clock.title = stamp(event.timestamp);
  row.append(clock,el('span','severity '+event.severity,event.severity),el('span','event-message',message),
    el('span','zone-text wrap',event.zone || '—'),el('small','',frameName(event.frame_id)));
  return row;
}
function renderTimeline() {
  const rail = $('rail');
  const current = reviewing?.frame_id || run.cursor;
  rail.replaceChildren();
  const total = Math.max(run.fixture_frame_count,run.cursor);
  const refs = run.summary.evidence;
  const times = refs.map(ref=>Date.parse(ref.timestamp));
  const averageGap = (times.at(-1)-times[0]) / (times.length-1);
  for(let id=1;id<=total;id++) {
    if (id > run.cursor) {rail.append(el('span'));continue;}
    const ref = refs[id-1];
    const item = button('',id===current?'chosen':'',()=>seek(id));
    // Use measured intervals only on the processed portion of the rail.
    if (id>1 && averageGap>0) item.style.flexGrow = (times[id-1]-times[id-2])/averageGap;
    const alert = run.alerts.find(a=>a.frame_id===id);
    if (alert) item.classList.add('flag',alert.severity);
    item.title = frameName(id)+' · '+stamp(ref.timestamp)+(alert?' · '+alert.severity:'');
    item.setAttribute('aria-label',item.title);
    rail.append(item);
  }
  if (!total) rail.append(el('span'));
  if (rail.scrollWidth>rail.clientWidth && current) rail.scrollLeft = rail.children[current-1].offsetLeft - rail.offsetLeft - rail.clientWidth/2;
  $('first-time').textContent = run.cursor?time(run.summary.evidence[0].timestamp):'—';
  $('last-time').textContent = run.cursor?'Latest '+time(run.latest_frame.timestamp):'—';
  $('compression').textContent = run.fixture_frame_count?'Compressed replay':'Custom input';
  $('recent').replaceChildren(...run.events.slice(-8).reverse().map(e=>eventRow(e,true)));
  if (!run.events.length) $('recent').append(empty('No activity recorded yet.'));
}
function renderEvents() {
  const kind = $('kind').value;
  const term = $('event-search').value.trim().toLowerCase();
  const events = run.events.filter(event=>{
    const alert = run.alerts.find(a=>a.alert_id===event.alert_id);
    if (kind==='activity' && alert) return false;
    if (['closed','active'].includes(kind) && (event.kind!=='alert_opened' || alert?.status!==(kind==='closed'?'resolved':'active'))) return false;
    if (['WARNING','HIGH'].includes(kind) && event.severity!==kind) return false;
    return [event.message,event.track_id,event.zone,event.severity,event.rule_id,titles[event.rule_id],event.kind,
      alert && recordStatus(alert),stamp(event.timestamp)].join(' ').toLowerCase().includes(term);
  });
  $('event-list').replaceChildren(...events.reverse().map(e=>eventRow(e,false)));
  if (!events.length) $('event-list').append(empty(run.cursor?'No matching events.':'Process a frame to see activity.'));
}
function detail(title,...content) {
  $('detail-heading').textContent = title;
  $('detail-body').replaceChildren(...content);
  if (!$('detail').open) $('detail').showModal();
  $('detail').scrollTop = 0;
}
function references(refs) {
  return refs.map(ref=>{
    const link = button(frameName(ref.frame_id)+' · '+time(ref.timestamp),'ref',()=>frameDetail(ref.frame_id));
    link.title = stamp(ref.timestamp);
    return link;
  });
}
function evidence(refs) {
  const section = el('div');
  const links = el('div','refs');
  links.append(...references(refs));
  section.append(el('h3','','Source frames'),links);
  return section;
}
function incidentDetail(id) {
  const a = run.alerts.find(alert=>alert.alert_id===id);
  const nodes = [
    el('span','severity '+a.severity,a.rule_id+' · '+a.severity+' · '+recordStatus(a)),
    el('small','wrap',a.zone+' · '+stamp(a.triggered_at)),el('p','',a.reason),
    el('h3','','Operator action'),el('p','',a.recommendation)
  ];
  if (a.resolution) nodes.push(el('h3','',ended(a)+' · '+stamp(a.resolved_at)),
    el('p','',a.resolution.reason+' '+closureNote(a)));
  nodes.push(evidence(a.evidence));
  detail(titles[a.rule_id],...nodes);
  $('detail').dataset.incident = id;
}
function eventDetail(event) {
  detail('Activity detail',el('small','',stamp(event.timestamp)),
    el('p','',event.message),evidence(event.evidence));
}
function zoneDetail(zone,frame,items) {
  const content = [];
  if (frame) {
    content.push(el('small','',frameName(frame.frame_id)+' · '+stamp(frame.timestamp)));
    if (frame.telemetry.drone_zone===zone) content.push(el('p','accent','Drone telemetry places the drone here.'));
    content.push(...items.map(obs=>observation(obs,frame)));
    if (!items.length) content.push(el('p','muted','No object observation mapped here in this frame.'));
    content.push(evidence([frame]));
  } else content.push(el('p','muted','Start processing to inspect observations in this zone.'));
  detail(zone,...content);
}
async function seek(id,inspect=false) {
  const revision = ++detailRevision;
  if (inspect) {
    delete $('detail').dataset.incident;
    detail(frameName(id),el('p','muted','Loading evidence…'));
  }
  try {
    const frame = await api(path('frames/'+id));
    if (revision !== detailRevision) return;
    if (!inspect) {review(frame);return;}
    const data = el('div','metrics');
    data.append(...metrics(frame.telemetry));
    const nodes = [el('small','',stamp(frame.timestamp)+' · '+frame.source),
      el('p','',frame.caption),data,el('h3','','Extracted observations')];
    if (!frame.observations.length) nodes.push(el('p','muted','No supported observations.'));
    nodes.push(...frame.observations.map(o=>observation(o,frame,false)));
    nodes.push(button('Review on site map','primary',()=>{$('detail').close();review(frame);}));
    detail(frameName(id),...nodes);
  } catch(error) {
    if (revision !== detailRevision) return;
    if (inspect) detail(frameName(id),el('p','invalid',error.message),button('Retry','',()=>frameDetail(id)));
    else fail(error);
  }
}
function frameDetail(id) {seek(id,true);}
function resultRow(frame) {
  const row = button('','row result',()=>frameDetail(frame.frame_id));
  const when = el('span');
  when.append(el('strong','accent mono',frameName(frame.frame_id)),el('span','muted mono',localTime(frame.timestamp).replace('T',' ')));
  const obs = frame.observations.map(o=>[o.object_type,o.track_id,o.action,o.object_zone || 'Zone unknown'].filter(Boolean).join(' · '));
  const t = frame.telemetry;
  row.append(when,el('span','',frame.caption),el('span','muted',obs.join(' / ') || 'No observations'),
    el('span','flight muted','Drone · '+t.drone_zone+' · '+t.altitude_m+' m · '+t.speed_mps+' m/s · '+t.heading_deg+'° · '+t.battery_pct+'%'));
  return row;
}
async function archive(more) {
  const revision = ++archiveRevision;
  const status = $('archive-status');
  $('interval').hidden = true;
  if (filters.start && filters.end && Date.parse(filters.start)>Date.parse(filters.end)) {
    status.textContent='Start time must be at or before end time.';
    $('results').replaceChildren();
    $('more').hidden=true;
    return;
  }
  const count = more?shown+25:Math.max(25,shown);
  const start = more ? shown : 0;
  status.textContent = 'Searching…';
  $('more').disabled = true;
  try {
    const results = [];
    let total;
    do {
      const params = new URLSearchParams({...filters,limit:Math.min(100,count-start-results.length),offset:start+results.length});
      const page = await api(path('frames?'+params));
      if (revision !== archiveRevision) return;
      total = page.total;
      results.push(...page.items);
    } while (start + results.length < Math.min(count,total));
    if (!more) $('results').replaceChildren();
    $('results').append(...results.map(resultRow));
    shown = start+results.length;
    status.textContent = total ? 'Showing '+shown+' of '+total+' processed frames' : run.cursor?'No frames match these filters.':'Process a frame to populate the archive.';
    $('more').hidden = shown >= total;
    $('interval').hidden = !run.cursor || !(filters.start || filters.end);
  } catch(error) {
    if (revision !== archiveRevision) return;
    status.replaceChildren(el('span','invalid',error.message+' '),button('Retry','',()=>archive(more)));
    if (!more) $('results').replaceChildren();
    $('more').hidden = true;
  } finally {
    if (revision === archiveRevision) $('more').disabled=false;
  }
}
function applyFilters() {
  const params = {};
  for (let [key,value] of new FormData($('filters'))) {
    if (!value.trim()) continue;
    if (key==='start' || key==='end') value=siteTime(value);
    params[key]=value.trim();
  }
  filters=params;
  shown=0;
  archive(false);
}
function hideAnswer() {
  answerRevision++;
  $('answer').hidden=true;
  $('examples').setAttribute('aria-expanded','false');
}
function openAnswer(title) {
  $('answer-heading').textContent=title;
  showOrigin('answer-source','');
  $('answer').hidden=false;
  $('examples').setAttribute('aria-expanded','true');
  $('reply').replaceChildren();
  const vehicle = run?.tracks.find(t=>['truck','car','vehicle'].includes(t.object_type));
  const samples = ['What objects were seen?', 'What alerts were raised?', 'Summary'];
  if (vehicle) samples.push('How many visits for '+vehicle.track_id+'?');
  if (run?.ai_enabled) samples.push('Are any warnings still open?');
  $('suggestions').replaceChildren(...samples.map(text=>button(text,'',()=>{$('question').value=text;ask();})));
}
async function ask(interval = null) {
  if (!run) return;
  const question = $('question').value.trim();
  if (!question) return;
  const revision = ++answerRevision;
  openAnswer(interval?'Activity in selected time range':run.cursor?'Analyst · '+frameName(run.cursor):'Ask analyst');
  $('reply').textContent='Checking processed evidence…';
  try {
    const result = await api(path('ask'),{question,...interval});
    if (revision !== answerRevision) return;
    showOrigin('answer-source',result.source);
    if (result.intent === 'summary' && result.cursor === run.cursor && result.source === 'ai_composed') {
      composed = {...result,summary:result.answer};
      renderSummary();
    }
    if (result.cursor && !interval) $('answer-heading').textContent = 'Analyst · '+frameName(result.cursor);
    $('reply').replaceChildren(el('p','',result.answer));
    if (result.evidence.length) $('reply').append(evidence(result.evidence));
  } catch(error) {
    if (revision === answerRevision) $('reply').textContent=error.message;
  }
}
function openCustom() {
  pause();
  const form = $('custom-form');
  const separate = run.cursor<run.fixture_frame_count || run.cursor>=run.max_frames;
  form.reset();
  form.dataset.separate = separate;
  $('mode').textContent = separate?'Submitting starts a fresh custom run. The current run stays in the archive database.':'Append to this run with a timestamp later than the last processed frame.';
  $('submit-frame').textContent = separate?'Start custom run & process':'Process frame';
  $('form-error').textContent = '';
  const telemetry = run.latest_frame?.telemetry;
  form.elements.drone_zone.replaceChildren(...run.zones.map(zone=>new Option(zone,zone)));
  const next = run.latest_frame?Date.parse(run.latest_frame.timestamp)+10000:Date.now();
  form.elements.timestamp.value = localTime(next)+offset();
  const defaults = {altitude_m:20,speed_mps:0,heading_deg:0,battery_pct:100};
  for (const [key,value] of Object.entries(defaults)) form.elements[key].value=telemetry?.[key]??value;
  if (run.zones.includes(telemetry?.drone_zone)) form.elements.drone_zone.value = telemetry.drone_zone;
  $('custom').showModal();
}
async function submitCustom() {
  const form = $('custom-form');
  if (busy) return;
  const {timestamp,caption,...telemetry} = Object.fromEntries(new FormData(form));
  for (const key in telemetry) if (key !== 'drone_zone') telemetry[key] = Number(telemetry[key]);
  const separate = form.dataset.separate==='true';
  if (!caption.trim()) { $('form-error').textContent='Enter a synthetic description.';return; }
  if (!Number.isFinite(Date.parse(timestamp)) || !/(Z|[+-]\d{2}:\d{2})$/.test(timestamp)) {
    $('form-error').textContent='Enter an ISO timestamp including seconds and a UTC offset.';
    return;
  }
  if (!separate && run.latest_frame && (timestamp===run.latest_frame.timestamp ||
      Date.parse(timestamp) < Date.parse(run.latest_frame.timestamp))) {
    $('form-error').textContent='Frame time must be strictly later than the most recent processed frame.';
    return;
  }
  busy=true;
  controls();
  $('submit-frame').disabled=true;
  $('form-error').textContent = 'Processing…';
  try {
    if (separate && !form.dataset.pending) form.dataset.pending = await fresh('custom');
    const id = separate?form.dataset.pending:run.run_id;
    await api(path('frames',id),{timestamp,caption,telemetry,expected_cursor:separate?0:run.cursor});
    reviewing=null;
    await sync(id);
    $('custom').close();
  } catch(error) {
    $('form-error').textContent = error.message;
  } finally {
    busy=false;
    $('submit-frame').disabled=false;
    controls();
  }
}

all('[data-icon]').forEach(node=>node.prepend(icon(node.dataset.icon)));
all('[data-tab],[data-go]').forEach(node=>node.onclick=()=>showTab(node.dataset.tab || node.dataset.go));
$('scenario').onchange = event=>switchRun(event.target.value);
$('reset').onclick = ()=>switchRun(run.scenario_id);
$('play').onclick = () => {
  if (playing) {pause();return;}
  reviewing=null;
  playing=true;
  advance();
};
all('.secondary-play').forEach(node=>node.onclick=$('play').onclick);
$('step').onclick = () => {pause();reviewing=null;advance();};
$('retry').onclick = initialize;
$('latest').onclick = ()=>{reviewing=null;redraw();};
$('add').onclick = ()=>{delete $('custom-form').dataset.pending;openCustom();};
$('custom-form').onsubmit = e=>{e.preventDefault();submitCustom();};
$('custom').oncancel=e=>{if(busy)e.preventDefault();};
all('dialog .close').forEach(node=>node.onclick=()=>{
  if (node.closest('dialog')!==$('custom') || !busy) node.closest('dialog').close();
});
$('detail').onclose=()=>{detailRevision++;delete $('detail').dataset.incident;};
$('event-search').oninput=renderEvents;
$('kind').onchange=renderEvents;
$('filters').onsubmit=e=>{e.preventDefault();applyFilters();};
$('filters').onreset=()=>{filters={};shown=0;if(view==='archive' && !busy)archive(false);};
$('more').onclick=()=>archive(true);
$('interval').onclick=()=>{
  $('question').value='What happened?';
  ask({start:filters.start,end:filters.end});
};
$('ask').onsubmit=e=>{e.preventDefault();ask();};
$('compose').onclick=composeSummary;
$('examples').onclick=()=>{if ($('answer').hidden)openAnswer('Suggested questions');else hideAnswer();};
$('answer').querySelector('.close').onclick=hideAnswer;
document.addEventListener('keydown',e=>{if(e.key==='Escape' && !document.querySelector('dialog[open]')) hideAnswer();});
drawSite($('site'));
initialize();
