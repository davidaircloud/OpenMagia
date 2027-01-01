let magiaWorkspace='timeline';
const savedTheme=localStorage.getItem('openmagiaTheme')||'dark';document.documentElement.dataset.theme=['dark','light','studio'].includes(savedTheme)?savedTheme:'dark';
/* OpenMagia NLE — app.js
   Browser video editor: canvas playback compositor, multi-track timeline,
   media bin, inspector, generation, RAM monitor, export. No dependencies. */

const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const div = (cls) => { const d = document.createElement('div'); if (cls) d.className = cls; return d; };
let LANE_OFFSET = clamp(parseFloat(localStorage.getItem('openmagia-lane-header-width')) || 128, 96, 320);

/* ---------------- state ---------------- */
let state = null;
let engine = null;
let sel = null;            // {type:'clip'|'media', id}
let selectedKeyframe = null; // {clipId, pointId}, shared by timeline and inspector
let revealSelectedKeyframe = false; // one-shot reveal after explicit timeline selection
let selectedTransition = null; // {clipId, transitionId}
let pxPerSec = 100;
// The editable canvas is intentionally longer than its content and grows as
// the user approaches its right edge. Export duration remains timelineEnd().
let timelineViewSeconds = 0;
let timelineExtendFrame = 0;
let playTime = 0;
let playing = false;
let loop = localStorage.getItem('openmagia-loop') === 'true';
let programWindow = null;
let globalMute = false;
let lastNow = 0;
let rafId = 0;
let pool = null;           // offscreen container for media elements
let drag = null;           // active timeline drag
let charMediaIds = [];
let charEditId = null;
let promptTemplates = [];
let selectedTemplate = null;
let guideAnswers = {};
let hubView = 'editor';
let settingsModelFingerprint = '';
const pendingModelUpdateNotices = new Set();
let modelUninstallState = null;
let modelLicenseState = null;
let assetFilter = 'all';
let skillFilter = 'all';
let skillTypeFilter = 'all';
let assetProjectFilter = 'all';
let assetLibraryState = { assets: [], projects: [] };
let assetLibraryLoaded = false;
let assetLibraryRequest = 0;
let dragTrack = null;
let inspectorTab = 'inspect';
let inspectorClipTab = 'clip';
const expandedTextStyles=new Set();
let effectPreviewRaf = 0;
let activePromptSkill = null;
let selectedPickerItem = null;
let refineMode = 'scene';
let storyboardRefineTarget = null;
let sourceSelection = null;
let pendingSourceFrame = 'last';
let generationSubmitting = false;
let storyboardDraft = null;
let storyboardProjectSlug = null;
let storyboardSaveTimer = 0;
let storyboardSubmitting = false;
let continuityAuditPending = false;
let continuityAuditState = null;
let storyboardPickerState = null;
let magiaCard = null;
let appliedLayoutSlug = null;
let layoutSaveTimer = 0;
let refreshPromise = null;
let refreshTimer = 0;
// Project polling must not replace the clip object while an inspector control
// is actively editing it. Otherwise the thumb and preview jump back to the
// last server value before pointer release can commit the change.
let inspectorControlActive = false;
let clipSavePending = 0;
let clipMutationEpoch = 0;
let pluginCatalog = [];
let bundledPlugins = [];
let pluginTab = 'installed';
let activePlugin = null;
let pluginGenerationSnapshot = new Map();
const pluginBackgroundFrames = new Map();

function layoutStorageKey(){return 'openmagia-layout-'+((state&&state.slug)||'default');}
function collectProjectLayout(){
  const bodyStyle=getComputedStyle(document.body),footer=$('#timeline'),prompt=$('#genPrompt'),style=$('#genStyle');
  return {media_width:parseFloat(bodyStyle.getPropertyValue('--media-w'))||250,inspector_width:parseFloat(bodyStyle.getPropertyValue('--inspector-w'))||330,timeline_height:footer?footer.offsetHeight:230,timeline_maximized:!!(footer&&footer.classList.contains('maximized')),timeline_zoom:pxPerSec,lane_header_width:LANE_OFFSET,prompt_height:prompt?prompt.offsetHeight:150,style_height:style?style.offsetHeight:72,inspector_clip_tab:inspectorClipTab};
}
function applyProjectLayout(){
  if(!state||!state.slug||appliedLayoutSlug===state.slug)return;timelineViewSeconds=0;let local={};try{local=JSON.parse(localStorage.getItem(layoutStorageKey())||'{}')}catch(_){}const layout={...(state.ui_layout||{}),...local};
  if(Number.isFinite(+layout.media_width))document.body.style.setProperty('--media-w',clamp(+layout.media_width,180,420)+'px');
  if(Number.isFinite(+layout.inspector_width))document.body.style.setProperty('--inspector-w',clamp(+layout.inspector_width,280,520)+'px');
  if(Number.isFinite(+layout.timeline_height))document.body.style.setProperty('--timeline-h',clamp(+layout.timeline_height,250,window.innerHeight*.8)+'px');
  if(Number.isFinite(+layout.timeline_zoom)){pxPerSec=clamp(+layout.timeline_zoom,5,400);syncZoomUi();}
  if(Number.isFinite(+layout.lane_header_width)){LANE_OFFSET=clamp(+layout.lane_header_width,96,320);document.body.style.setProperty('--lane-head-w',LANE_OFFSET+'px');}
  if(['clip','transform','color','animate','transitions','effects'].includes(layout.inspector_clip_tab))inspectorClipTab=layout.inspector_clip_tab;
  const footer=$('#timeline');if(footer)footer.classList.toggle('maximized',!!layout.timeline_maximized);const maxBtn=$('#tlMaxBtn');if(maxBtn)maxBtn.classList.toggle('on',!!layout.timeline_maximized);if($('#tlMaxLabel'))$('#tlMaxLabel').textContent=layout.timeline_maximized?'Collapse':'Expand';
  if(Number.isFinite(+layout.prompt_height)&&$('#genPrompt'))$('#genPrompt').style.height=clamp(+layout.prompt_height,150,window.innerHeight*.7)+'px';if(Number.isFinite(+layout.style_height)&&$('#genStyle'))$('#genStyle').style.height=clamp(+layout.style_height,72,window.innerHeight*.5)+'px';appliedLayoutSlug=state.slug;
}
function saveProjectLayout(){if(!state||!state.slug)return;const layout=collectProjectLayout();state.ui_layout=layout;localStorage.setItem(layoutStorageKey(),JSON.stringify(layout));clearTimeout(layoutSaveTimer);layoutSaveTimer=setTimeout(()=>api('/api/project',{method:'POST',body:{ui_layout:layout}}).catch(()=>{}),220);}

let SKILL_CATALOG = [];
let SKILL_CATALOG_ERRORS = [];
let ENGINE_SKILLS = [];
let pendingModelTab = '';
let skillCatalogPromise = null;
async function loadSkillCatalog(force=false){
  if(SKILL_CATALOG.length&&!force)return SKILL_CATALOG;
  if(!skillCatalogPromise)skillCatalogPromise=api('/api/skills').then(result=>{SKILL_CATALOG=result.skills||[];ENGINE_SKILLS=result.engines||[];SKILL_CATALOG_ERRORS=result.errors||[];return SKILL_CATALOG;}).catch(error=>{SKILL_CATALOG_ERRORS=['Skills could not be loaded: '+error.message];return SKILL_CATALOG;}).finally(()=>{skillCatalogPromise=null;});
  return skillCatalogPromise;
}
function customSkills(){try{return JSON.parse(localStorage.getItem('openmagia-custom-skills')||'[]');}catch(_){return [];}}
function saveCustomSkills(skills){localStorage.setItem('openmagia-custom-skills',JSON.stringify(skills));}

const videoEls = {};
const audioEls = {};
const audioGains = {};
const waveformCache = {};
let audioContext = null;
let activeAudioIds = new Set();

/* ---------------- api ---------------- */
async function api(path, opts = {}) {
  const o = { method: opts.method || 'GET', headers: {} };
  if (opts.raw) { o.body = opts.raw; }
  else if (opts.body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(opts.body); }
  if (opts.headers) Object.assign(o.headers, opts.headers);
  const r = await fetch(path, o);
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) { const error=new Error((data && data.error) || ('HTTP ' + r.status));error.status=r.status;error.data=data;throw error; }
  return data;
}

const colorPreviews=new Map();
let lastProjectResponse = null;
let timelineEditPending = 0;
async function refresh(force = false) {
  // Mutations that must verify newly persisted state cannot reuse a GET that
  // began before the mutation. Wait for that stale request, then issue a new
  // one. Background polling continues to coalesce ordinary refreshes.
  if(refreshPromise){
    if(!force)return refreshPromise;
    try{await refreshPromise;}catch(_){}
  }
  refreshPromise=(async()=>{try {
    const mutationEpochAtStart=clipMutationEpoch;
    const inspectorWasBusy=inspectorControlActive||clipSavePending>0||timelineEditPending>0||!!dragMedia;
    const s = await api('/api/state');
    // A response requested before or during an inspector mutation may contain
    // the previous clip value. Never allow it to replace the live preview.
    if(inspectorWasBusy||inspectorControlActive||clipSavePending>0||timelineEditPending>0||dragMedia||mutationEpochAtStart!==clipMutationEpoch)return;
    // A skill catalog problem must never prevent the editor from loading.
    await loadSkillCatalog();
    if(inspectorControlActive||clipSavePending>0||timelineEditPending>0||dragMedia||mutationEpochAtStart!==clipMutationEpoch)return;
    engine = s.engine || {}; delete s.engine;
    const snapshot = JSON.stringify(s);
    if (!force && state && lastProjectResponse === snapshot && hubView === 'editor') return;
    lastProjectResponse = snapshot;
    state = s;
    applyProjectLayout();
    if ($('#undoBtn')) $('#undoBtn').disabled = !engine.can_undo;
    if (playTime > timelineEnd()) playTime = timelineEnd();
    // Preload only media that is actually used by the timeline. Preloading the
    // entire bin creates duplicate video decoders (especially for generated
    // sheet outputs) and can exhaust Safari's media process.
    const timelineClipIds=new Set(state.tracks.flatMap(t=>t.clips.map(c=>c.id)));
    const timelineMediaIds = new Set((state.tracks || []).flatMap(t =>
      (t.clips || []).map(c => c.mediaId).filter(Boolean)));
    // Release decoders for media that left the timeline. Safari has a much
    // lower practical decoder ceiling than Chromium, so retaining old hidden
    // elements eventually makes a healthy page appear blank or unresponsive.
    for(const id of Object.keys(videoEls))if(!timelineMediaIds.has(videoEls[id].dataset.mediaId||id)||(videoEls[id].dataset.clipId&&!timelineClipIds.has(videoEls[id].dataset.clipId))){videoEls[id].pause&&videoEls[id].pause();videoEls[id].remove();delete videoEls[id];}
    for(const id of Object.keys(audioEls))if(!timelineMediaIds.has(audioEls[id].dataset.mediaId||id)||(audioEls[id].dataset.clipId&&!timelineClipIds.has(audioEls[id].dataset.clipId))){audioEls[id].pause();if(audioGains[id]){try{audioGains[id].disconnect();}catch(_){}}audioEls[id].remove();delete audioEls[id];delete audioGains[id];}
    for (const id of timelineMediaIds) {
      const m = state.media.find(item => item.id === id);
      if (!m || (m.status && m.status !== 'ready')) continue;
      getVideoEl(m); if (m.kind !== 'image') getAudioEl(m);
    }
    renderAll();
    publishPluginGenerationEvents();
    syncPluginBackgrounds();
    // keep the character modal's portrait grid in sync with live media
    if ($('#modal').classList.contains('on')) renderCharGrid();
    if (!playing) drawNow();
  } catch (e) { console.error('refresh', e); }finally{refreshPromise=null;}})();
  return refreshPromise;
}

function releaseMediaDecoders(){
  activeAudioIds.clear();
  for(const id of Object.keys(videoEls)){const el=videoEls[id];if(el.tagName==='Img')continue;try{el.pause();el.removeAttribute('src');el.load();}catch(_){}el.remove();delete videoEls[id];}
  for(const id of Object.keys(audioEls)){const el=audioEls[id];try{el.pause();el.removeAttribute('src');el.load();}catch(_){}if(audioGains[id]){try{audioGains[id].disconnect();}catch(_){}}el.remove();delete audioEls[id];delete audioGains[id];}
  if(audioContext&&audioContext.state!=='closed'){try{audioContext.close();}catch(_){}}audioContext=null;
}
function scheduleRefreshPoll(){
  clearTimeout(refreshTimer);refreshTimer=0;
  if(document.hidden)return;
  refreshTimer=setTimeout(async()=>{if(!inspectorControlActive&&!clipSavePending)await refresh();scheduleRefreshPoll();},1500);
}
function handleVisibilityChange(){
  if(document.hidden){clearTimeout(refreshTimer);refreshTimer=0;if(programOutputActive())return;if(playing)pause();releaseMediaDecoders();return;}
  refresh().finally(scheduleRefreshPoll);
}

/* ---------------- formatting ---------------- */
function fmtTime(s) {
  s = Math.max(0, s || 0);
  const m = Math.floor(s / 60), sec = Math.floor(s % 60), ms = Math.floor((s % 1) * 1000);
  return String(m).padStart(2, '0') + ':' + String(sec).padStart(2, '0') + '.' + String(ms).padStart(3, '0');
}
function fmtDur(s) { s = s || 0; if (s < 60) return s.toFixed(1) + 's'; const m = Math.floor(s / 60); return m + 'm ' + (s % 60).toFixed(0) + 's'; }
function fmtEstimate(s){s=Math.max(0,Math.round(+s||0));if(s<60)return '< 1 min';const m=Math.round(s/60);if(m<60)return 'about '+m+' min';const h=Math.floor(m/60),r=m%60;return 'about '+h+'h'+(r?' '+r+'m':'');}
function fmtBytes(n) { return (n / 1073741824).toFixed(1) + ' GiB'; }
function fmtTick(t, step=1) { const digits=step===.25?2:step<1?1:0; if(t<60)return t.toFixed(digits)+'s'; const m=Math.floor(t/60),s=(t%60).toFixed(digits);return m+':'+s.padStart(digits?3+digits:2,'0'); }
function fmtDate(ts) { if (!ts) return ''; const d = new Date(ts * 1000); const now = new Date(); const sameYear = d.getFullYear() === now.getFullYear(); const opt = { day: 'numeric', month: 'short' }; if (!sameYear) opt.year = 'numeric'; return d.toLocaleDateString(undefined, opt); }

/* ---------------- lookups ---------------- */
function mediaById(id) { return state.media.find(m => m.id === id); }
function trackById(id) { return state.tracks.find(t => t.id === id); }
function findClip(id) { for (const t of state.tracks) { const c = t.clips.find(c => c.id === id); if (c) return c; } return null; }
function trackOfClip(c) { return state.tracks.find(t => t.clips.some(x => x.id === c.id)); }
function clipElById(id) { return document.querySelector('.clip[data-clip="' + id + '"]'); }
function timelineEnd() {
  let end = 0;
  for (const track of state.tracks) for (const clip of track.clips) {
    const start = Number(clip.start), duration = clipDuration(clip);
    const clipEnd = start + duration;
    // A queued/deleted clip can briefly arrive without complete timing data.
    // Never let that transient record turn the entire timeline duration into
    // NaN, which used to put the empty-state layer over a valid preview.
    if (Number.isFinite(clipEnd) && Number.isFinite(duration) && duration > 0) end = Math.max(end, clipEnd);
  }
  for(const cue of captionView.cues)end=Math.max(end,cue.end);
  return end;
}
function hasVisualTimelineContent() {
  // The empty state describes whether the timeline has visual material, not
  // whether every piece of its asynchronously refreshed metadata is ready.
  // If a visual clip exists, keep this layer out of the canvas; otherwise a
  // temporary status/timing gap can cover a frame that is already displayed.
  return state.tracks.some(track => track.kind === 'video' && track.clips.length > 0);
}
function resolvedClipStart(track,movingId,desired,duration){
  desired=Math.max(0,+desired||0);duration=Math.max(.05,+duration||.05);const others=(track.clips||[]).filter(c=>c.id!==movingId),overlaps=start=>others.some(c=>start<c.start+(clipDuration(c))-.000001&&start+duration>c.start+.000001);
  if(!overlaps(desired))return desired;const candidates=[0];for(const c of others){const d=Math.max(.05,clipDuration(c));candidates.push(c.start+d,Math.max(0,c.start-duration));}return candidates.filter(start=>!overlaps(start)).sort((a,b)=>Math.abs(a-desired)-Math.abs(b-desired)||a-b)[0];
}
function niceStep(min) { const s = [0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120]; for (const x of s) if (x >= min) return x; return 120; }
function timelineCanvasEnd() {
  const scroll=$('#tlScroll'),viewportSeconds=Math.max(1,((scroll&&scroll.clientWidth)||900)-LANE_OFFSET)/pxPerSec;
  const breathingRoom=Math.max(10,viewportSeconds*.5);
  timelineViewSeconds=Math.max(timelineViewSeconds,30,viewportSeconds*2,timelineEnd()+breathingRoom);
  return timelineViewSeconds;
}
function extendTimelineCanvas() {
  const scroll=$('#tlScroll');if(!scroll||!scroll.clientWidth||hubView!=='editor'||timelineExtendFrame)return;
  const threshold=Math.max(160,scroll.clientWidth*.2);
  if(scroll.scrollLeft+scroll.clientWidth<scroll.scrollWidth-threshold)return;
  timelineExtendFrame=requestAnimationFrame(()=>{timelineExtendFrame=0;const left=scroll.scrollLeft;timelineViewSeconds+=Math.max(30,scroll.clientWidth/pxPerSec);renderTimeline();scroll.scrollLeft=left;});
}

function speedSegments(c) {
  const v=c.speed||{},a=+(v.start??1),b=+(v.end??a),left=+(v.from??c.in),right=+(v.to??c.out);
  const points=[c.in,c.out];if(a!==b)for(let i=0;i<=48;i++){const x=left+(right-left)*i/48;if(x>c.in&&x<c.out)points.push(x);}
  points.sort((x,y)=>x-y);let time=0;return points.slice(0,-1).map((x,i)=>{const y=points[i+1],position=((x+y)/2-left)/(right-left),sample=position>0&&position<1?(Math.floor(position*48)+.5)/48:clamp(position,0,1),rate=a+(b-a)*sample,length=(y-x)/rate,part={x,y,rate,time,length};time+=length;return part;});
}
function clipDuration(c){return speedSegments(c).reduce((total,p)=>total+p.length,0);}
function clipSourceTime(c,t){const parts=speedSegments(c);for(const p of parts)if(t<=p.time+p.length)return clamp(p.x+(t-p.time)*p.rate,p.x,p.y);return c.out;}
function clipTimelineTime(c,source){for(const p of speedSegments(c))if(source<=p.y)return p.time+Math.max(0,source-p.x)/p.rate;return clipDuration(c);}
function clipRate(c,t){const p=speedSegments(c).find(p=>t<p.time+p.length);return p?p.rate:(c.speed?.end||1);}
function speedField(c){
 const field=div('field');const label=document.createElement('label');label.textContent='Speed ramp';field.appendChild(label);
 for(const [key,title] of [['start','Start speed'],['end','End speed']])field.appendChild(numField(title,c.speed?.[key]??1,.125,8,.125,value=>putClip(c,{speed:{start:1,end:1,from:c.in,to:c.out,...c.speed,[key]:value}})));
 const note=document.createElement('small');note.textContent='× original speed · audio preserves pitch';field.appendChild(note);return field;
}

/* media absolute path -> served url */
function mediaUrl(m) {
  const url=mediaPathUrl(m&&m.src),version=m&&m.asset_uid;
  return url&&version?url+(url.includes('?')?'&':'?')+'v='+encodeURIComponent(version):url;
}
function mediaPathUrl(src) {
  const s = String(src || '');
  if (!s) return '';
  if (/^(?:https?:|blob:|data:)/.test(s)) return s;
  const k = Math.max(s.lastIndexOf('/uploads/'), s.lastIndexOf('/media/'));
  if (k >= 0) return s.slice(k);
  return '/' + s.replace(/^\.?\//, '');
}

/* ---------------- media elements ---------------- */
function getVideoEl(media,clipId) {
  const first=((state&&state.tracks)||[]).flatMap(track=>track.clips||[]).find(clip=>clip.mediaId===media.id);
  const key=!clipId||!first||first.id===clipId?media.id:media.id+':'+clipId;
  let el = videoEls[key];
  if (!el) {
    el = media.kind === 'image' ? document.createElement('img') : document.createElement('video');
    if (media.kind !== 'image') {
      el.muted = true; el.playsInline = true; el.preload = 'auto';
      // Setting currentTime is asynchronous. A paused canvas otherwise keeps
      // painting the previously decoded frame until some unrelated UI event
      // triggers another draw, so the frame under the playhead looks wrong.
      el.addEventListener('seeked', () => { if (!playing) drawNow(); });
    }
    el.src = mediaUrl(media);
    if (media.kind === 'image') { el.addEventListener('load', () => { if (!playing) drawNow(); }); }
    pool.appendChild(el);
    el.dataset.mediaId=media.id;
    videoEls[key] = el;
  }
  const clip=clipId?findClip(clipId):first,preview=clip&&[colorPreviews.get(clip.id),state.color_previews?.[clip.id]].find(preview=>preview&&preview.project===state.slug&&(typeof preview.color==='string'?preview.color:JSON.stringify(preview.color||{}))===JSON.stringify(clip.color||{}));
  const valid=!!preview;
  const desired=valid?preview.url:mediaUrl(media);
  if(el.dataset.previewUrl!==desired){el.src=desired;el.dataset.previewUrl=desired;}
  el.dataset.bakedColor=valid?'true':'';el.dataset.clipId=clipId||first?.id||'';
  return el;
}
// Timeline sound is scheduled sample by sample instead of played through an <audio>
// element: in Safari's engine those start late and replay the end of the last play
// once they pass through a volume control. The object answers like a media element.
const SOUND_RATE=48000,SOUND_SECONDS=10,soundStores={};
function speedChanged(clip){const speed=clip?.speed||{};return (speed.start??1)!==1||(speed.end??speed.start??1)!==1;}
function soundUrl(media,clip){
  let url='/sound/'+encodeURIComponent(media.id)+'?v='+encodeURIComponent((state?.slug||'')+'-'+(media.asset_uid||''));
  // A clip with changed speed gets its own prepared sound, with the pitch kept as in the export.
  if(speedChanged(clip)){const speed=clip.speed;url+='&'+new URLSearchParams({in:clip.in,out:clip.out,start:speed.start??1,end:speed.end??speed.start??1,from:speed.from??clip.in,to:speed.to??clip.out});}
  return url;
}
function soundStore(url){
  const store=soundStores[url]||{url,blocks:new Map(),duration:0};delete soundStores[url];soundStores[url]=store;
  const known=Object.keys(soundStores);if(known.length>24)delete soundStores[known[0]];
  return store;
}
function soundBlock(store,index){
  if(store.blocks.has(index)){const block=store.blocks.get(index);store.blocks.delete(index);store.blocks.set(index,block);return block;}
  const bytes=SOUND_RATE*4*SOUND_SECONDS,block=(async()=>{
    const response=await fetch(store.url,{headers:{Range:'bytes='+index*bytes+'-'+((index+1)*bytes-1)}});
    const total=+(response.headers.get('Content-Range')||'').split('/')[1]||0;if(total)store.duration=total/4/SOUND_RATE;
    if(response.status===416)return null;
    if(!response.ok)throw new Error('This file’s sound could not be read.');
    const data=new Int16Array(await response.arrayBuffer()),length=data.length>>1;if(!length)return null;
    const buffer=new AudioBuffer({numberOfChannels:2,length,sampleRate:SOUND_RATE}),left=buffer.getChannelData(0),right=buffer.getChannelData(1);
    for(let i=0;i<length;i++){left[i]=data[2*i]/32768;right[i]=data[2*i+1]/32768;}
    return buffer;
  })();
  store.blocks.set(index,block);block.catch(()=>store.blocks.delete(index));
  if(store.blocks.size>8)store.blocks.delete(store.blocks.keys().next().value);
  return block;
}
class TimelineSound{
  constructor(media,url,context,output){
    Object.assign(this,{dataset:{},context,output,store:soundStore(url),paused:true,seeking:false,error:null,playbackRate:1,preservesPitch:true,volume:1,run:0,nodes:new Set(),from:0,started:0});
    if(media.hasAudio)soundBlock(this.store,0).catch(error=>{this.error=error;});
  }
  get duration(){return this.store.duration;}
  get ended(){return !!this.duration&&this.currentTime>=this.duration;}
  get currentTime(){const time=this.paused||this.seeking?this.from:this.from+Math.max(0,this.context.currentTime-this.started);return this.duration?Math.min(this.duration,time):time;}
  set currentTime(value){this.from=Math.max(0,+value||0);if(this.paused)soundBlock(this.store,Math.floor(this.from/SOUND_SECONDS)).catch(()=>{});else this.begin();}
  play(){if(this.paused){this.paused=false;this.begin();}return Promise.resolve();}
  pause(){if(this.paused)return;this.from=this.currentTime;this.paused=true;this.seeking=false;this.run++;this.silence();}
  silence(){for(const node of this.nodes){node.onended=null;try{node.stop();}catch(_){}node.disconnect();}this.nodes.clear();}
  async begin(){
    const run=++this.run;this.silence();this.seeking=true;
    try{
      for(let index=Math.floor(this.from/SOUND_SECONDS);;index++){
        const buffer=await soundBlock(this.store,index);if(run!==this.run)return;
        if(!buffer){this.seeking=false;return;}
        const begins=index*SOUND_SECONDS,late=!this.seeking&&this.started+begins-this.from<this.context.currentTime;
        // The next piece arrived too late: continue from it, and the picture waits.
        if(late)this.from=begins;
        if(this.seeking||late){this.started=this.context.currentTime+.02;this.seeking=false;}
        const node=this.context.createBufferSource(),skip=Math.max(0,this.from-begins);
        if(skip<buffer.duration){node.buffer=buffer;node.connect(this.output);node.onended=()=>{this.nodes.delete(node);node.disconnect();};this.nodes.add(node);node.start(this.started+Math.max(0,begins-this.from),skip);}
        while(this.started+begins-this.from-this.context.currentTime>SOUND_SECONDS/2){await new Promise(resolve=>setTimeout(resolve,250));if(run!==this.run)return;}
      }
    }catch(error){if(run===this.run){this.error=error;this.seeking=false;console.warn('Timeline sound',error);}}
  }
  remove(){this.pause();}removeAttribute(){}load(){}
}
function timelineAudioContext(){
  const AudioCtor=window.AudioContext||window.webkitAudioContext;
  if(!audioContext&&AudioCtor){try{audioContext=new AudioCtor({sampleRate:SOUND_RATE});}catch(_){audioContext=new AudioCtor();}}
  return audioContext;
}
function getAudioEl(media,clipId) {
  const first=((state&&state.tracks)||[]).flatMap(track=>track.clips||[]).find(clip=>clip.mediaId===media.id);
  const key=!clipId||!first||first.id===clipId?media.id:media.id+':'+clipId;
  const url=soundUrl(media,clipId?findClip(clipId):first);
  let el = audioEls[key];
  if(el&&el.soundUrl!==url){el.pause();el.remove();audioGains[key]?.disconnect();delete audioGains[key];delete audioEls[key];activeAudioIds.delete(key);el=null;}
  if (!el) {
    let gain=null;
    try{const context=timelineAudioContext();if(context){gain=context.createGain();gain.connect(context.destination);audioGains[key]=gain;}}catch(error){console.warn('Web Audio unavailable',error);}
    if(gain)el=new TimelineSound(media,url,audioContext,gain);
    else{
      el=document.createElement('audio');el.preload='auto';el.src=mediaUrl(media);el.muted=false;el.playsInline=true;pool.appendChild(el);
    }
    el.soundUrl=url;
    el.dataset.mediaId=media.id;el.dataset.audioKey=key;el.dataset.clipId=clipId||first?.id||'';
    audioEls[key] = el;
  }
  return el;
}
function setAudioGain(mediaId, value) {
  const level = clamp(value, 0, 2), node = audioGains[mediaId], element = audioEls[mediaId];
  if (node && audioContext) {
    node.gain.setValueAtTime(level, audioContext.currentTime);
    if (element) element.volume = 1;
  } else if (element) element.volume = Math.min(1,level);
}
function seek(el, pos) {
  if (el.tagName === 'Img') return;
  // Paused, the exact frame under the playhead is shown.
  if(el.duration)pos=Math.min(pos,el.duration);
  if (el.readyState >= 1 && isFinite(pos) && Math.abs(el.currentTime - pos) > (playing ? 0.04 : 0.01)) { try { el.currentTime = pos; } catch (e) {} }
}

// While the timeline plays, the picture plays too. Seeking a paused video for every
// frame leaves the picture behind its sound, and lips stop matching the voice.
const picturesPlaying=new Set();
function soundDelay(){
  // Time between the sound's clock and the speaker or headphones.
  return audioContext&&!globalMute?clamp((audioContext.baseLatency||0)+(audioContext.outputLatency||0),0,.4):0;
}
function showPicture(el,pos,rate=1,start=0){
  if(el.tagName==='IMG')return;
  if(!playing||rate>4||rate<.25||el.dataset.seekOnly){if(!el.paused)el.pause();seek(el,pos);return;}
  const wanted=Math.max(start,pos-soundDelay()*rate);picturesPlaying.add(el);
  if(el.readyState<1||el.seeking)return;
  if(el.paused){
    if(el.ended||(el.duration&&wanted>=el.duration-.02)){seek(el,wanted);return;}
    seek(el,wanted);if(el.playbackRate!==rate)el.playbackRate=rate;el.picturePace=1;el.pictureSeekedAt=el.picturePacedAt=performance.now();
    el.play()?.catch(error=>{if(error.name!=='AbortError')el.dataset.seekOnly='true';});return;
  }
  const behind=wanted-el.currentTime,now=performance.now();
  if(Math.abs(behind)>.3&&now-(el.pictureSeekedAt||0)>1000){el.pictureSeekedAt=now;try{el.currentTime=wanted;}catch(_){}return;}
  // A real lag is caught up by playing slightly faster or slower. Every change of
  // speed costs Safari some playing time, so there are few and none for small errors.
  const correcting=Math.abs((el.picturePace||1)-1)>.001,since=now-(el.picturePacedAt||0);
  let pace=el.picturePace||1;
  if(since>400&&(correcting||Math.abs(behind)>.04))pace=Math.abs(behind)>(correcting?.015:.04)?clamp(1+behind/.6,.75,1.25):1;
  if(Math.abs(el.playbackRate-rate*pace)>.005){el.playbackRate=rate*pace;el.picturePace=pace;el.picturePacedAt=now;}
}
// The next pictures are made ready at their first frame, so a cut never shows a blank one.
function preparePictures(t){
  if(!playing)return;
  for(const tr of state.tracks)if(tr.kind==='video'&&!tr.muted)for(const c of tr.clips){
    if(c.start<=t||c.start>t+1.5)continue;
    const m=mediaById(c.mediaId);if(!m)continue;const el=getVideoEl(m,c.id);
    if(el.tagName==='VIDEO'&&el.paused&&!el.seeking&&!picturesPlaying.has(el))seek(el,clipSourceTime(c,0));
  }
}
function restPictures(){for(const el of Object.values(videoEls))if(el.tagName==='VIDEO'&&!el.paused&&!picturesPlaying.has(el))el.pause();picturesPlaying.clear();}

/* ---------------- compositor ---------------- */
function drawCover(ctx, el, zoom, canvas, center) {
  const W = canvas.width, H = canvas.height;
  const vw = el.videoWidth || el.naturalWidth || W, vh = el.videoHeight || el.naturalHeight || H;
  const z = Math.max(0.1, zoom || 1);
  const cx = center ? center.x : 0.5, cy = center ? center.y : 0.5;
  const coverScale = Math.max(W / vw, H / vh);
  const f = coverScale * z;                 // total scale (z=1 -> plain cover)
  const sw = vw * f, sh = vh * f;           // scaled image size
  // position so the image point (cx, cy) lands on the canvas center
  ctx.drawImage(el, W / 2 - cx * sw, H / 2 - cy * sh, sw, sh);
}
function colorSettings(c){return {enabled:true,exposure:0,contrast:1,saturation:1,temperature:0,tint:0,highlights:0,shadows:0,...(c.color||{})};}
function clipCanvasFilter(c){
  const v=colorSettings(c),blur=c.blur&&c.blur.enabled!==false?clamp(+c.blur.amount||0,0,40):0;if(v.enabled===false)return blur?`blur(${blur}px)`:'none';
  const number=(value,fallback)=>Number.isFinite(+value)?+value:fallback;
  const brightness=clamp(Math.pow(2,number(v.exposure,0))*(1+number(v.highlights,0)*.12+number(v.shadows,0)*.08),.15,4);
  const sepia=Math.min(.22,Math.abs(+v.temperature||0)*.22),hue=(+v.temperature||0)*-12+(+v.tint||0)*18;
  return `brightness(${brightness}) contrast(${clamp(number(v.contrast,1),0,3)}) saturate(${clamp(number(v.saturation,1),0,3)}) sepia(${sepia}) hue-rotate(${hue}deg)${blur?` blur(${blur}px)`:''}`;
}
let nativeCanvasFilterSupport=null,colorLayerCanvas=null,colorLayerCtx=null;
function supportsNativeCanvasFilter(){
  if(nativeCanvasFilterSupport!==null)return nativeCanvasFilterSupport;
  try{const test=document.createElement('canvas');test.width=test.height=1;const x=test.getContext('2d');x.fillStyle='#fff';x.filter='brightness(0)';x.fillRect(0,0,1,1);nativeCanvasFilterSupport=x.getImageData(0,0,1,1).data[0]<16;}catch(error){nativeCanvasFilterSupport=false;}
  return nativeCanvasFilterSupport;
}
function hasColorCorrection(c){const v=colorSettings(c),contrast=Number.isFinite(+v.contrast)?+v.contrast:1,saturation=Number.isFinite(+v.saturation)?+v.saturation:1;return v.enabled!==false&&(hasColorWheels(c)||Math.abs(+v.exposure||0)>.0001||Math.abs(contrast-1)>.0001||Math.abs(saturation-1)>.0001||Math.abs(+v.temperature||0)>.0001||Math.abs(+v.tint||0)>.0001||Math.abs(+v.highlights||0)>.0001||Math.abs(+v.shadows||0)>.0001);}
function pixelColorCorrect(canvas,c){
  const v=colorSettings(c),x=colorLayerCtx,w=canvas.width,h=canvas.height,image=x.getImageData(0,0,w,h),d=image.data;
  const brightness=clamp(Math.pow(2,+v.exposure||0)*(1+(+v.highlights||0)*.12+(+v.shadows||0)*.08),.15,4),contrast=clamp(Number.isFinite(+v.contrast)?+v.contrast:1,0,3),saturation=clamp(Number.isFinite(+v.saturation)?+v.saturation:1,0,3),temp=clamp(+v.temperature||0,-1,1)*34,tint=clamp(+v.tint||0,-1,1)*26;
  for(let i=0;i<d.length;i+=4){if(!d[i+3])continue;let r=d[i]*brightness,g=d[i+1]*brightness,b=d[i+2]*brightness;r=(r-128)*contrast+128;g=(g-128)*contrast+128;b=(b-128)*contrast+128;const l=.2126*r+.7152*g+.0722*b;r=l+(r-l)*saturation;g=l+(g-l)*saturation;b=l+(b-l)*saturation;const tonal=[clamp((128-l)/128,0,1),1-Math.abs(clamp(l,0,255)-128)/128,clamp((l-128)/127,0,1)],wheels=['shadows','midtones','highlights'];for(let j=0;j<3;j++){const w=v.wheels?.[wheels[j]]||{},wx=+w.x||0,wy=+w.y||0,k=tonal[j]*64;r+=(wx+wy*.5)*k;g+=(-wx*.5+wy*.5)*k;b+=(-wx*.5-wy)*k;}d[i]=clamp(r+temp+tint*.45,0,255);d[i+1]=clamp(g-tint,0,255);d[i+2]=clamp(b-temp+tint*.45,0,255);}
  x.putImageData(image,0,0);
}
function pixelBoxBlur(canvas,amount){
  const ctx=colorLayerCtx,w=canvas.width,h=canvas.height,r=Math.max(1,Math.min(40,Math.round(+amount||0))),image=ctx.getImageData(0,0,w,h),src=image.data,tmp=new Uint8ClampedArray(src.length),dst=new Uint8ClampedArray(src.length),span=r*2+1;
  for(let y=0;y<h;y++)for(let channel=0;channel<4;channel++){let sum=0;for(let k=-r;k<=r;k++)sum+=src[(y*w+clamp(k,0,w-1))*4+channel];for(let x=0;x<w;x++){tmp[(y*w+x)*4+channel]=sum/span;sum-=src[(y*w+clamp(x-r,0,w-1))*4+channel];sum+=src[(y*w+clamp(x+r+1,0,w-1))*4+channel];}}
  for(let x=0;x<w;x++)for(let channel=0;channel<4;channel++){let sum=0;for(let k=-r;k<=r;k++)sum+=tmp[(clamp(k,0,h-1)*w+x)*4+channel];for(let y=0;y<h;y++){dst[(y*w+x)*4+channel]=sum/span;sum-=tmp[(clamp(y-r,0,h-1)*w+x)*4+channel];sum+=tmp[(clamp(y+r+1,0,h-1)*w+x)*4+channel];}}
  image.data.set(dst);ctx.putImageData(image,0,0);
}
function drawClipCover(ctx,c,el,motion){
  if(el.dataset?.bakedColor==='true')c={...c,color:{enabled:false}};
  const pos=c.position||{},dx=(+pos.x||0)*state.canvas.width/100,dy=(+pos.y||0)*state.canvas.height/100;
  const hasBlur=!!(c.blur&&c.blur.enabled!==false&&+c.blur.amount>0),hasMask=!!(c.mask&&c.mask.enabled!==false&&c.mask.type&&c.mask.type!=='none');
  if((!hasColorCorrection(c)&&!hasBlur&&!hasMask)||((hasColorCorrection(c)||hasBlur)&&supportsNativeCanvasFilter()&&!hasMask&&!hasColorWheels(c))){ctx.save();ctx.filter=clipCanvasFilter(c);ctx.translate(dx,dy);drawCover(ctx,el,motion.zoom,state.canvas,motion.center);ctx.restore();return;}
  if(!colorLayerCanvas){colorLayerCanvas=document.createElement('canvas');colorLayerCtx=colorLayerCanvas.getContext('2d',{willReadFrequently:true});}
  if(colorLayerCanvas.width!==state.canvas.width||colorLayerCanvas.height!==state.canvas.height){colorLayerCanvas.width=state.canvas.width;colorLayerCanvas.height=state.canvas.height;}
  colorLayerCtx.clearRect(0,0,colorLayerCanvas.width,colorLayerCanvas.height);colorLayerCtx.save();colorLayerCtx.filter=hasColorWheels(c)?'none':clipCanvasFilter(c);colorLayerCtx.translate(dx,dy);drawCover(colorLayerCtx,el,motion.zoom,state.canvas,motion.center);colorLayerCtx.restore();
  try{const nativeFilters=supportsNativeCanvasFilter();if(hasColorCorrection(c)&&(!nativeFilters||hasColorWheels(c)))pixelColorCorrect(colorLayerCanvas,c);if(hasBlur&&(!nativeFilters||hasColorWheels(c)))pixelBoxBlur(colorLayerCanvas,c.blur.amount);if(hasMask)applyCanvasMask(colorLayerCtx,c.mask,colorLayerCanvas.width,colorLayerCanvas.height);ctx.drawImage(colorLayerCanvas,0,0);}catch(error){console.warn('clip effect preview',error);ctx.save();ctx.translate(dx,dy);drawCover(ctx,el,motion.zoom,state.canvas,motion.center);ctx.restore();}
}
function maskSettings(c){return {enabled:true,type:'none',x:50,y:50,width:70,height:70,invert:false,...(c.mask||{})};}
function applyCanvasMask(ctx,mask,W,H){
  const m={...maskSettings({mask})},cx=W*m.x/100,cy=H*m.y/100,w=W*m.width/100,h=H*m.height/100,x=cx-w/2,y=cy-h/2;
  ctx.save();ctx.globalCompositeOperation=m.invert?'destination-out':'destination-in';ctx.fillStyle='#fff';ctx.beginPath();
  if(m.type==='split')ctx.rect(0,0,clamp(cx,1,W),H);
  else if(m.type==='cinematic')ctx.rect(0,cy-h/2,W,h);
  else if(m.type==='rounded')ctx.roundRect(x,y,w,h,Math.max(1,Math.min(w,h)*.12));
  else if(m.type==='ellipse'||m.type==='circle'){const rw=m.type==='circle'?Math.min(w,h)/2:w/2,rh=m.type==='circle'?Math.min(w,h)/2:h/2;ctx.ellipse(cx,cy,Math.max(1,rw),Math.max(1,rh),0,0,Math.PI*2);}
  else if(m.type==='diamond'){ctx.moveTo(cx,cy-h/2);ctx.lineTo(cx+w/2,cy);ctx.lineTo(cx,cy+h/2);ctx.lineTo(cx-w/2,cy);ctx.closePath();}
  else if(m.type==='heart'){ctx.moveTo(cx,cy+h*.42);ctx.bezierCurveTo(cx-w*.58,cy+h*.08,cx-w*.5,cy-h*.38,cx-w*.22,cy-h*.38);ctx.bezierCurveTo(cx,cy-h*.38,cx,cy-h*.16,cx,cy-h*.08);ctx.bezierCurveTo(cx,cy-h*.16,cx,cy-h*.38,cx+w*.22,cy-h*.38);ctx.bezierCurveTo(cx+w*.5,cy-h*.38,cx+w*.58,cy+h*.08,cx,cy+h*.42);ctx.closePath();}
  else if(m.type==='star'){const outer=Math.max(1,Math.min(w,h)/2),inner=outer*.45;for(let i=0;i<10;i++){const angle=-Math.PI/2+i*Math.PI/5,r=i%2?inner:outer,px=cx+Math.cos(angle)*r,py=cy+Math.sin(angle)*r*(h/Math.max(1,w));if(!i)ctx.moveTo(px,py);else ctx.lineTo(px,py);}ctx.closePath();}
  else ctx.rect(x,y,w,h);ctx.fill();ctx.restore();
}
function focusClipPreview(c){const duration=Math.max(.05,clipDuration(c)),end=c.start+duration;if(playTime<c.start||playTime>=end)playTime=c.start+Math.min(.08,duration*.5);}

// motion presets for still images (the "Ken Burns" pan-and-zoom effect).
// Returns {zoom, center:{x,y}} at progress p in [0,1].
function motionState(motion, p) {
  p = clamp(p, 0, 1);
  const m = (motion && motion.type) || 'none';
  // zoom + center point over progress. Mirrors the export's zoompan presets.
  switch (m) {
    case 'push-in':   return { zoom: 1.0 + 0.4 * p, center: { x: 0.5, y: 0.5 } };
    case 'pull-out':  return { zoom: 1.4 - 0.4 * p, center: { x: 0.5, y: 0.5 } };
    case 'pan-left':  return { zoom: 1.3, center: { x: 0.6 - 0.2 * p, y: 0.5 } };
    case 'pan-right': return { zoom: 1.3, center: { x: 0.4 + 0.2 * p, y: 0.5 } };
    case 'pan-up':    return { zoom: 1.3, center: { x: 0.5, y: 0.6 - 0.2 * p } };
    case 'pan-down':  return { zoom: 1.3, center: { x: 0.5, y: 0.4 + 0.2 * p } };
    case 'none':
    default:          return { zoom: 1.0, center: { x: 0.5, y: 0.5 } };
  }
}

function transformLayerClip(clip, layer) {
  // A live view lets each layer reuse the keyframe editor without changing its siblings.
  const view={...clip,zoom:1,motion:{type:'none'},transformLayers:[],_stackClip:clip,_layer:layer};
  Object.defineProperty(view,'keyframes',{get:()=>layer.keyframes,set:value=>{layer.keyframes=value;},enumerable:true});
  return view;
}
function transformLanes(c) {
  return [c,...(c.transformLayers||[]).map(layer=>transformLayerClip(c,layer))];
}
function clipMotion(clip, localT) {
  const result=singleClipMotion(clip,localT);
  for(const layer of clip.transformLayers||[]) {
    if(!transformPoints({keyframes:layer.keyframes}).length)continue;
    const next=singleClipMotion(transformLayerClip(clip,layer),localT);
    result.zoom*=next.zoom;
    result.center.x+=next.center.x-.5;result.center.y+=next.center.y-.5;
  }
  result.zoom=Math.max(.1,result.zoom);
  result.center.x=clamp(result.center.x,0,1);result.center.y=clamp(result.center.y,0,1);
  return result;
}
function singleClipMotion(clip, localT) {
  const dur = Math.max(0.05, (clipDuration(clip)));
  const p = clamp(localT / dur, 0, 1);
  const points = transformPoints(clip);
  if (points.length) {
    let a = points[0], b = points[points.length-1];
    for (let i=0;i<points.length-1;i++) if (p >= points[i].at && p <= points[i+1].at) { a=points[i]; b=points[i+1]; break; }
    if (p <= points[0].at) a=b=points[0];
    if (p >= points[points.length-1].at) a=b=points[points.length-1];
    const segment = a === b ? 0 : clamp((p-a.at)/Math.max(.0001,b.at-a.at),0,1);
    const ease = segment * segment * (3 - 2 * segment);
    const av = (key, fallback) => Number.isFinite(+a[key]) ? +a[key] : fallback;
    const bv = (key, fallback) => Number.isFinite(+b[key]) ? +b[key] : fallback;
    return { zoom: Math.max(.1, (clip.zoom || 1) * (av('zoom',1) + (bv('zoom',1) - av('zoom',1)) * ease)),
      center: { x: clamp(av('x',.5) + (bv('x',.5) - av('x',.5)) * ease, 0, 1),
        y: clamp(av('y',.5) + (bv('y',.5) - av('y',.5)) * ease, 0, 1) } };
  }
  const st = motionState(clip.motion, p);
  // The user's base zoom may be below 1 to intentionally reveal space around
  // an image. Motion presets scale relative to that chosen size.
  const zoom = Math.max(0.1, (clip.zoom || 1) * st.zoom);
  return { zoom, center: st.center };
}

function transformPoints(clip) {
  const k = clip && clip.keyframes; if (!k) return [];
  if(k.enabled===false)return [];
  return storedTransformPoints(clip);
}
function storedTransformPoints(clip) {
  const k = clip && clip.keyframes; if (!k) return [];
  const base = Math.max(.1,+clip.zoom||1);
  const raw = Array.isArray(k.points) ? k.points : (k.start && k.end ? [{...k.start,zoom:(+k.start.zoom||base)/base,id:k.start.id||'start',at:Number.isFinite(+k.start.at)?+k.start.at:0},{...k.end,zoom:(+k.end.zoom||base)/base,id:k.end.id||'end',at:Number.isFinite(+k.end.at)?+k.end.at:1}] : []);
  return raw.map((p,i)=>({id:p.id||('kf'+i),at:clamp(+p.at||0,0,1),zoom:Number.isFinite(+p.zoom)?+p.zoom:1,x:Number.isFinite(+p.x)?+p.x:.5,y:Number.isFinite(+p.y)?+p.y:.5})).sort((a,b)=>a.at-b.at);
}

function ensureTransformPoints(c) {
  const points = storedTransformPoints(c); c.keyframes = points.length ? {...c.keyframes,points} : null; return points;
}
function splitTransformKeyframes(c,splitRatio){
  const points=storedTransformPoints(c);if(!points.length)return [null,null];const p=clamp(splitRatio,.0001,.9999);
  const sample=at=>{let a=points[0],b=points[points.length-1];for(let i=0;i<points.length-1;i++)if(at>=points[i].at&&at<=points[i+1].at){a=points[i];b=points[i+1];break;}if(at<=points[0].at)a=b=points[0];if(at>=points[points.length-1].at)a=b=points[points.length-1];const q=a===b?0:clamp((at-a.at)/Math.max(.0001,b.at-a.at),0,1),ease=q*q*(3-2*q),mix=(key,fallback)=>(Number.isFinite(+a[key])?+a[key]:fallback)+((Number.isFinite(+b[key])?+b[key]:fallback)-(Number.isFinite(+a[key])?+a[key]:fallback))*ease;return {zoom:mix('zoom',1),x:mix('x',.5),y:mix('y',.5)};};
  const boundary=sample(p),stamp=Date.now();
  const left=[...points.filter(x=>x.at<p-.00001).map(x=>({...x,at:x.at/p})),{id:'kf-split-left-'+stamp,at:1,...boundary}];
  const right=[{id:'kf-split-right-'+stamp,at:0,...boundary},...points.filter(x=>x.at>p+.00001).map(x=>({...x,id:x.id+'-right-'+stamp,at:(x.at-p)/(1-p)}))];
  return [{...c.keyframes,points:left},{...c.keyframes,points:right}];
}
function transitionItems(c){
  const tr=c.transition||{};
  if(Array.isArray(tr.items)) return tr.items.filter(x=>x&&x.type&&x.type!=='cut');
  if(tr.type&&tr.type!=='cut'&&+tr.dur>0) return [{id:tr.id||'tr-legacy-'+c.id,type:tr.type,edge:tr.edge||'start',dur:+tr.dur,enabled:tr.enabled!==false}];
  return [];
}
function transitionPayload(items){return {items:items.map(x=>({...x,dur:+x.dur||0,enabled:x.enabled!==false}))};}
function enabledTransitions(c,edge){return transitionItems(c).filter(x=>x.enabled!==false&&(x.edge||'start')===edge&&+x.dur>0).slice(-1);}
function clipHasAnimation(c){return transformLanes(c).some(x=>storedTransformPoints(x).length)||transitionItems(c).length>0;}
function drawContain(ctx, el, zoom, canvas) {
  const W = canvas.width, H = canvas.height;
  const vw = el.videoWidth || el.naturalWidth || W, vh = el.videoHeight || el.naturalHeight || H;
  const z = Math.max(0.1, zoom || 1);
  const dw = W * z, dh = dw * (vh / vw);
  ctx.drawImage(el, (W - dw) / 2, (H - dh) / 2, dw, dh);
}

function drawFrame(t) {
  // At the very end the last picture stays instead of black.
  const end=timelineEnd();if(end>0&&t>=end)t=Math.max(0,end-1/48);
  const cv = $('#preview');
  if (cv.width !== state.canvas.width || cv.height !== state.canvas.height) { cv.width = state.canvas.width; cv.height = state.canvas.height; }
  // Color correction is applied inside drawClipCover while that clip's canvas
  // state is isolated. Never grade the final canvas element: doing so would
  // affect transparent space and every composited track.
  cv.style.filter='none';
  const ctx = cv.getContext('2d');
  ctx.clearRect(0, 0, cv.width, cv.height);
  ctx.fillStyle = '#000'; ctx.fillRect(0, 0, cv.width, cv.height);
  // A muted video lane is removed from the visual stack as well as the audio
  // mix. Rebuild the stack from only visible lanes so the next lane below is
  // revealed immediately at the current playhead position.
  const vtracks = state.tracks.filter(x => x.kind === 'video' && !x.muted);
  // Timeline order is camera order: the first (top) video lane must be the
  // last layer painted. Use the lowest occupied lane as the base, then paint
  // upward so moving a lane also changes its visual stacking predictably.
  const base = vtracks.slice().reverse().find(x => x.clips.length) || null;
  if (base) drawBaseTrack(ctx, base, t);
  for (let i = vtracks.length - 1; i >= 0; i--) if (vtracks[i] !== base) drawOverlayTrack(ctx, vtracks[i], t);
  preparePictures(t);restPictures();
  renderPreviewTransform();
  drawSubtitles(ctx,t);renderCaptionHandle();
}

function previewTransformGeometry(c) {
  const cv=$('#preview'),stage=$('#previewStage'),m=mediaById(c.mediaId);
  if(!cv||!stage||!m)return null;
  const cvRect=cv.getBoundingClientRect(),stageRect=stage.getBoundingClientRect();
  if(!cvRect.width||!cvRect.height)return null;
  const el=getVideoEl(m,c.id),vw=el.videoWidth||el.naturalWidth||m.w||state.canvas.width,vh=el.videoHeight||el.naturalHeight||m.h||state.canvas.height;
  const local=clamp(playTime-c.start,0,Math.max(.05,clipDuration(c))),motion=clipMotion(c,local);
  const scale=Math.max(state.canvas.width/vw,state.canvas.height/vh)*motion.zoom;
  const sw=vw*scale,sh=vh*scale,pos=c.position||{},dx=(+pos.x||0)*state.canvas.width/100,dy=(+pos.y||0)*state.canvas.height/100;
  const x=state.canvas.width/2-motion.center.x*sw+dx,y=state.canvas.height/2-motion.center.y*sh+dy;
  return {left:cvRect.left-stageRect.left+x*cvRect.width/state.canvas.width,top:cvRect.top-stageRect.top+y*cvRect.height/state.canvas.height,width:sw*cvRect.width/state.canvas.width,height:sh*cvRect.height/state.canvas.height,canvasRect:cvRect};
}
function selectedPreviewClip(){
  if(!state||!sel||sel.type!=='clip')return null;const c=findClip(sel.id),tr=c&&trackOfClip(c);
  return c&&tr&&tr.kind==='video'&&playTime>=c.start-1e-6&&playTime<c.start+(clipDuration(c))?c:null;
}
function renderPreviewTransform(){
  const box=$('#previewTransform');if(!box)return;const c=!playing&&selectedPreviewClip();const g=c&&previewTransformGeometry(c);
  if(!g){box.classList.remove('on');box.setAttribute('aria-hidden','true');return;}
  box.style.left=g.left+'px';box.style.top=g.top+'px';box.style.width=g.width+'px';box.style.height=g.height+'px';box.classList.add('on');box.setAttribute('aria-hidden','false');
}
function bindInspectorNavigation(){
 const root=$('#rightCol'),tabs=root?.querySelector('.inspectorTabs');if(!root||!tabs)return;
 const update=()=>root.style.setProperty('--inspector-primary-tabs-height',tabs.getBoundingClientRect().height+'px');update();
 if('ResizeObserver' in window){const observer=new ResizeObserver(update);observer.observe(tabs);}else window.addEventListener('resize',update);
}
function previewCaptionRect(cue){
 const canvas=$('#preview').getBoundingClientRect(),bounds=cue.renderedImage?.captionBounds;
 if(!bounds)return null;
 return {left:canvas.left+bounds.left/state.canvas.width*canvas.width,top:canvas.top+bounds.top/state.canvas.height*canvas.height,width:(bounds.right-bounds.left)/state.canvas.width*canvas.width,height:(bounds.bottom-bounds.top)/state.canvas.height*canvas.height};
}
function selectFromPreview(event){
 if(event.button!==0||!state)return;
 // Resize handles remain draggable even when the source extends beyond the canvas.
 if(event.target.closest('.previewHandle'))return;
 const canvas=$('#preview').getBoundingClientRect(),stage=$('#previewStage').getBoundingClientRect();
 const contains=rect=>rect&&event.clientX>=rect.left&&event.clientX<=rect.left+rect.width&&event.clientY>=rect.top&&event.clientY<=rect.top+rect.height;
 let hit=null;
 if(contains(canvas)){
  if(event.target.closest('#captionDragHandle')&&sel?.type==='caption')return;
  const caption=[...captionView.cues].reverse().find(cue=>cue.start<=playTime&&playTime<cue.end&&contains(previewCaptionRect(cue)));
  if(caption)hit={type:'caption',id:caption.id};
  if(!hit)for(const track of state.tracks.filter(track=>track.kind==='video'&&!track.muted)){
   const clip=[...track.clips].reverse().find(clip=>{
    if(playTime<clip.start||playTime>=clip.start+clipDuration(clip))return false;
    const g=previewTransformGeometry(clip);return g&&contains({left:stage.left+g.left,top:stage.top+g.top,width:g.width,height:g.height});
   });
   if(clip){hit={type:'clip',id:clip.id};break;}
  }
 }
 if(hit&&sel?.type===hit.type&&sel.id===hit.id)return;
 event.preventDefault();event.stopPropagation();
 selectedKeyframe=null;selectedTransition=null;
 if(playing)pause();select(hit);
}

function bindPreviewTransform(){
  $('#previewStage').addEventListener('pointerdown',selectFromPreview,true);
  $('#previewWrap').addEventListener('pointerdown',event=>{if(event.target===$('#previewWrap')){selectedKeyframe=null;selectedTransition=null;select(null);}});
  const box=$('#previewTransform');if(!box)return;
  box.addEventListener('pointerdown',e=>{
    if(e.button!==0)return;const c=selectedPreviewClip(),g=c&&previewTransformGeometry(c);if(!c||!g)return;
    e.preventDefault();e.stopPropagation();pause();inspectorControlActive=true;box.setPointerCapture&&box.setPointerCapture(e.pointerId);
    const handle=e.target.dataset.handle||'',startX=e.clientX,startY=e.clientY,startZoom=Math.max(.1,+c.zoom||1),startPos={x:+(c.position||{}).x||0,y:+(c.position||{}).y||0};
    const centerX=g.left+g.width/2+$('#previewStage').getBoundingClientRect().left,centerY=g.top+g.height/2+$('#previewStage').getBoundingClientRect().top;
    const startMetric=handle?(handle==='n'||handle==='s'?Math.abs(startY-centerY):handle==='e'||handle==='w'?Math.abs(startX-centerX):Math.hypot(startX-centerX,startY-centerY)):1;
    const move=ev=>{if(handle){const metric=handle==='n'||handle==='s'?Math.abs(ev.clientY-centerY):handle==='e'||handle==='w'?Math.abs(ev.clientX-centerX):Math.hypot(ev.clientX-centerX,ev.clientY-centerY);c.zoom=clamp(startZoom*metric/Math.max(8,startMetric),.1,8);}else c.position={x:startPos.x+(ev.clientX-startX)/g.canvasRect.width*100,y:startPos.y+(ev.clientY-startY)/g.canvasRect.height*100};drawNow();};
    const up=async()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);inspectorControlActive=false;await putClip(c,handle?{zoom:c.zoom}:{position:c.position},false);renderInspector();drawNow();};
    window.addEventListener('pointermove',move);window.addEventListener('pointerup',up,{once:true});
  });
  window.addEventListener('resize',renderPreviewTransform);
}

// Render the selected transition, preserving an opaque outgoing image during a
// dissolve. Multiplying both layer opacities would create a dark dip halfway.
function drawTransition(ctx,outgoing,incoming,type,progress){
  const p=clamp(progress,0,1),W=state.canvas.width,H=state.canvas.height;
  ctx.save();
  if(type==='slide'){
    if(outgoing){ctx.save();ctx.translate(-p*W,0);outgoing();ctx.restore();}
    ctx.translate((1-p)*W,0);incoming();
  }else if(type==='fade'&&outgoing){
    // Dip through black; a dissolve is the separate continuous crossfade.
    ctx.fillStyle='#000';ctx.fillRect(0,0,W,H);
    if(p<.5){ctx.globalAlpha*=1-2*p;outgoing();}else{ctx.globalAlpha*=2*p-1;incoming();}
  }else{
    if(outgoing)outgoing();
    if(type==='wipe'){
      ctx.beginPath();ctx.rect((1-p)*W,0,p*W,H);ctx.clip();incoming();
    }else if(type==='circle'){
      ctx.beginPath();ctx.arc(W/2,H/2,Math.hypot(W,H)*p/2,0,Math.PI*2);ctx.clip();incoming();
    }else{
      ctx.globalAlpha*=p;incoming();
    }
  }
  ctx.restore();
}
function drawExitTransition(ctx,draw,type,remaining){
  const p=clamp(remaining,0,1);
  if(type==='slide'){ctx.save();ctx.translate(-(1-p)*state.canvas.width,0);draw();ctx.restore();}
  else drawTransition(ctx,null,draw,type,p);
}
function drawBaseTrack(ctx, base, t) {
  const clips=base.clips.slice().sort((a,b)=>a.start-b.start);
  const index=clips.findIndex(c=>t>=c.start-1e-6&&t<c.start+(clipDuration(c)));
  if(index<0)return;
  const cur=clips[index],prev=clips[index-1],media=mediaById(cur.mediaId);if(!media)return;
  const local=t-cur.start,duration=clipDuration(cur),el=getVideoEl(media,cur.id);
  showPicture(el,clipSourceTime(cur,local),clipRate(cur,local),cur.in);
  const rawIncoming=()=>drawClipCover(ctx,cur,el,clipMotion(cur,local));
  const next=clips[index+1],joined=next&&Math.abs(cur.start+duration-next.start)<.05&&enabledTransitions(next,'start').some(tr=>tr.type!=='cut');
  const start=enabledTransitions(cur,'start')[0],end=joined?null:enabledTransitions(cur,'end')[0];
  const td=start?Math.min(duration,+start.dur):0,ed=end?Math.min(duration,+end.dur):0;
  ctx.save();
  const incoming=()=>{if(ed>0&&local>duration-ed)drawExitTransition(ctx,rawIncoming,end.type,(duration-local)/ed);else rawIncoming();};
  if(td>0&&local<td){
    let outgoing=null;
    if(prev&&Math.abs(prev.start+(clipDuration(prev))-cur.start)<.05){
      const pm=mediaById(prev.mediaId);
      if(pm){const pel=getVideoEl(pm,prev.id);const rate=clipRate(prev,clipDuration(prev)),tail=Math.min(Math.max(prev.in,(pm.duration||prev.out)-1/24),prev.out+local*rate);if(tail<prev.out+local*rate)seek(pel,tail);else showPicture(pel,tail,rate,prev.in);outgoing=()=>drawClipCover(ctx,prev,pel,clipMotion(prev,clipDuration(prev)));}
    }
    drawTransition(ctx,outgoing,incoming,start.type,local/td);
  }else incoming();
  ctx.restore();
}
function drawOverlayTrack(ctx,tr,t){
  for(const c of tr.clips){
    const local=t-c.start,d=clipDuration(c);if(local<0||local>=d)continue;
    const m=mediaById(c.mediaId);if(!m)continue;
    const el=getVideoEl(m,c.id);showPicture(el,clipSourceTime(c,local),clipRate(c,local),c.in);
    const draw=()=>drawClipCover(ctx,c,el,clipMotion(c,local));
    const start=enabledTransitions(c,'start')[0],end=enabledTransitions(c,'end')[0];
    const sd=start?Math.min(d,+start.dur):0,ed=end?Math.min(d,+end.dur):0;
    ctx.save();
    const withExit=()=>{if(ed>0&&local>d-ed)drawExitTransition(ctx,draw,end.type,(d-local)/ed);else draw();};
    if(sd>0&&local<sd)drawTransition(ctx,null,withExit,start.type,local/sd);else withExit();
    ctx.restore();
  }
}

/* ---------------- audio ---------------- */
// A prepared clip with changed speed already runs at timeline speed.
function soundPlace(c,localT){return speedChanged(c)&&timelineAudioContext()?{pos:localT,rate:1}:{pos:clipSourceTime(c,localT),rate:clipRate(c,localT)};}
function audioSources(t) {
  const out = [];
  const vtracks = state.tracks.filter(x => x.kind === 'video');
  const base = vtracks.slice().reverse().find(x => x.clips.length) || null;
  for (const tr of vtracks) {
    const clips = tr.clips.slice().sort((a, b) => a.start - b.start);
    for (let i = 0; i < clips.length; i++) {
      const c = clips[i]; const d = clipDuration(c);
      if (t < c.start || t >= c.start + d) continue;
      const m = mediaById(c.mediaId);
      if (!m || m.kind === 'image' || !m.hasAudio) continue;
      const localT = t - c.start;
      let gain = 1;
      const fades=c.audioFade||{},fadeIn=clamp(+fades.in||0,0,d),fadeOut=clamp(+fades.out||0,0,d);
      if(fadeIn>0)gain=Math.min(gain,localT/fadeIn);
      if(fadeOut>0)gain=Math.min(gain,(d-localT)/fadeOut);
      gain*=clamp(Number.isFinite(+c.volume)?+c.volume:1,0,2);
      const on = !globalMute && !tr.muted && !c.muted && !c.detached;
      out.push({ clipId:c.id, mediaId: c.mediaId, ...soundPlace(c,localT), gain, on });
    }
  }
  for (const tr of state.tracks.filter(x => x.kind === 'audio')) {
    for (const c of tr.clips) {
      const d = clipDuration(c); if (t < c.start || t >= c.start + d) continue;
      const m = mediaById(c.mediaId); if (!m || m.kind === 'image') continue;
      const localT=t-c.start,fades=c.audioFade||{},fadeIn=clamp(+fades.in||0,0,d),fadeOut=clamp(+fades.out||0,0,d);
      let gain=1;if(fadeIn>0)gain=Math.min(gain,localT/fadeIn);if(fadeOut>0)gain=Math.min(gain,(d-localT)/fadeOut);
      gain*=clamp(Number.isFinite(+c.volume)?+c.volume:1,0,2);
      const on = !globalMute && !tr.muted && !c.muted;
      out.push({ clipId:c.id, mediaId: c.mediaId, ...soundPlace(c,localT), gain, on });
    }
  }
  return out;
}

function updateAudio(t) {
  const srcs = audioSources(t);
  const active = new Set();
  for (const s of srcs) {
    const m = mediaById(s.mediaId); if (!m) continue;
    const a = getAudioEl(m,s.clipId),key=a.dataset.audioKey;
    setAudioGain(key, s.on ? s.gain : 0);
    a.playbackRate=s.rate||1;a.preservesPitch=true;
    if (playing) {
      active.add(key);
      // Once started, let the media element's native audio clock run freely.
      // Re-seeking a sound that lags makes it lag again, so on a busy computer
      // the same syllable repeats. Explicit timeline seeks clear the set.
      if (!activeAudioIds.has(key)) {
        try { a.currentTime = s.pos; } catch (e) {}
        audioSeekedAt[key]=performance.now();
      }else if(key!==audioClock?.key&&!a.seeking&&Math.abs(a.currentTime-s.pos)>.25&&performance.now()-(audioSeekedAt[key]||0)>2000){
        // A second sound that slipped is moved back once, never on every frame.
        try{a.currentTime=s.pos;}catch(_){}
        audioSeekedAt[key]=performance.now();
      }
      if (a.paused) a.play().catch(() => {});
    } else if (!a.paused) a.pause();
  }
  if (playing) for (const id in audioEls) if (!active.has(id) && !audioEls[id].paused) audioEls[id].pause();
  activeAudioIds = playing ? active : new Set();
}

// The picture follows the sound. The first audible clip is the clock, so a slow
// start or a busy computer delays the playhead instead of repeating the sound.
const audioSeekedAt={};let audioClock=null;
function followAudio(dt){
  const heard=audioSources(playTime).filter(s=>s.on&&s.gain>0);
  let source=null,element=null;
  for(const s of heard){const m=mediaById(s.mediaId),a=m&&getAudioEl(m,s.clipId);if(!a||a.error||!activeAudioIds.has(a.dataset.audioKey))continue;if(!element||a.dataset.audioKey===audioClock?.key){source=s;element=a;}}
  if(!element){audioClock=null;return dt;}
  const key=element.dataset.audioKey;
  if(audioClock?.key!==key)audioClock={key,at:element.currentTime,waited:0};
  if(element.ended||(element.duration&&source.pos>=element.duration-.05))return dt;
  const moved=element.currentTime!==audioClock.at&&!element.seeking;audioClock.at=element.currentTime;
  audioClock.waited=moved?0:audioClock.waited+dt;
  // Wait for a sound that is loading, but never let a broken one stop playback.
  if(element.seeking)return audioClock.waited<20?0:dt;
  if(!moved)return audioClock.waited>.1&&audioClock.waited<3?0:dt;
  const lag=source.pos-element.currentTime,rate=source.rate||1;
  return Math.abs(lag)>.06?dt-lag/rate:dt-lag/rate*.1;
}

/* ---------------- main loop ---------------- */
function tick() {
  if(programWindow&&!programOutputActive()){programWindow=null;if(document.hidden){pause();releaseMediaDecoders();}}
  // reschedule first so a transient error can never kill the render loop
  rafId = programOutputActive() ? setTimeout(tick, 1000 / 60) : requestAnimationFrame(tick);
  const now = performance.now();
  const dt = (now - lastNow) / 1000; lastNow = now;
  if (!state) return;
  try {
    if (playing) {
      playTime = Math.max(0, playTime + followAudio(dt));
      const total = timelineEnd();
      if (playTime >= total) { if (loop && total > 0) { playTime %= total; activeAudioIds.clear(); } else { playTime = total; pause(); } }
    }
    drawFrame(playTime);
    mirrorProgramOutput();
    updateAudio(playTime);
    updatePlayhead();
    updateTimecode();
  } catch (e) { console.error('tick', e); }
}
function updatePlayhead() { const x=(LANE_OFFSET + playTime * pxPerSec)+'px';$('#playhead').style.left=x;const hit=$('#tlRuler .phhit');if(hit)hit.style.left=x; }
function updateTimecode() { $('#timecode').innerHTML = fmtTime(playTime) + ' <small>/ ' + fmtTime(timelineEnd()) + '</small>'; }
function drawNow() { drawFrame(playTime); updateAudio(playTime); updatePlayhead(); updateTimecode(); }

/* ---------------- transport ---------------- */
function syncLoopButton(){
  const button=$('#loopBtn');button.classList.toggle('on',loop);button.setAttribute('aria-pressed',String(loop));
  button.title=loop?'Loop on · repeat the whole timeline':'Loop off · stop at the end';
}
function programOutputActive(){return !!programWindow&&!programWindow.closed;}
function openProgramOutput(){
  if(!state)throw new Error('Open a project first.');
  if(programOutputActive()){programWindow.focus();return {open:true};}
  const win=window.open('/Preview', 'OpenMagiaPreview', 'popup,width=960,height=540');
  if(!win)throw new Error('Popup blocked. Allow popups for OpenMagia, then click Output in the playback toolbar.');
  programWindow=win;
  const title='Preview · '+(state.name||'Video');
  win.addEventListener('load',()=>{
    win.document.title=title;
    win.document.querySelector('canvas')?.addEventListener('dblclick',()=>win.document.documentElement.requestFullscreen?.().catch(()=>{}));
    mirrorProgramOutput();
  },{once:true});
  // The normal editor visibility handler releases media. Output sessions must
  // keep their single playback clock alive when OBS or another tab has focus.
  cancelAnimationFrame(rafId);clearTimeout(rafId);lastNow=performance.now();tick();
  mirrorProgramOutput();
  return {open:true,title,audio:'Capture the editor browser application audio in OBS.'};
}
function mirrorProgramOutput(){
  if(!programOutputActive())return;
  try{const source=$('#preview'),target=programWindow.document.querySelector('canvas');if(!target)return;
    if(target.width!==source.width||target.height!==source.height){target.width=source.width;target.height=source.height;}
    target.getContext('2d').drawImage(source,0,0);
  }catch(error){programWindow=null;console.warn('Program output closed or navigated',error);}
}
window.addEventListener('beforeunload',()=>{if(programOutputActive())programWindow.close();});

function unlockAudio() {
  // Browsers only allow media.play() after a user gesture. The play button
  // click is that gesture, so start (then let the loop steer) every active
  // audio element here, synchronously.
  const srcs = audioSources(playTime);
  if (audioContext && audioContext.state !== 'running') audioContext.resume().catch(error => console.warn('Audio context resume failed', error));
  for (const s of srcs) {
    const m = mediaById(s.mediaId); if (!m) continue;
    const a = getAudioEl(m,s.clipId),key=a.dataset.audioKey;
    setAudioGain(key, s.on ? s.gain : 0);
    a.playbackRate=s.rate||1;a.preservesPitch=true;
    try { a.currentTime = s.pos; } catch (e) {}
    if (s.on) { activeAudioIds.add(key); const pr = a.play(); if (pr) pr.catch(() => {}); }
    else if (!a.paused) a.pause();
  }
}
function play() {
  if (!timelineEnd()) return;
  drawNow();
  if (playTime >= timelineEnd() - 0.01) playTime = 0;
  playing = true; lastNow = performance.now();
  unlockAudio();
  $('#playBtn').classList.add('on');
  $('#playIcon').innerHTML = '<path d="M7 5h4v14H7zM13 5h4v14h-4z"/>';
  $('#previewEmpty').style.display = 'none';
}
function pause() {
  playing = false;
  $('#playBtn').classList.remove('on');
  $('#playIcon').innerHTML = '<path d="M8 5v14l11-7z"/>';
  for (const id in audioEls) if (!audioEls[id].paused) audioEls[id].pause();
  activeAudioIds.clear();picturesPlaying.clear();restPictures();
}
function togglePlay() { playing ? pause() : play(); }
function syncGlobalMuteButton() {
  const button = $('#muteBtn');
  button.classList.toggle('on', globalMute);
  button.setAttribute('aria-pressed', String(globalMute));
  button.title = globalMute ? 'Turn audio on' : 'Mute all audio';
  button.innerHTML = globalMute
    ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 5L6 9H2v6h4l5 4zM23 9l-6 6M17 9l6 6"/></svg>'
    : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 5L6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 010 7M18.5 5.5a9 9 0 010 13"/></svg>';
}
function stepFrame(d) { pause(); playTime = clamp(playTime + d / 24, 0, timelineEnd()); }
function seekTo(t) { playTime = clamp(t, 0, timelineEnd()); activeAudioIds.clear(); for(const el of Object.values(videoEls))el.pictureSeekedAt=0; }

/* ---------------- timeline render ---------------- */
let timelineRenderKey='';
function renderTimeline() {
  if(timelineEditPending||dragMedia)return;
  ensureCaptionManifest();ensureProductionView();
  const total = timelineCanvasEnd();
  const key=JSON.stringify({slug:state.slug,tracks:state.tracks,media:state.media.map(m=>[m.id,m.src,m.thumb,m.duration]),pxPerSec,LANE_OFFSET,selectedKeyframe,selectedTransition,timelineViewSeconds,captions:captionView.cues});
  if(key===timelineRenderKey){renderProductionBoard();updatePlayhead();return;}timelineRenderKey=key;
  if(timelinePreviewObserver)timelinePreviewObserver.disconnect();
  const body = $('#tlBody');
  const width = LANE_OFFSET + total * pxPerSec + 120;
  body.style.width = width + 'px';

  // ruler
  const ruler = $('#tlRuler');
  ruler.style.width = width + 'px';
  ruler.innerHTML = '';
  ruler.onpointerdown = onPlayheadDown;
  const step = niceStep(70 / pxPerSec);
  for (let t = 0; t <= total + 0.001; t += step) {
    const tick = div('tick'); tick.style.left = (LANE_OFFSET + t * pxPerSec) + 'px';
    const lab = document.createElement('label'); lab.textContent = fmtTick(t, step); tick.appendChild(lab);
    ruler.appendChild(tick);
  }
  const phhit = div('phhit'); phhit.style.left = (LANE_OFFSET + playTime * pxPerSec) + 'px';
  ruler.appendChild(phhit);

  // rows
  const rows = $('#tlRows'); rows.innerHTML = '';
  renderCaptionLanes(rows);
  for (const tr of state.tracks) {
    const hasTransform = tr.kind === 'video' && tr.clips.some(clipHasAnimation);
    const hasAudioAutomation=tr.kind==='audio'&&tr.clips.some(c=>c.audioFade&&((+c.audioFade.in||0)>0||(+c.audioFade.out||0)>0));
    const row = div('tlrow' + (tr.kind === 'audio' ? ' audio' : '') + ((hasTransform||hasAudioAutomation) ? ' has-keyframes' : '')+(tr.muted?' muted':''));
    if(tr.kind==='video'){
      const automationRows=Math.max(0,...tr.clips.map(c=>transformLanes(c).filter(x=>storedTransformPoints(x).length).length+transitionItems(c).length));
      if(automationRows)row.style.minHeight=(58+automationRows*23)+'px';
    }
    if(hasAudioAutomation)row.style.minHeight='81px';
    row.dataset.track = tr.id;
    const head = div('tlhead');
    head.title = 'Drag to reorder this lane';
    const nm = div('nm'); nm.textContent = tr.name; head.appendChild(nm);
    nm.title = 'Double-click to rename lane';
    nm.addEventListener('pointerdown',e=>{e.stopPropagation();onTrackDown(e,tr,row);});
    nm.addEventListener('dblclick',e=>{e.stopPropagation();const name=prompt('Rename lane',tr.name);if(name&&name.trim()&&name.trim()!==tr.name)api('/api/tracks/'+tr.id,{method:'PUT',body:{name:name.trim()}}).then(refresh).catch(err=>toast(err.message,'err'));});
    const ctl = div('ctl');
    const mute = document.createElement('button');
    mute.textContent = 'M'; mute.title = 'Mute track';
    if (tr.muted) mute.classList.add('on');
    mute.addEventListener('click', async () => {
      const next = !tr.muted;
      tr.muted = next; mute.classList.toggle('on', next);row.classList.toggle('muted',next);
      drawNow();
      try { await api('/api/tracks/' + tr.id, { method: 'PUT', body: { muted: next } }); } catch (e) { toast(e.message, 'err'); }
    });
    ctl.appendChild(mute);
    const CORE = ['V1','V2','A1'];
    if (!CORE.includes(tr.id)) {
      const rm = document.createElement('button');
      rm.textContent = '×'; rm.className='laneRemove'; rm.title = 'Remove track (and its clips)';
      rm.addEventListener('click', async () => {
        if (!confirm('Remove track "' + tr.name + '" and its clips?')) return;
        try { await api('/api/tracks/' + tr.id, { method: 'DELETE' }); toast('Removed ' + tr.name, 'ok'); refresh(); }
        catch (e) { toast(e.message, 'err'); }
      });
      ctl.appendChild(rm);
    }
    head.appendChild(ctl);ctl.addEventListener('pointerdown',e=>e.stopPropagation());
    const resize=document.createElement('button');resize.className='laneHeaderResize';resize.title='Drag to widen lane names';resize.setAttribute('aria-label','Resize lane headers');resize.addEventListener('pointerdown',beginLaneHeaderResize);head.appendChild(resize);row.appendChild(head);
    head.addEventListener('pointerdown', (e) => onTrackDown(e, tr, row));

    const lane = div('tlane');
    lane.dataset.track = tr.id; lane.dataset.kind = tr.kind;
    const grid = div('grid'); lane.appendChild(grid);
    for (const c of tr.clips) lane.appendChild(renderClip(tr, c));
    lane.addEventListener('dragover', (e) => { if (dragMedia) { e.preventDefault(); lane.classList.add('dropzone'); } });
    lane.addEventListener('dragleave', () => lane.classList.remove('dropzone'));
    lane.addEventListener('drop', (e) => onLaneDrop(e, tr, lane));
    lane.addEventListener('pointerdown', (e) => {
      if (e.target === lane || e.target.classList.contains('grid')) seekFromTimelinePointer(e, lane);
    });
    row.appendChild(lane); rows.appendChild(row);
  }
  $('#playhead').onpointerdown=onPlayheadDown;
  updatePlayhead();scheduleTimelineConnections();
}

let timelineConnectionFrame=0;
function scheduleTimelineConnections(){
 if(timelineConnectionFrame)return;
 timelineConnectionFrame=requestAnimationFrame(()=>{timelineConnectionFrame=0;renderTimelineConnections();});
}
function renderTimelineConnections(){
 const body=$('#tlBody');if(!body||!state)return;
 let svg=$('#timelineConnections');
 if(!svg){svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.id='timelineConnections';svg.setAttribute('aria-hidden','true');body.appendChild(svg);}
 svg.replaceChildren();const origin=body.getBoundingClientRect();
 const connect=(child,owner,active)=>{
  if(!child||!owner)return;const a=child.getBoundingClientRect(),b=owner.getBoundingClientRect();
  const above=a.top<b.top,x=a.left-origin.left+2,y=(above?a.bottom:a.top)-origin.top,end=(above?b.top:b.bottom)-origin.top;
  const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',`M ${x} ${y} V ${end} H ${b.left-origin.left+2}`);path.classList.toggle('active',!!active);svg.appendChild(path);
 };
 for(const child of body.querySelectorAll('.captionCue[data-owner-clip]'))connect(child,clipElById(child.dataset.ownerClip),sel?.id===child.dataset.caption||sel?.id===child.dataset.ownerClip);
 for(const track of state.tracks)for(const clip of track.clips)if(clip.audioClipId)connect(clipElById(clip.audioClipId),clipElById(clip.id),sel?.id===clip.id||sel?.id===clip.audioClipId);
}

function beginLaneHeaderResize(e){
  e.preventDefault();e.stopPropagation();const start=e.clientX,initial=LANE_OFFSET;document.body.classList.add('resizing-lane-headers');
  const move=ev=>{LANE_OFFSET=clamp(initial+ev.clientX-start,96,320);document.body.style.setProperty('--lane-head-w',LANE_OFFSET+'px');renderTimeline();};
  const up=()=>{saveProjectLayout();document.body.classList.remove('resizing-lane-headers');window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);};
  window.addEventListener('pointermove',move);window.addEventListener('pointerup',up);
}

function onTrackDown(e, tr, row) {
  if (e.target.closest('button')) return;
  e.preventDefault(); dragTrack = tr; row.classList.add('track-dragging');
  const ghost = div('track-drag-ghost'); ghost.textContent = '⠿  ' + tr.name; document.body.appendChild(ghost);
  const placeGhost = ev => { ghost.style.left = (ev.clientX + 14) + 'px'; ghost.style.top = (ev.clientY + 10) + 'px'; };
  placeGhost(e);
  let targetTrack = tr;
  const move = (ev) => {
    placeGhost(ev);
    $$('.tlrow.track-drop').forEach(r => r.classList.remove('track-drop'));
    const under = document.elementFromPoint(ev.clientX, ev.clientY);
    const candidateRow = under && under.closest('.tlrow');
    const candidate = candidateRow && state.tracks.find(x => x.id === candidateRow.dataset.track);
    if (candidate && candidate.id !== tr.id && candidate.kind === tr.kind) { targetTrack = candidate; candidateRow.classList.add('track-drop'); }
  };
  const up = async () => {
    window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up);
    $$('.tlrow').forEach(r => r.classList.remove('track-dragging','track-drop'));
    ghost.remove();
    if (targetTrack.id !== tr.id) {
      const targetIndex = state.tracks.findIndex(x => x.id === targetTrack.id);
      try { await api('/api/tracks/' + tr.id, {method:'PUT',body:{index:targetIndex}}); toast('Lane reordered', 'ok'); }
      catch (err) { toast(err.message, 'err'); }
    }
    dragTrack = null; refresh();
  };
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
}

async function waveformPeaks(m) {
  if (!m) return [];
  const key=state.slug+':'+m.id+':'+(m.asset_uid||m.src);
  if (waveformCache[key]) return waveformCache[key];
  waveformCache[key] = (async () => {
    try {
      if(m.kind==='video')return await editorTool('waveform',{media_id:m.id});
      const response=await fetch(mediaUrl(m)),buffer=await response.arrayBuffer(),Ctor=window.AudioContext||window.webkitAudioContext;
      if(!Ctor||!timelineAudioContext())return null;const decoded=await audioContext.decodeAudioData(buffer.slice(0)),channels=Array.from({length:decoded.numberOfChannels},(_,i)=>decoded.getChannelData(i)),count=Math.max(320,Math.min(2400,Math.ceil(decoded.duration*48))),peaks=[];
      for(let i=0;i<count;i++){const from=Math.floor(i*decoded.length/count),to=Math.max(from+1,Math.floor((i+1)*decoded.length/count));let peak=0;for(const data of channels)for(let p=from;p<to;p+=Math.max(1,Math.floor((to-from)/18)))peak=Math.max(peak,Math.abs(data[p]||0));peaks.push(peak);}
      return {peaks,duration:decoded.duration};
    }catch(error){console.warn('Waveform decode failed',error);return null;}
  })();return waveformCache[key];
}
async function renderWaveform(container,m,c){
  const waveform=await waveformPeaks(m);if(!container.isConnected||!waveform||!waveform.peaks.length)return;const peaks=waveform.peaks,duration=Math.max(.001,+waveform.duration||+m.duration||c.out),from=clamp(c.in/duration,0,1),to=clamp(c.out/duration,from,1),start=Math.floor(from*peaks.length),end=Math.max(start+1,Math.ceil(to*peaks.length)),visible=peaks.slice(start,end),bars=Math.min(180,visible.length),svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox',`0 0 ${bars*3} 40`);svg.setAttribute('preserveAspectRatio','none');
  for(let i=0;i<bars;i++){const p=visible[Math.min(visible.length-1,Math.floor(i*visible.length/bars))]||0,h=Math.max(2,p*36),r=document.createElementNS(svg.namespaceURI,'rect');r.setAttribute('x',String(i*3));r.setAttribute('y',String(20-h/2));r.setAttribute('width','1.7');r.setAttribute('height',String(h));r.setAttribute('rx','.8');svg.appendChild(r);}container.replaceChildren(svg);
}

const timelinePreviewRequests = new Map();
function loadTimelinePreview(media) {
  const key = state.slug + ':' + media.id + ':' + (media.asset_uid || media.src);
  if (!timelinePreviewRequests.has(key)) {
    const request = (async () => {
      for (let attempt = 0; attempt < 20; attempt++) {
        const result = await api('/api/timeline-preview', {method:'POST', body:{media_id:media.id}});
        if (result.ready) {
          const image = new Image(); image.src = result.url;
          await image.decode();
          return result;
        }
        await new Promise(resolve => setTimeout(resolve, 1000));
      }
      throw new Error('Timeline preview is still preparing');
    })();
    timelinePreviewRequests.set(key, request);
    request.catch(() => timelinePreviewRequests.delete(key));
  }
  return timelinePreviewRequests.get(key);
}
let timelinePreviewObserver=null;
function paintTimelinePreview(strip,media,clip){
 if(!('IntersectionObserver' in window)){paintTimelinePreviewNow(strip,media,clip);return;}
 if(!timelinePreviewObserver)timelinePreviewObserver=new IntersectionObserver(entries=>{for(const entry of entries)if(entry.isIntersecting){const node=entry.target;timelinePreviewObserver.unobserve(node);const request=node._timelinePreview;if(request){delete node._timelinePreview;paintTimelinePreviewNow(node,request.media,request.clip);}}},{root:$('#tlScroll'),rootMargin:'200px'});
 strip._timelinePreview={media,clip};timelinePreviewObserver.observe(strip);
}
function paintTimelinePreviewNow(strip, media, clip) {
  loadTimelinePreview(media).then(sheet => {
    if (!strip.isConnected) return;
    const width = strip.parentElement.getBoundingClientRect().width;
    const count = Math.max(1, Math.min(24, Math.ceil(width / 100)));
    const tiles = document.createDocumentFragment();
    for (let i = 0; i < count; i++) {
      const sourceTime = clipSourceTime(clip,(i+.5)/count*clipDuration(clip));
      const frame = Math.max(0, Math.min(sheet.count - 1, Math.floor(sourceTime / sheet.duration * sheet.count)));
      const tile = document.createElement('span');
      tile.style.backgroundImage = 'url(' + JSON.stringify(sheet.url) + ')';
      tile.style.backgroundSize = (sheet.count * 100) + '% 100%';
      tile.style.backgroundPosition = (frame / (sheet.count - 1) * 100) + '% 0';
      tiles.appendChild(tile);
    }
    strip.replaceChildren(tiles); strip.classList.add('contactSheet');
  }).catch(() => {}); // Existing poster stays visible when extraction is unavailable.
}

function renderClip(tr, c) {
  const m = mediaById(c.mediaId);
  const el = div('clip ' + (tr.kind === 'audio' ? 'audio' : (tr.id === 'V1' ? 'video' : 'overlay')));
  el.dataset.clip = c.id;
  el.style.left = (c.start * pxPerSec) + 'px'; // lane-relative (header already offsets the lane)
  el.style.width = Math.max(6, (clipDuration(c)) * pxPerSec) + 'px';
  if (sel && sel.type === 'clip' && sel.id === c.id) el.classList.add('sel');
  // Reuse the already generated poster. CSS repeats one decoded image across
  // the clip, so zooming needs no extraction jobs, requests or video decoders.
  if (tr.kind !== 'audio' && m && !c.detached) {
    const poster = m.thumb || (m.kind === 'image' ? m.src : null);
    if (poster || m.kind === 'video') {
      const strip = div('clipPoster');
      strip.style.backgroundImage = 'url(' + JSON.stringify(mediaPathUrl(poster)) + ')';
      el.appendChild(strip); el.classList.add('hasPoster');
      if (m.kind === 'video') paintTimelinePreview(strip, m, c);
    }
  }

  if (transitionItems(c).some(x=>x.enabled!==false)) { const b = div('trbadge'); el.appendChild(b); }
  if (c.muted) { const mf = div('mflag'); mf.textContent = 'M'; el.appendChild(mf); }
  if(tr.kind==='video'&&m?.hasAudio&&!c.detached){
    const wave=div('wave videoWave');wave.title='Embedded audio';el.appendChild(wave);
    if(c.muted)wave.classList.add('mutedWave');
    renderWaveform(wave,m,c);
  }
  const body = div('body');
  if (tr.kind === 'audio') {
    const w = div('wave'); body.appendChild(w); renderWaveform(w,m,c);
    const fades=c.audioFade||{},duration=Math.max(.05,clipDuration(c));
    w.style.setProperty('--fade-in',(clamp(+fades.in||0,0,duration)/duration*100)+'%');
    w.style.setProperty('--fade-out',(clamp(+fades.out||0,0,duration)/duration*100)+'%');
  }
  const cn = div('cn'); cn.textContent = (m ? m.name : '?') + (c.detached ? ' · audio' : ''); body.appendChild(cn);
  if (tr.kind !== 'audio') { const cd = div('cd'), clipZoom = Number.isFinite(+c.zoom) ? +c.zoom : 1; cd.textContent = fmtDur(clipDuration(c)) + (clipZoom !== 1 ? ' · ' + clipZoom.toFixed(1) + '×' : ''); body.appendChild(cd); }
  el.appendChild(body);
  const lanes = tr.kind === 'video' ? transformLanes(c).filter(x=>storedTransformPoints(x).length) : [];
  const clipTransitions = tr.kind==='video'?transitionItems(c):[];
  const hasAudioFades=tr.kind==='audio'&&!!c.audioFade&&((+c.audioFade.in||0)>0||(+c.audioFade.out||0)>0);
  const automationRows=lanes.length+clipTransitions.length+(hasAudioFades?1:0);if(automationRows)body.style.bottom=(4+automationRows*23)+'px';
  if(hasAudioFades)appendAudioFadeRail(el,c);
  lanes.forEach((lane,index)=>{
    const clipPoints=storedTransformPoints(lane);
    const rail = div('keyframeRail transformRail'+(lane.keyframes.enabled===false?' disabled':''));
    rail.style.bottom=(6+(clipTransitions.length+index)*23)+'px';
    const label = div('keyframeLabel');
    const a=clipPoints[0],b=clipPoints[clipPoints.length-1],positionChanged=Math.abs((+a.x||.5)-(+b.x||.5))>.001||Math.abs((+a.y||.5)-(+b.y||.5))>.001;
    label.textContent=(lane._layer?lane._layer.name:'Transform')+(lane.keyframes.enabled===false?' · off':'')+' · Zoom '+(+a.zoom||1).toFixed(2)+'× → '+(+b.zoom||1).toFixed(2)+'×'+(positionChanged?' · Position':''); rail.appendChild(label);
    const clipPx = Math.max(6,(clipDuration(c))*pxPerSec); const stackedAt = [];
    for (const point of clipPoints) {
      const diamond = document.createElement('button'); diamond.className = 'timelineKeyframe';
      if (selectedKeyframe && selectedKeyframe.clipId === c.id && selectedKeyframe.pointId === point.id) diamond.classList.add('selected');
      diamond.title = 'Transform · ' + point.zoom.toFixed(2) + '× · drag freely';
      diamond.style.left = (point.at * 100) + '%';
      const near = stackedAt.filter(at => Math.abs(at-point.at)*clipPx < 14).length; stackedAt.push(point.at);
      diamond.style.setProperty('--keyframe-stack',String(near));
      diamond.style.zIndex = String(7 + near);
      diamond.addEventListener('pointerdown', e => onKeyframeDown(e, lane, point.id, diamond)); rail.appendChild(diamond);
    }
    el.appendChild(rail);
  });
  clipTransitions.forEach((item,index)=>{
    const rail=div('keyframeRail transitionRail'+(item.enabled===false?' disabled':''));rail.dataset.transitionId=item.id;rail.style.bottom=(6+index*23)+'px';
    const ratio=clamp(+item.dur/Math.max(.05,clipDuration(c)),0,1),at=(item.edge||'start')==='end'?1-ratio:ratio;
    rail.style.setProperty('--transition-start',(item.edge||'start')==='end'?(at*100)+'%':'0%');rail.style.setProperty('--transition-size',(ratio*100)+'%');
    const label=div('keyframeLabel');label.textContent=((item.edge||'start')==='end'?'End':'Start')+' · '+item.type+' · '+(+item.dur).toFixed(2)+'s'+(item.enabled===false?' · off':'');rail.appendChild(label);
    const diamond=document.createElement('button');diamond.className='timelineKeyframe transitionKeyframe';
    if(selectedTransition&&selectedTransition.clipId===c.id&&selectedTransition.transitionId===item.id)diamond.classList.add('selected');
    diamond.title=((item.edge||'start')==='end'?'End':'Start')+' '+item.type+' · drag duration';diamond.style.left=(at*100)+'%';
    diamond.addEventListener('pointerdown',e=>onTransitionKeyframeDown(e,c,item.id,diamond));rail.appendChild(diamond);el.appendChild(rail);
  });
  const tl = div('trim l'); el.appendChild(tl);
  const trr = div('trim r'); el.appendChild(trr);

  el.addEventListener('pointerdown', (e) => onClipDown(e, tr, c, el));
  tl.addEventListener('pointerdown', (e) => onTrimDown(e, tr, c, 'l'));
  trr.addEventListener('pointerdown', (e) => onTrimDown(e, tr, c, 'r'));
  // double-click to rename (scene-backed clips rename the scene, which syncs
  // the media + timeline label; other clips rename their media)
  el.addEventListener('dblclick', (e) => { e.preventDefault(); renameClip(c, m); });
  return el;
}

function onTransitionKeyframeDown(e,c,transitionId,diamond){
  const items=transitionItems(c).map(x=>({...x})),item=items.find(x=>x.id===transitionId);if(!item)return;
  e.preventDefault();e.stopPropagation();selectedTransition={clipId:c.id,transitionId};selectedKeyframe=null;inspectorClipTab='animate';select({type:'clip',id:c.id});diamond.classList.add('selected');
  const rail=diamond.closest('.transitionRail'),clip=diamond.closest('.clip'),clipDur=Math.max(.05,clipDuration(c)),edge=item.edge||'start';
  playTime=c.start+(edge==='end'?clipDur-item.dur/2:item.dur/2);drawNow();
  const dragWidth=Math.max(24,(clip&&clip.getBoundingClientRect().width)||rail.getBoundingClientRect().width||clipDur*pxPerSec),pointerId=e.pointerId;
  let lastX=e.clientX,ratio=clamp((+item.dur||0)/clipDur,0,1),pendingDelta=0,raf=0;diamond.classList.add('dragging');document.body.classList.add('dragging-keyframe');
  const paint=()=>{raf=0;ratio=clamp(ratio+(edge==='end'?-pendingDelta:pendingDelta)/dragWidth,0,1);pendingDelta=0;const dur=ratio*clipDur,at=edge==='end'?1-ratio:ratio;item.dur=dur;c.transition=transitionPayload(items);diamond.style.left=(at*100)+'%';rail.style.setProperty('--transition-start',edge==='end'?(at*100)+'%':'0%');rail.style.setProperty('--transition-size',(ratio*100)+'%');const label=rail.querySelector('.keyframeLabel');if(label)label.textContent=(edge==='end'?'End':'Start')+' · '+item.type+' · '+dur.toFixed(2)+'s'+(item.enabled===false?' · off':'');playTime=c.start+(edge==='end'?clipDur-dur/2:dur/2);drawNow();};
  const move=ev=>{if(ev.pointerId!==pointerId||!Number.isFinite(ev.clientX))return;const raw=ev.clientX-lastX;lastX=ev.clientX;if(Math.abs(raw)>Math.max(120,dragWidth*.75))return;pendingDelta+=clamp(raw,-48,48);if(!raf)raf=requestAnimationFrame(paint)};
  const up=()=>{if(raf){cancelAnimationFrame(raf);paint()}diamond.classList.remove('dragging');document.body.classList.remove('dragging-keyframe');window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);putClip(c,{transition:c.transition});};window.addEventListener('pointermove',move);window.addEventListener('pointerup',up);
}

function onKeyframeDown(e, c, pointId, diamond) {
  e.preventDefault(); e.stopPropagation();
  if (document.activeElement && $('#inspector').contains(document.activeElement)) document.activeElement.blur();
  selectedTransition=null;
  const clicked = storedTransformPoints(c).find(p=>p.id===pointId);
  if (clicked) { playTime=c.start+clicked.at*Math.max(.05,clipDuration(c)); drawNow(); }
  selectedKeyframe={clipId:c.id,pointId}; inspectorClipTab='animate'; revealSelectedKeyframe=true; $$('.timelineKeyframe').forEach(x=>x.classList.toggle('selected',x===diamond)); select({type:'clip',id:c.id});
  if (diamond.setPointerCapture) { try { diamond.setPointerCapture(e.pointerId); } catch (_) {} }
  ensureTransformPoints(c); const rail = diamond.closest('.keyframeRail'); const point = c.keyframes.points.find(p=>p.id===pointId); if (!point) return;
  diamond.classList.add('dragging'); document.body.classList.add('dragging-keyframe');
  const grabOffset = e.clientX - (diamond.getBoundingClientRect().left + diamond.getBoundingClientRect().width/2);
  let pendingX = e.clientX-grabOffset, frame = 0;
  const paint = () => {
    frame = 0; const r = rail.getBoundingClientRect(); point.at = clamp((pendingX-r.left)/Math.max(1,r.width),0,1);
    diamond.style.left = (point.at*100) + '%'; playTime = c.start + point.at*Math.max(.05,clipDuration(c)); drawNow();
  };
  const move = ev => {
    pendingX = ev.clientX-grabOffset; if (!frame) frame = requestAnimationFrame(paint);
  };
  const up = () => { if (frame) { cancelAnimationFrame(frame); paint(); } c.keyframes.points.sort((a,b)=>a.at-b.at); diamond.classList.remove('dragging'); document.body.classList.remove('dragging-keyframe'); if (diamond.releasePointerCapture) { try { diamond.releasePointerCapture(e.pointerId); } catch (_) {} } window.removeEventListener('pointermove',move); window.removeEventListener('pointerup',up); putClip(c,{keyframes:c.keyframes}); };
  window.addEventListener('pointermove',move); window.addEventListener('pointerup',up);
}

function renameClip(c, m) {
  const cur = m ? m.name : '';
  const name = prompt('Rename', cur);
  if (name == null) return;
  const nm = name.trim();
  if (!nm || nm === cur) return;
  if (c.sceneId) {
    api('/api/scenes/' + c.sceneId, { method: 'PUT', body: { name: nm } }).then(refresh).catch(e => toast(e.message, 'err'));
  } else if (m) {
    api('/api/media/' + m.id, { method: 'PUT', body: { name: nm } }).then(refresh).catch(e => toast(e.message, 'err'));
  }
}

function laneTime(clientX, lane) {
  const r = lane.getBoundingClientRect();
  return (clientX - r.left) / pxPerSec;
}

// Pointer devices can emit several events per display frame. Keep only the
// latest position and flush it on release so the final edit is never lost.
function timelinePointerFrames(paint) {
  let frame=0, latest=null;
  const flush=()=>{if(frame)cancelAnimationFrame(frame);frame=0;if(latest){const event=latest;latest=null;paint(event);}};
  return {move:event=>{latest=event;if(!frame)frame=requestAnimationFrame(flush);},flush};
}
function beginTimelineEdit(){timelineEditPending++;clipMutationEpoch++;}
function endTimelineEdit(){timelineEditPending=Math.max(0,timelineEditPending-1);clipMutationEpoch++;}

/* clip move */
function onClipDown(e, tr, c, el) {
  if (e.button!==0 || e.target.closest('.trim')) return;
  e.preventDefault();
  selectedKeyframe = null;
  const duration=Math.max(.05,clipDuration(c));
  select({ type: 'clip', id: c.id });
  beginTimelineEdit();
  el.classList.add('timelineDragging');
  const startX = e.clientX; const origStart = c.start;
  let targetTrack = tr; let targetLane = el.closest('.tlane'); const sourceRow = targetLane.closest('.tlrow');
  const frames = timelinePointerFrames((ev) => {
    if (c.keyframes && tr.kind === 'video') {
      $$('.tlrow').forEach(row => {
        const track = state.tracks.find(x => x.id === row.dataset.track);
        if (track && track.kind === 'video') row.classList.toggle('has-keyframes', track.clips.some(x => x.id !== c.id && clipHasAnimation(x)));
      });
    }
    const under = document.elementFromPoint(ev.clientX, ev.clientY);
    const candidate = under && under.closest('.tlane');
    $$('.tlane.clip-dropzone').forEach(l => l.classList.remove('clip-dropzone'));
    if (candidate && candidate.dataset.kind === tr.kind) {
      targetLane = candidate; targetTrack = state.tracks.find(x => x.id === candidate.dataset.track) || tr; candidate.classList.add('clip-dropzone');
      if (el.parentElement !== candidate) candidate.appendChild(el);
      if (c.keyframes && tr.kind === 'video') {
        const targetRow = candidate.closest('.tlrow'); targetRow.classList.add('has-keyframes');
        if (targetRow !== sourceRow) sourceRow.classList.toggle('has-keyframes', tr.clips.some(x => x.id !== c.id && clipHasAnimation(x)));
      }
    }
    const dsec = targetTrack.id === tr.id ? (ev.clientX - startX) / pxPerSec : 0;
    const desired=targetTrack.id===tr.id?Math.max(0,origStart+dsec):Math.max(0,laneTime(ev.clientX,targetLane));
    c.start=resolvedClipStart(targetTrack,c.id,desired,duration);
    positionClip(el, c);
    // The existing display loop paints the fixed playhead preview. Avoid
    // a second canvas render for each pointer event.
  });
  const move=frames.move;
  const up = async (ev) => {
    frames.move(ev);frames.flush();
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', up);window.removeEventListener('pointercancel',up);
    $$('.tlane.clip-dropzone').forEach(l => l.classList.remove('clip-dropzone'));
    try { await api('/api/clips/' + c.id, { method: 'PUT', body: { start: c.start, trackId: targetTrack.id } }); if (targetTrack.id !== tr.id) toast('Clip moved to ' + targetTrack.name, 'ok'); } catch (err) { toast(err.message, 'err'); }
    el.classList.remove('timelineDragging');
    endTimelineEdit();
    refresh(true);
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', up);window.addEventListener('pointercancel',up);
}
function positionClip(el, c) { el.style.left = (c.start * pxPerSec) + 'px';scheduleTimelineConnections(); }

/* trim */
function onTrimDown(e, tr, c, which) {
  e.preventDefault(); e.stopPropagation();
  beginTimelineEdit();
  select({ type: 'clip', id: c.id });
  const media = mediaById(c.mediaId);
  const isStill=!!(media&&media.kind==='image');
  // Still images have no source endpoint. Their display duration is authored
  // on the timeline, so only a neighbouring clip (not an arbitrary 60-second
  // ceiling) may constrain the trim.
  const dur = media ? (isStill ? Number.POSITIVE_INFINITY : media.duration) : (clipDuration(c));
  const el = clipElById(c.id);
  const originalStart=+c.start||0,originalIn=+c.in||0,originalOut=+c.out||0;
  const originalDuration=Math.max(.05,clipDuration(c));
  const fixedRight=originalStart+originalDuration;
  const previousEnd=Math.max(0,...(tr.clips||[]).filter(other=>other.id!==c.id&&other.start+(clipDuration(other))<=originalStart+.000001).map(other=>other.start+(clipDuration(other))));
  const startX=e.clientX;
  const frames=timelinePointerFrames((ev) => {
    const delta=(ev.clientX-startX)/pxPerSec;
    if (which === 'l') {
      if(isStill){
        // A still has no source-time head to expose. Resize its display
        // duration instead, keeping the right edge fixed while the left edge
        // can extend back to the preceding clip (or the timeline start).
        const earliest=Math.max(previousEnd,fixedRight-dur),nextStart=clamp(originalStart+delta,earliest,fixedRight-.05);
        c.start=nextStart;c.in=originalIn;c.out=originalIn+(fixedRight-nextStart);
      }else{
        const reference={...c,in:0,out:dur},origin=clipTimelineTime(reference,originalIn),earliest=Math.max(previousEnd,originalStart-origin),nextStart=clamp(originalStart+delta,earliest,fixedRight-.05);
        c.start=nextStart;
        c.in=clamp(clipSourceTime(reference,origin+nextStart-originalStart),0,originalOut-.05);
        c.out=originalOut;
      }
    } else {
      const next=(tr.clips||[]).filter(other=>other.id!==c.id&&other.start>=originalStart).sort((a,b)=>a.start-b.start)[0];
      const maxOut=next?Math.min(dur,clipSourceTime({...c,out:dur},Math.max(.05,next.start-c.start))):dur;
      c.out = clamp(clipSourceTime({...c,in:originalIn,out:dur},clipDuration({...c,in:originalIn,out:originalOut})+delta), c.in + 0.05, maxOut);
    }
    positionClip(el, c);
    el.style.width = Math.max(6, (clipDuration(c)) * pxPerSec) + 'px';
    // The display loop refreshes the preview without changing transport time.
  });
  const move=frames.move;
  const up = async (ev) => {
    frames.move(ev);frames.flush();
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', up);window.removeEventListener('pointercancel',up);
    try { await api('/api/clips/' + c.id, { method: 'PUT', body: { start:c.start, in:c.in, out:c.out } }); } catch (err) { toast(err.message, 'err'); }
    endTimelineEdit();
    refresh(true);
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', up);window.addEventListener('pointercancel',up);
}

/* playhead drag */
function onPlayheadDown(e) {
  if(e.button!==0)return;
  e.preventDefault();e.stopPropagation();
  document.body.classList.add('scrubbing-timeline');
  const ruler = $('#tlRuler');
  const frames=timelinePointerFrames(ev=>{const r=ruler.getBoundingClientRect();seekTo((ev.clientX-r.left-LANE_OFFSET)/pxPerSec);});
  const move=frames.move;
  const up=ev=>{move(ev);frames.flush();document.body.classList.remove('scrubbing-timeline');window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);window.removeEventListener('pointercancel',up);};
  window.addEventListener('pointermove',move);window.addEventListener('pointerup',up);window.addEventListener('pointercancel',up);
  move(e);
}
function seekFromTimelinePointer(e, lane) {
  if (e.button !== 0) return;
  e.preventDefault();
  const r = lane.getBoundingClientRect();
  seekTo((e.clientX - r.left) / pxPerSec);
  drawNow();
}

/* ---------------- selection ---------------- */
function select(s) {
  const changed=!sel||!s||sel.type!==s.type||sel.id!==s.id;
  const previousActive=document.activeElement;
  if(changed&&previousActive&&$('#inspector').contains(previousActive))previousActive.blur();
  sel = s;
  if(changed&&s?.type==='caption')expandedTextStyles.add(state.slug+':'+s.id);
  if(changed)selectedTransition=null;
  $$('.clip').forEach(c => c.classList.remove('sel'));
  $$('.mtile').forEach(c => c.classList.remove('sel'));
  $$('.scene').forEach(c => c.classList.remove('sel'));
  $$('.captionCue').forEach(c=>c.classList.toggle('sel',s?.type==='caption'&&c.dataset.caption===s.id));
  $$('.captionOwnerHighlight').forEach(c=>c.classList.remove('captionOwnerHighlight'));
  // Selection is an editing action, not a transport action. The playhead only
  // moves through playback or an explicit seek on the ruler/timeline.
  if (s && s.type === 'clip') { const el = clipElById(s.id); if (el) el.classList.add('sel'); }
  if (s && s.type === 'media') { const el = document.querySelector('.mtile[data-media="' + s.id + '"]'); if (el) el.classList.add('sel'); }
  if (s && s.type === 'scene') { const el = document.querySelector('.scene[data-scene="' + s.id + '"]'); if (el) el.classList.add('sel'); const scene=state.scenes.find(x=>x.id===s.id),tile=scene&&document.querySelector('.mtile[data-media="'+scene.mediaId+'"]');if(tile)tile.classList.add('sel'); }
  if (s) setInspectorTab('inspect');
  const active = document.activeElement;
  const editingInspector = active && $('#inspector').contains(active) && (['INPUT','TEXTAREA','SELECT'].includes(active.tagName) || active.isContentEditable);
  // A newly selected clip always owns the Inspector immediately. An input in
  // the previous clip must never keep that clip's controls mounted.
  if (changed || !editingInspector) renderInspector();
  updateDetachAudioTool();scheduleTimelineConnections();
  drawNow();
}

function updateDetachAudioTool(){
  const tool=$('#detachAudioTool'),button=$('#detachAudioBtn');if(!tool||!button)return;
  const c=sel&&sel.type==='clip'?findClip(sel.id):null,tr=c&&trackOfClip(c),m=c&&mediaById(c.mediaId);
  const available=!!(c&&tr&&tr.kind==='video'&&m&&m.hasAudio&&!c.detached);
  tool.hidden=!available;button.disabled=!available;button.title=available?'Detach audio from '+m.name:'Select a video clip with attached audio';
}

/* ---------------- media bin ---------------- */
let dragMedia = null;
let mediaFolder = '', mediaQuery = '', mediaView = localStorage.getItem('omMediaView') || 'grid';
let projectSort = localStorage.getItem('omProjectSort') || 'modified';

const MEDIA_SORTS = {
  newest: { label: 'Newest', fn: (a, b) => (b.created || 0) - (a.created || 0) },
  oldest: { label: 'Oldest', fn: (a, b) => (a.created || 0) - (b.created || 0) },
  name: { label: 'Name A–Z', fn: (a, b) => (a.name || '').localeCompare(b.name || '') },
  nameDesc: { label: 'Name Z–A', fn: (a, b) => (b.name || '').localeCompare(a.name || '') }
};
let mediaSort = localStorage.getItem('omMediaSort') || 'newest';
let mediaRenderKey = '';

async function mediaMoveTo(ids, folder, conflict='ask') {
  try{await api('/api/media/move',{method:'POST',body:{ids,folder,conflict}});await refresh();return true;}
  catch(error){if(error.status===409&&error.data&&error.data.conflicts){openFolderConflictSheet(ids,folder,error.data.conflicts);return false;}toast(error.message,'err');return false;}
}
function openFolderConflictSheet(ids,folder,conflicts){
  const st={};const names=[...new Set(conflicts.map(x=>x.name))],listed=names.map(name=>'“'+name+'”').join(', ');
  composerSheetTemplate({id:'folder-conflict',mode:'folder-conflict',title:'Already in this folder',subtitle:listed+' '+(names.length===1?'is':'are')+' already in “'+folder+'”. Choose whether to replace '+(names.length===1?'it':'them')+' or keep both.',state:()=>st,
    middleHtml:()=>'',
    actionsHtml:()=>'<div class="sheetActions folderConflictActions"><button class="btn ghost" id="folderConflictCancel">Cancel</button><button class="btn ghost" id="folderConflictBoth">Keep both</button><button class="btn primary" id="folderConflictOverwrite">Overwrite</button></div>',
    bindActions:(box,s,ctl)=>{const choose=async mode=>{try{await api('/api/media/move',{method:'POST',body:{ids,folder,conflict:mode}});ctl.close();toast(mode==='overwrite'?'Existing media replaced':'Media moved and renamed','ok');await refresh();}catch(error){toast(error.message,'err');}};$('#folderConflictCancel').addEventListener('click',ctl.close);$('#folderConflictBoth').addEventListener('click',()=>choose('keep-both'));$('#folderConflictOverwrite').addEventListener('click',()=>choose('overwrite'));}
  });
}

function selectedMediaId(){
  if(!sel)return '';
  if(sel.type==='media')return sel.id;
  if(sel.type!=='scene')return '';
  const scene=state.scenes.find(s=>s.id===sel.id)||{};
  return scene.mediaId||((state.media||[]).find(m=>m.scene_id===sel.id)||{}).id||'';
}
function renderMedia() {
  const grid = $('#mediaGrid'); if (!grid) return;
  const q = mediaQuery.trim().toLowerCase();
  const all = state.media || [];
  const foldersAll = state.mediaFolders || [];
  const backTitle=$('#mediaBackTitle');
  if(backTitle){backTitle.innerHTML=mediaFolder?'<span aria-hidden="true">←</span> Go back':'Media';backTitle.disabled=!mediaFolder;backTitle.onclick=mediaFolder?()=>{mediaFolder='';mediaQuery='';const search=$('#mediaSearch');if(search)search.value='';renderMedia();}:null;}
  const addExisting=$('#mediaAddExisting');
  if(addExisting){addExisting.hidden=!mediaFolder;addExisting.onclick=mediaFolder?()=>openAddToFolderSheet():null;}
  const headBtn = $('#mediaNewFolder');
  if (headBtn) {
    headBtn.textContent = mediaFolder ? 'Edit folder' : 'Folder';
    // Keep the action bound to the current folder state even when the media
    // grid itself is preserved by the anti-blink render guard.
    headBtn.onclick = () => mediaFolder ? openEditFolderSheet() : openFolderComposer();
  }
  // Generation progress is polled every 1.5s. Keep the existing tile and
  // image nodes when the media panel's visible inputs have not changed;
  // replacing them on every poll makes decoded thumbnails flash in Safari.
  const nextRenderKey = JSON.stringify({
    project: state.slug || '', folder: mediaFolder, query: q,
    sort: mediaSort, view: mediaView,
    selected: selectedMediaId(),
    folders: foldersAll,
    folderMeta: state.mediaFolderMeta || {},
    media: all.map(m => [m.id, m.name, m.kind, m.src, m.thumb, m.folder, m.folder_link, m.folder_unique,
      m.status, m.duration, m.source,m.transcript,m.visual_index])
  });
  if (nextRenderKey === mediaRenderKey) return;
  mediaRenderKey = nextRenderKey;
  let items, folders = [];
  if (q) items = all.filter(m => (m.name || '').toLowerCase().includes(q) || (m.transcript?.words||[]).map(w=>w.word).join(' ').toLowerCase().includes(q) || (m.visual_index?.frames||[]).some(f=>(f.text||'').toLowerCase().includes(q)));
  else {
    items = all.filter(m => (m.folder || '') === mediaFolder);
    const prefix = mediaFolder ? mediaFolder + '/' : '';
    folders = foldersAll.filter(f => f.startsWith(prefix) && !f.slice(prefix.length).includes('/'));
  }

  folders.sort((a, b) => {
    const an = a.slice(a.lastIndexOf('/') + 1).toLowerCase(), bn = b.slice(b.lastIndexOf('/') + 1).toLowerCase();
    return an.localeCompare(bn);
  });
  const baseSort=(MEDIA_SORTS[mediaSort] || MEDIA_SORTS.newest).fn;
  const activityRank=m=>m.status==='running'?2:m.status==='queued'?1:0;
  items = items.slice().sort((a,b)=>activityRank(b)-activityRank(a)||baseSort(a,b));
  const hint = document.querySelector('#mediaBin .head .hint');
  if (hint) hint.style.display = mediaFolder ? 'none' : '';

  grid.classList.toggle('list', mediaView === 'list');
  grid.innerHTML = '';

  for (const f of folders) {
    const name = f.slice((mediaFolder ? mediaFolder + '/' : '').length);
    const count = all.filter(m => (m.folder || '') === f).length + foldersAll.filter(x => x.startsWith(f + '/')).length;
    const meta0 = (state.mediaFolderMeta || {})[f] || {};
    const fd = div('ftile');
    if (meta0.description) fd.title = meta0.description;
    fd.innerHTML = '<span class="fthumb">\ud83d\udcc1</span><div class="fmeta"><span class="fname">' + esc(name) + '</span><span class="fcount">' + count + '</span></div>';
    fd.addEventListener('click', () => { mediaFolder = f; mediaQuery = ''; const si = $('#mediaSearch'); if (si) si.value = ''; renderMedia(); });
    fd.addEventListener('dragover', e => { e.preventDefault(); fd.classList.add('dropok'); });
    fd.addEventListener('dragleave', () => fd.classList.remove('dropok'));
    fd.addEventListener('drop', e => {
      e.preventDefault(); fd.classList.remove('dropok');
      const id = e.dataTransfer.getData('text/plain');
      if (id) mediaMoveTo([id], f);
    });
    grid.appendChild(fd);
  }
  if (!items.length && !folders.length) {
    const e = div('mediaEmpty');
    if(q)e.textContent='No media matches your search.';
    else e.innerHTML='<span class="mediaEmptyGlyph" aria-hidden="true">✦</span><strong>'+(mediaFolder?'This folder is empty':'Start with some media')+'</strong><p>'+(mediaFolder?'Drop media here to keep it together.':'Import or generate an image, video, or song.')+'</p>';
    grid.appendChild(e); return;
  }
  if(q)renderFootageMatches(grid,q);
  for (const m of items) {
    const tile = div('mtile'); tile.dataset.media = m.id;
    if (selectedMediaId() === m.id) tile.classList.add('sel');
    const thumb = div('thumb');
    if (m.status === 'queued' || m.status === 'running') {
      const pending = div('generationPending'); pending.innerHTML = '<span></span><b>' + (m.status === 'running' ? 'Generating…' : 'Waiting in queue') + '</b>';
      thumb.appendChild(pending); tile.classList.add('pending');
    } else if (m.status === 'error') {
      const pending = div('generationPending error'); pending.innerHTML = '<b>Generation failed</b>'; thumb.appendChild(pending);
    } else if (m.kind === 'image') {
      const im = document.createElement('img');
      im.loading = 'lazy'; im.decoding = 'async'; im.src = mediaUrl(m);
      thumb.appendChild(im);
    }
    else if (m.kind === 'audio') {
      const icon = document.createElement('span');
      icon.className = 'audioThumb'; icon.textContent = '\u266B'; icon.setAttribute('aria-hidden', 'true');
      thumb.appendChild(icon); tile.classList.add('hasAudioThumb');
    }
    else {
      const v = document.createElement('video');
      v.src = mediaUrl(m); v.muted = true; v.preload = 'metadata'; v.playsInline = true; v.loop = true;
      if (m.thumb) v.poster = mediaPathUrl(m.thumb);
      if (m.thumb) {
        const poster = document.createElement('img');
        poster.className = 'videoPoster'; poster.loading = 'lazy'; poster.decoding = 'async';
        poster.src = mediaPathUrl(m.thumb); poster.alt = '';
        thumb.appendChild(poster); tile.classList.add('hasVideoPoster');
      }
      const startPreview = () => {
        try { v.currentTime = 0; } catch (_) {}
        const promise = v.play(); if (promise) promise.catch(() => tile.classList.remove('previewing'));
      };
      const stopPreview = () => {
        tile.classList.remove('previewing'); v.pause();
        try { v.currentTime = 0; } catch (_) {}
      };
      v.addEventListener('playing', () => tile.classList.add('previewing'));
      v.addEventListener('error', () => tile.classList.remove('previewing'));
      tile.addEventListener('mouseenter', startPreview);
      tile.addEventListener('mouseleave', stopPreview);
      tile.addEventListener('focusin', startPreview);
      tile.addEventListener('focusout', stopPreview);
      thumb.appendChild(v);
    }
    const kind = div('kind'); kind.textContent = m.kind === 'image' ? 'Img' : m.kind === 'audio' ? 'Aud' : (m.source === 'generated' ? 'Gen' : 'Vid'); thumb.appendChild(kind);
    const reveal = document.createElement('button'); reveal.className='tileReveal'; reveal.title=navigator.platform.toLowerCase().includes('mac')?'Reveal in Finder':'Show in file explorer'; reveal.setAttribute('aria-label',reveal.title); reveal.innerHTML='<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M2.75 5.5h5l1.5 1.75h8v7.25a1.5 1.5 0 0 1-1.5 1.5H4.25a1.5 1.5 0 0 1-1.5-1.5z"/><path d="M6.5 11h7m-2.25-2.25L13.5 11l-2.25 2.25"/></svg>';reveal.addEventListener('click',ev=>{ev.stopPropagation();revealMediaFile(m);});thumb.appendChild(reveal);
    const x = div('x'); x.textContent = '×'; x.title = ['queued','running'].includes(m.status) ? 'Cancel generation' : 'Delete media'; x.addEventListener('click', (ev) => { ev.stopPropagation(); deleteMedia(m); });
    thumb.appendChild(x); tile.appendChild(thumb);
    const meta = div('meta');
    const n = div('n'); n.textContent = m.name; meta.appendChild(n);
    const d = div('d'); d.textContent = fmtDur(m.duration); meta.appendChild(d);
    tile.appendChild(meta);
    tile.addEventListener('click', () => {
      const scene = state.scenes.find(s => s.mediaId === m.id || s.id === m.scene_id);
      // Generated stills are first-class media assets. Selecting one should
      // show the image inspector and preview, not the video-scene workflow.
      select(scene && m.kind !== 'image' ? { type: 'scene', id: scene.id } : { type: 'media', id: m.id });
    });
    tile.setAttribute('draggable', m.status && m.status !== 'ready' ? 'false' : 'true');
    tile.addEventListener('dragstart', (e) => {
      dragMedia = m;
      e.dataTransfer.setData('text/plain', m.id);
      e.dataTransfer.effectAllowed = 'copy';
      const ghost = div('dragghost');
      const g = m.kind === 'image' ? document.createElement('img') : document.createElement('video');
      g.src = mediaUrl(m); if (m.kind === 'image') {} ghost.appendChild(g);
      document.body.appendChild(ghost); e.dataTransfer.setDragImage(ghost, 60, 34);
      setTimeout(() => ghost.remove(), 0);
    });
    tile.addEventListener('dragend', () => { dragMedia = null; $$('.tlane').forEach(l => l.classList.remove('dropzone')); });
    grid.appendChild(tile);
  }
}

function revealMediaFile(m){if(!m)return;api('/api/reveal?path='+encodeURIComponent(m.src)).then(()=>toast(navigator.platform.toLowerCase().includes('mac')?'Revealed in Finder':'Shown in file explorer','ok')).catch(err=>toast(err.message,'err'));}
function revealMediaField(m){const f=div('field');const b=document.createElement('button');b.className='btn revealMediaBtn';b.textContent=navigator.platform.toLowerCase().includes('mac')?'Reveal in Finder':'Show in file explorer';b.addEventListener('click',()=>revealMediaFile(m));f.appendChild(b);return f;}

function onLaneDrop(e, tr, lane) {
  e.preventDefault(); lane.classList.remove('dropzone');
  let m = dragMedia;
  if (!m) { const id = e.dataTransfer.getData('text/plain'); m = mediaById(id); }
  if (!m) return;
  const t = laneTime(e.clientX, lane);
  // A sound has no picture, so it goes to the Audio track even when it lands on a video lane.
  if(m.kind==='audio'&&tr.kind==='video'){
    const audio=state.tracks.find(track=>track.kind==='audio');
    if(audio){tr=audio;lane=$('.tlane[data-track="'+tr.id+'"]')||lane;}
  }
  const isImg = m.kind === 'image';
  const clipDuration=isImg?3.0:m.duration;
  const clip = { trackId: tr.id, mediaId: m.id, start: resolvedClipStart(tr,null,Math.max(0,t),clipDuration), in: 0,
    out: isImg ? 3.0 : m.duration, zoom: 1.0,
    // A still is static by default. Motion is an authored effect chosen in
    // Transform/Magia; extracting a frame must never silently create a zoom.
    motion: isImg ? { type: 'none' } : null,
    transition: { type: 'cut', dur: 0 }, muted: false, detached: false };
  const pending={...clip,id:'pending-'+crypto.randomUUID()};
  beginTimelineEdit();tr.clips.push(pending);lane.appendChild(renderClip(tr,pending));
  api('/api/clips', { method:'POST', body:clip }).then(saved=>{
    Object.assign(pending,saved);toast('Added '+m.name+' to '+tr.name,'ok');
  }).catch(err=>{tr.clips=tr.clips.filter(c=>c!==pending);toast(err.message,'err');})
    .finally(()=>{endTimelineEdit();refresh(true);});
}

async function importFiles(files) {
  for (const f of files) {
    try {
      await api('/api/upload', { method: 'POST', raw: f, headers: { 'X-File-Name': encodeURIComponent(f.name), 'Content-Type': 'application/octet-stream' } });
    } catch (e) { toast('Import failed: ' + e.message, 'err'); }
  }
  toast('Imported ' + files.length + ' file' + (files.length > 1 ? 's' : ''), 'ok');
  refresh();
}
async function uploadReferenceFiles(files){
  for(const file of files){
    try{const m=await api('/api/upload',{method:'POST',raw:file,headers:{'X-File-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'}});if(['image','audio'].includes(m.kind))selRefs.add(m.id);else toast(file.name+' is not a supported image or audio reference','err');}
    catch(e){toast('Reference upload failed: '+e.message,'err');}
  }
  await refresh();renderGenerate();if($('#composerPicker').classList.contains('on')){selectedPickerItem=null;$('#composerPicker').classList.remove('detail-open');renderComposerPicker();}toast('References added to Media and this prompt','ok');
}

async function deleteMedia(m) {
  if(m.scene_id&&['queued','running'].includes(m.status)){
    if(!confirm('Cancel '+m.name+'? Any queued scene that depends on its final frame will also be canceled.'))return;
    try{const out=await api('/api/scenes/'+m.scene_id+'/cancel',{method:'POST'});if(sel&&((sel.type==='media'&&sel.id===m.id)||(sel.type==='scene'&&sel.id===m.scene_id)))sel=null;toast('Canceled '+(out.cancelled||[]).join(' and '),'ok');await refresh();}catch(e){toast(e.message,'err');}return;
  }
  if (!confirm('Delete "' + m.name + '" and its clips?')) return;
  try { await api('/api/media/' + m.id, { method: 'DELETE' }); if (sel && sel.type === 'media' && sel.id === m.id) sel = null; toast('Deleted ' + m.name, 'ok'); refresh(); }
  catch (e) { toast(e.message, 'err'); }
}

/* ---------------- inspector ---------------- */
function renderInspector({preserveScroll=false}={}) {
  const editingLayer=document.activeElement?.closest('.clipTextLayer');
  const editingOwner=sel?.type==='clip'?sel.id:sel?.type==='caption'?captionView.cues.find(cue=>cue.id===sel.id)?.owner_clip_id:null;
  if(editingLayer&&document.activeElement.tagName==='TEXTAREA'&&editingLayer.dataset.clipOwner===editingOwner)return;
  // A background poll must not take the cursor out of a song edit being typed.
  if(preserveScroll&&document.activeElement?.matches('.songEditField input,.songEditField textarea,.songEditField select'))return;
  const scroller=$('#rightCol'),previousScroll=preserveScroll&&scroller?scroller.scrollTop:0;
  const body = $('#inspBody'); const hint = $('#inspHint');
  // Background job polling calls renderAll repeatedly. Replacing an actively
  // playing preview destroys its media element and makes playback stop at the
  // next poll, so leave that inspector intact until the user pauses or it ends.
  const playingPreview=$('.inspectorMediaPreview video, .inspectorMediaPreview audio',body);
  if(preserveScroll&&playingPreview&&!playingPreview.paused&&!playingPreview.ended)return;
  // Background job polls also fire while a preview is paused/idle. Rebuilding
  // the native <audio>/<video> control on every poll remounts it and refetches
  // metadata, which makes the scrubber and time blink. Keep the inspector intact
  // across polls whenever the selected media asset is unchanged (its versioned
  // src is stable until regeneration replaces it).
  if(preserveScroll&&sel&&(sel.type==='media'||sel.type==='scene')){const cur=sel.type==='media'?mediaById(sel.id):mediaById((state.scenes.find(s=>s.id===sel.id)||{}).mediaId);const priorPreview=$('.inspectorMediaPreview',body);const want=cur?mediaUrl(cur):'';if(priorPreview&&priorPreview.dataset.src===want)return;}
  const priorPrompt=$('.sceneSourcePrompt',body),promptState=priorPrompt?{scrollTop:priorPrompt.scrollTop,start:priorPrompt.selectionStart,end:priorPrompt.selectionEnd}:null;
  const priorLyrics=$('.musicInspectorLyrics pre',body),lyricsScrollTop=priorLyrics?priorLyrics.scrollTop:0;
  const openProvenance=new Set($$('.promptProvenance[open]',body).map(node=>node.dataset.provenance));
  const restoreScroll=()=>{if(preserveScroll&&scroller)scroller.scrollTop=previousScroll;const prompt=$('.sceneSourcePrompt',body);if(prompt&&promptState)prompt.scrollTop=promptState.scrollTop;const lyrics=$('.musicInspectorLyrics pre',body);if(preserveScroll&&lyrics)lyrics.scrollTop=lyricsScrollTop;$$('.promptProvenance',body).forEach(node=>{if(openProvenance.has(node.dataset.provenance))node.open=true;});};
  body.className = '';
  body.innerHTML = '';
  if (!sel) { hint.textContent = ''; body.innerHTML = '<div class="insp-empty">Select a <b>clip</b> on the timeline to edit it, or a <b>media</b> item to see its details.</div>'; restoreScroll(); return; }
  if (sel.type === 'caption') {
    const cue=captionView.cues.find(cue=>cue.id===sel.id),owner=cue?.owner_clip_id&&findClip(cue.owner_clip_id);
    if(owner){inspectorClipTab='captions';renderClipInsp(body,hint,owner.id);}
    else renderCaptionInspector(body,sel.id);
    restoreScroll();return;
  }
  if (sel.type === 'media') { renderMediaInsp(body, hint, sel.id); restoreScroll(); return; }
  if (sel.type === 'scene') { renderSceneInsp(body, hint, sel.id); restoreScroll(); return; }
  renderClipInsp(body, hint, sel.id);
  restoreScroll();
}

async function copyInspectorText(value,button,label){
  const text=String(value||'');
  try{
    if(navigator.clipboard&&window.isSecureContext)await navigator.clipboard.writeText(text);
    else{const helper=document.createElement('textarea');helper.value=text;helper.setAttribute('readonly','');helper.style.cssText='position:fixed;left:-9999px;top:0';document.body.appendChild(helper);helper.select();if(!document.execCommand('copy'))throw new Error('Copy unavailable');helper.remove();}
    const original=button.textContent;button.textContent='Copied';button.classList.add('copied');toast(label+' copied','ok');setTimeout(()=>{if(button.isConnected){button.textContent=original;button.classList.remove('copied');}},1200);
  }catch(error){toast('Could not copy '+label.toLowerCase(),'err');}
}
function inspectorFieldHeading(labelText,value){
  const heading=div('inspectorFieldHeading'),label=document.createElement('label'),button=document.createElement('button');
  label.textContent=labelText;button.type='button';button.className='inspectorCopyBtn';button.textContent='Copy';button.setAttribute('aria-label','Copy '+labelText.toLowerCase());
  button.addEventListener('click',()=>copyInspectorText(value,button,labelText));heading.append(label,button);return heading;
}

function inspectorNameField(value, save) {
  const field=div('field'),label=document.createElement('label'),input=document.createElement('input');
  label.textContent='Name';input.className='txt';input.value=value||'';input.spellcheck=false;
  const commit=()=>{const next=input.value.trim();if(!next){input.value=value||'';return;}if(next!==value)save(next);};
  input.addEventListener('change',commit);
  input.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();input.blur();}});
  field.appendChild(label);field.appendChild(input);return field;
}

/* The name is the inspector's title. It is edited in place. */
function inspectorTitleField(value,save){
  const field=inspectorNameField(value,save),input=$('input',field);
  field.className='inspectorTitle';$('label',field).remove();
  input.setAttribute('aria-label','Name');input.title='Rename';return field;
}

/* What made this item, from its scene when that still exists or from its own record. */
function generationSource(m){
  const g=m?.generation||{},scene=state.scenes.find(s=>s.id===m?.scene_id||s.mediaId&&s.mediaId===m?.id);
  const type=scene?.generation_type||g.type||(g.prompt?m.kind:''),params={...(g.params||{}),...(scene?.params||{})};
  const models=type==='image'?imageModelCards():type==='video'?videoBackendCards():[];
  let model=type==='image'?g.image_model||scene?.image_model||params.image_model:type==='video'?g.backend:'';
  if(type==='image'&&!models.some(item=>item.id===model))model='';
  if(type==='video'&&!models.some(item=>item.id===model))model='';
  return {type,params,model,models,prompt:scene?.original_prompt||g.original_prompt||scene?.prompt||g.prompt||'',scene,
    references:scene?.reference_media_ids||g.reference_media_ids||[],source:scene?.source_media_id||g.source_media_id||'',frame:scene?.source_frame||'last',
    characters:scene?.character_ids||[],characterReferences:scene?.character_reference_ids||{},skill:scene?.prompt_skill_id||g.prompt_skill_id||''};
}
function videoBackendCards(){
  const ready=id=>!!(engine?.video_backends||[]).find(item=>item.id===id)?.ready;
  return [{id:'h3-metal',name:'MiniMax H3',available:ready('h3-metal')},{id:'h3mlx',name:'H3MLX',available:ready('h3mlx')},{id:'fastvideo',name:'FastVideo',available:ready('fastvideo')}];
}
/* Images and videos can be made again with another installed model, like speech. */
function otherModelButtons(m){
  const made=generationSource(m);
  if(!['image','video'].includes(made.type)||!made.prompt||m.generation?.engine==='huashu-motion')return [];
  const active=made.type==='image'?currentImageModel():engine?.h3_backend,current=made.model||active;
  const others=made.models.filter(item=>item.id!==current),ready=others.filter(item=>item.available);
  if(!ready.length)return others.length?[toolButton('Get another '+made.type+' model to compare',openModelLibrary)]:[];
  return ready.map(item=>toolButton('Run same with '+item.name,button=>runVisualWithOtherModel(made,item,button)));
}
async function runVisualWithOtherModel(made,other,button){
  button.disabled=true;
  try{
    if(made.type==='image')await selectImageBackend(other.id);
    else{await api('/api/models/select',{method:'POST',body:{kind:'h3_backend',model_id:other.id,role:'video_generation'}});await refresh(true);}
    setHubView('editor');setInspectorTab('generate');$('#genType').value=made.type;applyGenerationType();
    const missing=fillVisualComposer(made);
    toast(missing?'Some references are no longer in Media. Check them before you generate.':other.name+' is active with the same settings. Review and generate.',missing?'warn':'ok');
    $('#genBtn').focus();
  }finally{button.disabled=false;}
}
function fillVisualComposer(made){
  const p=made.params,choose=(id,value)=>{const select=$('#'+id);if(value!==undefined&&[...select.options].some(option=>option.value===String(value)))select.value=String(value);};
  $('#genPrompt').value=made.prompt;
  if(p.seed!==undefined)$('#genSeed').value=p.seed;
  if(p.width&&p.height){choose('genAspect',canvasAspect({width:+p.width,height:+p.height}));choose('genResolution',Math.max(+p.width,+p.height)>2048?'4k':Math.max(+p.width,+p.height)>1408?'2k':Math.max(+p.width,+p.height)>=768?'native':'preview');}
  choose('genQuality',p.quality);choose('genAudioMode',p.audio_mode);
  if(made.type==='video'){
    // FastVideo needs at least five seconds and always uses eight steps.
    if(p.frames)$('#genFrames').value=Math.max(+$('#genFrames').min||8,+p.frames);
    if(p.steps&&engine?.h3_backend!=='fastvideo')$('#genSteps').value=made.model==='fastvideo'?30:p.steps;
    updateSecsHint();
  }
  const available=made.references.filter(id=>mediaById(id));selRefs=new Set(available);
  selChars=new Set(made.characters.filter(id=>state.characters.some(c=>c.id===id)));
  selectedCharRefs=new Map([...selChars].filter(id=>made.characterReferences[id]).map(id=>[id,new Set(made.characterReferences[id])]));
  const opening=made.type==='video'&&mediaById(made.source);
  sourceSelection=opening?{mediaId:opening.id,frame:made.frame,name:opening.name}:null;
  activePromptSkill=(SKILL_CATALOG||[]).find(skill=>skill.id===made.skill)||null;
  renderActivePromptSkill();renderSourceContext();renderGenerate();
  return available.length!==made.references.length||selChars.size!==made.characters.length||made.type==='video'&&!!made.source&&!opening;
}

function generationMetadataField(m){
 const g=m.generation;if(!g||g.type!=='avatar'&&!g.prompt&&!g.lyrics&&!g.params?.lyrics)return null;
 const field=div('field generationMetadata'),made=generationSource(m),p=g.params||{};
 const words=(label,value)=>{if(!value)return;const text=document.createElement('p');text.className='generationWords';text.tabIndex=0;text.textContent=value;field.append(inspectorFieldHeading(label,value),text);};
 words(g.type==='speech'?'Script':'Prompt',made.prompt||g.prompt);
 words('Lyrics',g.performed_lyrics||g.lyrics||p.lyrics);
 const facts=[['Model',made.models.find(item=>item.id===made.model)?.name||g.engine||g.backend||p.music_model||g.model],['Seed',p.seed],['Steps',p.steps],['Created for',g.music_context?.purpose]].filter(([,value])=>value!==undefined&&value!==null&&value!=='');
 if(facts.length)field.appendChild(inspectorFacts(facts));
 if(g.params){const details=document.createElement('details'),summary=document.createElement('summary'),text=document.createElement('pre'),all=JSON.stringify(g.params,null,2);summary.textContent='All settings';text.textContent=all;const copy=toolButton('Copy settings',button=>copyInspectorText(all,button,'Settings'));details.append(summary,text,copy);field.appendChild(details);}
 if(m.kind==='audio'&&(g.performed_lyrics||g.lyrics||g.params?.lyrics)&&String(g.performed_lyrics||g.lyrics||g.params?.lyrics).split('\n').some(line=>line.trim()&&!/^\[.*\]$/.test(line.trim()))){
  field.appendChild(magiaChatAction('Use lyrics as captions',()=>{const c=state.tracks.filter(t=>t.kind==='audio').flatMap(t=>t.clips).find(c=>c.mediaId===m.id);if(!c){toast('Add this song to an audio track first','warn');return;}sel={type:'clip',id:c.id};openTimelineMagia();sendMagiaChat('Use the saved song lyrics as captions.');},'btn ghost'));
 }
 if(g.type==='speech'&&g.params?.speech_model){const other=speechModels().find(item=>item.id!==g.params.speech_model);if(other)field.appendChild(toolButton('Run same with '+other.name,button=>runSpeechWithOtherModel(g,other,button)));}
 field.append(...otherModelButtons(m));
 if(m.transcript?.lyric_coverage!==undefined){const status=document.createElement('p');status.textContent=`Lyrics aligned: ${Math.round(m.transcript.lyric_coverage*100)}%. Review word timing before export.`;field.appendChild(status);if(m.transcript.unaligned_lyrics?.length){const missing=document.createElement('p');missing.textContent='Unaligned words: '+m.transcript.unaligned_lyrics.join(' ');field.appendChild(missing);}}
 return field;
}
function inspectorFacts(rows){
 const list=document.createElement('dl');list.className='inspectorFacts';
 for(const [label,value] of rows){const name=document.createElement('dt'),text=document.createElement('dd');name.textContent=label;value instanceof Node?text.appendChild(value):text.textContent=String(value);list.append(name,text);}
 return list;
}
/* Song edits run on the local ACE Music engine. Each one makes a new song in Media. */
const SONG_EDITS=[
  {id:'replace',name:'Replace a section',help:'Write new music between two times. The rest of the song stays.',fields:['from','to','length'],words:true},
  {id:'insert',name:'Insert music',help:'Add new music at a point in the song.',fields:['from','length'],words:true},
  {id:'remove',name:'Remove a section',help:'Cut out the music between two times and join the rest.',fields:['from','to']},
  {id:'extend',name:'Extend the ending',help:'Add new music after the end of the song.',fields:['length'],words:true},
  {id:'continue',name:'Rewrite from a point',help:'Keep the start and write the rest of the song again.',fields:['from'],words:true},
  {id:'rerender',name:'Render again',help:'Keep the same notes and words, and render the audio again.',fields:['strength']}
];
const songEditDrafts={};
function songEditField(m,clip){
  if(!m||m.kind!=='audio'||m.status&&m.status!=='ready')return null;
  const status=engine?.ace_music||{},made=m.generation?.engine==='ace-music'||!!m.ace_song_id;
  if(!status.ready)return null;
  const duration=+m.duration||0,round=value=>Math.round(value*100)/100;
  if(!songEditDrafts[m.id]){
    const at=clip&&playTime>=clip.start&&playTime<clip.start+clipDuration(clip)?(+clip.in||0)+(playTime-clip.start)*(+clip.speed||1):duration/3;
    const from=round(clamp(at,Math.min(1,duration/2),Math.max(1,duration-1)));
    songEditDrafts[m.id]={open:false,action:'replace',from,to:round(Math.min(duration,from+8)),length:'',strength:1,hissyfilter:0,lyrics:String(m.generation?.params?.lyrics||''),description:String(m.generation?.prompt||'')};
  }
  const draft=songEditDrafts[m.id],field=document.createElement('details'),summary=document.createElement('summary'),content=div('songEditContent');
  field.className='field songEditField';field.open=draft.open;summary.textContent='Edit song';field.append(summary,content);field.addEventListener('toggle',()=>{draft.open=field.open;});
  const note=(text,button)=>{const p=document.createElement('p');p.textContent=text;content.appendChild(p);if(button)content.appendChild(button);return field;};
  if(status.outdated)return note('Update ACE Music to edit songs. Open Models and select Check for updates.',toolButton('Open Models',()=>setHubView('settings')));
  if(!made&&!status.encoder)return note('Editing a song that ACE Music did not make needs its audio encoder.',toolButton('Get the audio encoder',openModelAddons));
  const labelled=(text,input)=>{const wrap=div('field'),label=document.createElement('label');label.textContent=text;input.classList.add('txt');input.setAttribute('aria-label',text);wrap.append(label,input);return wrap;};
  const number=(name,text,min,max,step,placeholder)=>{const input=document.createElement('input');input.type='number';input.min=min;input.max=max;input.step=step;input.value=draft[name];if(placeholder)input.placeholder=placeholder;input.addEventListener('input',()=>{draft[name]=input.value;});return labelled(text,input);};
  const words=(name,text,rows)=>{const input=document.createElement('textarea');input.rows=rows;input.spellcheck=false;input.value=draft[name];input.addEventListener('input',()=>{draft[name]=input.value;});return labelled(text,input);};
  const select=document.createElement('select');select.innerHTML=SONG_EDITS.map(item=>'<option value="'+item.id+'">'+esc(item.name)+'</option>').join('');select.value=draft.action;
  const options=div('songEditOptions');content.append(labelled('Change',select),options);
  const render=()=>{
    const edit=SONG_EDITS.find(item=>item.id===draft.action);options.replaceChildren();
    const help=document.createElement('p');help.textContent=edit.help;options.appendChild(help);
    const row=div('songEditTimes');
    if(edit.fields.includes('from'))row.appendChild(number('from',edit.id==='insert'||edit.id==='continue'?'At (seconds)':'From (seconds)',0,duration,.01));
    if(edit.fields.includes('to'))row.appendChild(number('to','To (seconds)',0,duration,.01));
    if(edit.fields.includes('length'))row.appendChild(number('length','New music (seconds)',.1,600,.1,edit.id==='replace'?'Same length':'8'));
    if(edit.fields.includes('strength'))row.appendChild(number('strength','Variation (0.05 to 1)',.05,1,.05));
    options.appendChild(row);
    if(edit.words){options.append(words('description','Description',3),words('lyrics','Lyrics (the whole song, with your changes)',6));}
    else if(!made)options.appendChild(words('description','Describe the song',3));
    if(status.encoder)options.appendChild(number('hissyfilter','Hissyfilter (0 to 1)',0,1,.05));
  };
  select.addEventListener('change',()=>{draft.action=select.value;render();});render();
  const make=toolButton('Make new version',async button=>{
    const edit=SONG_EDITS.find(item=>item.id===draft.action),song={action:edit.id,media_id:m.id};
    for(const name of edit.fields){const value=draft[name]===''&&name==='length'&&edit.id!=='replace'?8:draft[name];if(value!=='')song[name]=Number(value);}
    if(edit.words||!made)song.description=draft.description.trim();
    if(edit.words)song.lyrics=draft.lyrics.trim();
    button.disabled=true;
    try{
      const scene=await api('/api/scenes',{method:'POST',body:{generation_type:'music',params:{song_edit:song,seed:Math.floor(Math.random()*1e9),...(status.encoder&&+draft.hissyfilter?{hissyfilter:+draft.hissyfilter}:{})}}});
      await api('/api/scenes/'+scene.id+'/generate',{method:'POST',body:{}});
      toast('Song edit queued. The new version will appear in Media.','ok');await refresh(true);
    }finally{button.disabled=false;}
  });
  make.className='btn primary';content.appendChild(make);
  return field;
}
let musicDraftContext=null;
function useMagiaMusicBrief(brief){
 musicDraftContext=brief;closeTimelineMagia();setHubView('editor');setInspectorTab('generate');$('#genType').value='music';applyGenerationType();$('#musicPrompt').value=brief.prompt;$('#musicLyrics').value=brief.lyrics||'[Instrumental]';$('#musicVocal').value='instrumental';$('#musicPrompt').dispatchEvent(new Event('input',{bubbles:true}));$('#musicVocal').dispatchEvent(new Event('change',{bubbles:true}));$('#musicPrompt').focus();toast('Soundtrack draft ready to edit and generate','ok');
}
function renderMediaInsp(body, hint, id) {
  const m = mediaById(id); if (!m) { sel = null; return renderInspector(); }
  hint.textContent = 'media';
  body.classList.add('mediaInspector');
  body.appendChild(inspectorTitleField(m.name,name=>api('/api/media/'+m.id,{method:'PUT',body:{name}}).then(refresh).catch(e=>toast(e.message,'err'))));
  const pathLink=document.createElement('a');
  pathLink.className='pathlink';pathLink.textContent=m.src;pathLink.title='Reveal in Finder';
  pathLink.href='/api/reveal?path='+encodeURIComponent(m.src);
  pathLink.addEventListener('click',e=>{e.preventDefault();revealMediaFile(m);});
  const rows=[];
  if(m.kind!=='image')rows.push(['Duration',fmtDur(m.duration)]);
  if(m.w&&m.h)rows.push(['Size',m.w+' × '+m.h]);
  if(m.kind==='video')rows.push(['Sound',m.hasAudio?'Yes':'No']);
  rows.push(['File',pathLink]);
  const facts=div('field inspectorSection');facts.appendChild(inspectorFacts(rows));body.appendChild(facts);
  const preview=div('inspectorMediaPreview');
  if(m.kind==='image'){const image=document.createElement('img');image.src=mediaUrl(m);image.alt=m.name;preview.appendChild(image);}
  else if(m.kind==='audio'){const audio=document.createElement('audio');audio.src=mediaUrl(m);audio.controls=true;audio.preload='metadata';preview.appendChild(audio);}
  else{const video=document.createElement('video');video.src=mediaUrl(m);video.controls=true;video.muted=true;video.playsInline=true;if(m.thumb)video.poster=mediaPathUrl(m.thumb);preview.appendChild(video);}
  preview.dataset.src=mediaUrl(m);
  body.appendChild(preview);const generation=generationMetadataField(m);if(generation)body.appendChild(generation);
  const songEdit=songEditField(m);if(songEdit)body.appendChild(songEdit);
  const actions=div('inspectorMediaActions');const reveal=document.createElement('button');reveal.className='btn ghost';reveal.textContent=navigator.platform.toLowerCase().includes('mac')?'Reveal in Finder':'Show in explorer';reveal.addEventListener('click',()=>revealMediaFile(m));
  const db=document.createElement('button');db.className='btn ghost danger';db.textContent='Delete media';db.addEventListener('click',()=>deleteMedia(m));actions.appendChild(reveal);actions.appendChild(db);body.appendChild(actions);
  if(m.kind==='video'&&(m.source==='generated'||m.scene_id))body.appendChild(continuityStyleUpdateField(m.id));
}

function continuityStyleUpdateField(mediaId){const f=div('field continuityUpdateField'),copy=document.createElement('p'),button=document.createElement('button');copy.textContent='Use this generation and the project history to rebuild the continuity style.';button.className='btn ghost continuityUpdateBtn';button.textContent='✦ Update project style';button.addEventListener('click',()=>createOrUpdateContinuityStyle(mediaId,button));f.append(copy,button);return f;}

function sceneReferenceField(sc){
  const field=div('field sceneReferences'),label=document.createElement('label'),strip=div('sceneReferenceStrip'),items=[],seen=new Set();label.textContent='References used';
  const add=(media,text,kind)=>{if(!media||seen.has(media.id))return;seen.add(media.id);items.push({media,text,kind});};
  if(sc.source_media_id){const source=mediaById(sc.source_media_id);add(source,(source&&source.name)||'Opening frame','Continuity');}
  const frameOnly=!!sc.source_media_id&&String(sc.continuity_mode||'frame')!=='reference';
  if(!frameOnly){for(const [characterId,ids] of Object.entries(sc.character_reference_ids||{})){const character=state.characters.find(c=>c.id===characterId);for(const id of ids||[])add(mediaById(id),(character&&character.name)||'Cast','Cast');}for(const id of sc.reference_media_ids||[])add(mediaById(id),(mediaById(id)||{}).name||'Reference','Visual');}
  if(!items.length){const empty=div('d');empty.textContent='No visual references were sent.';strip.appendChild(empty);}else for(const item of items){const tile=div('sceneReferenceTile'),src=item.media.thumb?mediaPathUrl(item.media.thumb):mediaUrl(item.media);tile.innerHTML='<img src="'+esc(src)+'" alt=""><span>'+esc(item.text)+'</span><b>'+esc(item.kind)+'</b>';strip.appendChild(tile);}
  field.append(label,strip);return field;
}

function renderSceneInsp(body, hint, id) {
  const sc = state.scenes.find(x => x.id === id);
  if (!sc) { sel = null; return renderInspector(); }
  hint.textContent = '';
  const isSpeech=sc.generation_type==='speech',isAvatar=sc.generation_type==='avatar',isMusic=sc.generation_type==='music'||isSpeech||isAvatar;
  body.classList.add('sceneInspector');
  if(['queued','running'].includes(sc.status))body.appendChild(generationProgressField(sc));
  if(sc.status==='error')body.appendChild(generationErrorField(sc));
  body.appendChild(inspectorTitleField(sc.name,name=>api('/api/scenes/'+sc.id,{method:'PUT',body:{name}}).then(refresh).catch(e=>toast(e.message,'err'))));
  const sceneMedia=mediaById(sc.mediaId);if(sceneMedia)body.appendChild(revealMediaField(sceneMedia));
  if(isMusic&&sceneMedia&&sceneMedia.kind==='audio'){const preview=div('inspectorMediaPreview');const audio=document.createElement('audio');audio.src=mediaUrl(sceneMedia);audio.controls=true;audio.preload='metadata';preview.dataset.src=mediaUrl(sceneMedia);preview.appendChild(audio);body.appendChild(preview);const songEdit=songEditField(sceneMedia);if(songEdit)body.appendChild(songEdit);}

  // Editable source plus immutable execution provenance.
  const pf = div('field scenePromptField'); pf.appendChild(inspectorFieldHeading(isSpeech?'Script':'Source prompt',sc.prompt||''));
  const pta = document.createElement('textarea'); pta.className = 'txt sceneSourcePrompt'; pta.value = sc.prompt || '';
  pta.addEventListener('change', () => { const v = pta.value.trim(); if (v !== (sc.prompt || '')) api('/api/scenes/' + sc.id, { method: 'PUT', body: { prompt: v } }).then(refresh).catch(e => toast(e.message, 'err')); });
  pf.appendChild(pta); body.appendChild(pf);
  const musicLyrics=isMusic?String((sc.params||{}).lyrics||'').trim():'';
  if(musicLyrics&&musicLyrics!=='[Instrumental]'){const lyricsField=div('field musicInspectorLyrics'),lyricsText=document.createElement('pre');lyricsText.textContent=musicLyrics;lyricsText.tabIndex=0;lyricsField.append(inspectorFieldHeading('Lyrics',musicLyrics),lyricsText);body.appendChild(lyricsField);}
  const provenance=[['Refined prompt',sc.refined_prompt],['Final prompt sent to H3',sc.execution_prompt]];
  for(const [label,value] of provenance){if(!value||value===sc.prompt)continue;const details=document.createElement('details');details.className='field promptProvenance';details.dataset.provenance=label;const summary=document.createElement('summary');summary.textContent=label;const text=document.createElement('pre');text.textContent=value;details.append(summary,text);body.appendChild(details);}
  if(sc.skill_compilation&&sc.skill_compilation.id){const meta=div('d promptCompileMeta');meta.textContent='Skill: '+(sc.skill_compilation.name||sc.skill_compilation.id)+' · contract '+sc.skill_compilation.version+(sc.formatter_model?' · refinement '+sc.formatter_model:'');body.appendChild(meta);}

  if(!isMusic)body.appendChild(sceneReferenceField(sc));
  // style that was chained in (project-level)
  const projectStyle = state.style_profile && state.style_profile.prompt || state.base_prompt || '';
  if (!isMusic && projectStyle) {
    const sf = div('field'); const sl = document.createElement('label'); sl.textContent = 'Style (chained into every scene)'; sf.appendChild(sl);
    const sd = div('d'); sd.style.cssText = 'font-size:12px;color:var(--muted);line-height:1.5'; sd.textContent = projectStyle;
    sf.appendChild(sd); body.appendChild(sf);
  }

  // Character evidence is immutable once work is queued. The native worker
  // snapshots these references before inference, so editing the chips while a
  // job is queued/running would make the inspector disagree with the command.
  const generationLocked = ['queued','running'].includes(sc.status);
  // characters: toggle each cast member on/off for this scene (attach = send ref)
  const cf = div('field'); const cl = document.createElement('label'); cl.textContent = 'Characters (sent as references)'; cf.appendChild(cl);
  const cc = div('mini');
  const attachedCharacters=state.characters.filter(c=>(sc.character_ids||[]).includes(c.id));
  if (!attachedCharacters.length) { const e = div('d'); e.textContent = 'No cast was attached.'; cc.appendChild(e); }
  for (const c of attachedCharacters) {
    const on = (sc.character_ids || []).includes(c.id);
    const b = document.createElement('button'); b.textContent = c.name; if (on) b.classList.add('on');
    b.disabled = generationLocked;
    b.title = generationLocked ? 'Cast is locked while this scene is queued or generating' : (on ? 'Click to detach from this scene' : 'Click to attach to this scene');
    if (!generationLocked) b.addEventListener('click', () => {
      let ids = (sc.character_ids || []).slice();
      if (ids.includes(c.id)) ids = ids.filter(x => x !== c.id); else ids.push(c.id);
      api('/api/scenes/' + sc.id, { method: 'PUT', body: { character_ids: ids } }).then(refresh).catch(e => toast(e.message, 'err'));
    });
    cc.appendChild(b);
  }
  cf.appendChild(cc); if(!isMusic)body.appendChild(cf);

  // first / last frame stills
  if (!isMusic && (!sceneMedia || sceneMedia.kind !== 'image') && (sc.first_frame || sc.last_frame)) {
    const ff = div('field'); const fl = document.createElement('label'); fl.textContent = 'Frames'; ff.appendChild(fl);
    const wrap = div('sframes');
    if (sc.first_frame) { const b = document.createElement('button'); b.className = 'sframe'; b.title = 'Extract first frame to media'; b.innerHTML = '<img src="' + esc(sc.first_frame) + '"><span>first</span>'; b.addEventListener('click', () => extractSceneFrame(sc, 'first')); wrap.appendChild(b); }
    if (sc.last_frame) { const b = document.createElement('button'); b.className = 'sframe'; b.title = 'Extract last frame to media'; b.innerHTML = '<img src="' + esc(sc.last_frame) + '"><span>last</span>'; b.addEventListener('click', () => extractSceneFrame(sc, 'last')); wrap.appendChild(b); }
    ff.appendChild(wrap); body.appendChild(ff);
  }

  // params
  const d = div('d'); d.style.cssText = 'font-size:11.5px;color:var(--muted);line-height:1.7;margin-top:4px';
  if (isAvatar) {
    const p=sc.params||{},name=id=>mediaById(id)?.name||'no longer in Media';
    d.innerHTML='Status: <b>'+esc(sc.status||'idle')+'</b><br>Portrait: '+esc(name(p.image_media_id))+'<br>Speech: '+esc(name(p.audio_media_id))+'<br>Resolution: '+esc(p.resolution)+' · Seed: '+esc(p.seed);
  } else if (isSpeech) {
    const p=sc.params||{},recording=mediaById(p.voice_media_id);
    d.innerHTML='Status: <b>'+esc(sc.status||'idle')+'</b><br>Model: '+esc(speechModelName(p.speech_model))+' · Seed: '+esc(p.seed)+
      '<br>Voice: '+esc(p.voice==='description'?p.voice_description:recording?recording.name:'recording no longer in Media')+(p.delivery?'<br>Delivery: '+esc(p.delivery):'');
  } else if (sc.generation_type === 'music') {
    // A song has no frames, steps, or resolution. Say what it does have.
    const mt = sc.music || {}, band = Array.isArray(mt.estimated_band) ? mt.estimated_band : [];
    d.innerHTML = 'Status: <b>' + (sc.status || 'idle') + '</b><br>Seed: ' + (sc.params && sc.params.seed) +
      ' · Plan: ' + esc(mt.plan_mode || (sc.params && sc.params.plan_mode) || 'full') +
      (mt.sung_lines ? ' · ' + mt.sung_lines + ' sung lines' : '') +
      (mt.sections && mt.sections.length ? ' · ' + esc(mt.sections.join(' › ')) : '') +
      (band.length && band[1] ? '<br>YuE 2 sets the length · expect roughly ' + band[0] + '–' + band[1] + ' s' : '') +
      (sc.params && sc.params.instrumental ? '<br>No lead vocal (style direction, not a switch)' : '') +
      (mt.seconds ? '<br>Rendered: ' + (+mt.seconds).toFixed(1) + ' s of audio' + (mt.score ? ' · ABC score saved to media' : '') : '') +
      (mt.truncated ? (sceneMedia&&sceneMedia.src?'<br><b>This saved candidate is incomplete; its ending may be damaged.</b>':'<br><b>Hit the token ceiling, so no audio was kept.</b>') : '') +
      (mt.phase && mt.phase !== 'done' ? '<br>Stage: ' + esc(mt.phase) : '');
  } else
  d.innerHTML = 'Status: <b>' + (sc.status || 'idle') + '</b><br>Seed: ' + (sc.params && sc.params.seed) +
    ' · Steps: ' + (sc.params && sc.params.steps) + ((!sceneMedia || sceneMedia.kind !== 'image') ? ' · Frames: ' + (sc.params && sc.params.frames) : '') +
    (sc.chain ? '<br>Chains from previous: yes' : '');
  body.appendChild(d);
  if((isSpeech||isAvatar)&&sceneMedia){const generation=generationMetadataField(sceneMedia);if(generation)body.appendChild(generation);}
  if(sceneMedia&&!isMusic){
    const others=otherModelButtons(sceneMedia);if(others.length){const field=div('field otherModels');field.append(...others);body.appendChild(field);}
    body.appendChild(continuityStyleUpdateField(sceneMedia.id));
  }
}

const generationEstimates=new Map();
function generationProgressField(sc){
  const p=sc.progress||{},total=Math.max(1,+p.total||1),completed=Math.max(0,+p.completed||0),pct=total>1?Math.min(100,Math.round(completed/total*100)):0;
  const now=Date.now();let estimate=generationEstimates.get(sc.id);
  if(!estimate){estimate={seenAt:now,stepAt:now,completed,secondsPerStep:null};generationEstimates.set(sc.id,estimate);}
  if(completed>estimate.completed){const seconds=(now-estimate.stepAt)/1000/Math.max(1,completed-estimate.completed);estimate.secondsPerStep=estimate.secondsPerStep==null?seconds:estimate.secondsPerStep*.65+seconds*.35;estimate.completed=completed;estimate.stepAt=now;}
  const eta=p.eta_seconds!=null?p.eta_seconds:(estimate.secondsPerStep!=null?estimate.secondsPerStep*Math.max(0,total-completed):null);
  const elapsed=p.elapsed_seconds!=null?p.elapsed_seconds:(now-estimate.seenAt)/1000;
  const card=div('generationInspectorProgress');
  const status=sc.status==='queued'?'Waiting in queue':(p.phase||'Preparing generation').replace(/\b\w/g,c=>c.toUpperCase());
  // YuE 2 reports token counts for its AR stages and nothing at all while decoding,
  // so "0 of 0 steps" or a fake percent would both lie. Say what the runtime said.
  const tokenStage=p.engine==='yue2'&&total<=1;
  const progressUnit=/denois/i.test(p.phase||'')?'passes':(speechModels().some(item=>item.id===p.engine)?'parts':/load|encoder|vision/i.test(p.phase||'')?'layers':'units');
  const detail=sc.status==='queued'?'Starts automatically after the active generation.':(total>1?completed+' of '+total+' '+progressUnit+(eta!=null?' · '+fmtEstimate(eta)+' remaining':' · estimating after the next update'):(tokenStage?(completed?completed+' tokens · this stage reports no total':'Warming the YuE 2 runtime…'):'Loading the model and preparing references…'));
  card.innerHTML='<div class="generationProgressHead"><strong>'+esc(status)+'</strong></div><small>'+esc(detail)+'</small><i><b style="width:'+pct+'%"></b></i>'+(sc.status==='running'?'<small class="generationElapsed">Observed '+esc(fmtEstimate(elapsed).replace('about ',''))+'</small>':'');
  return card;
}

function generationErrorField(sc){
  const source=sc.source_media_id&&mediaById(sc.source_media_id),sourceUnavailable=sc.source_media_id&&(!source||source.status!=='ready');
  const card=div('generationInspectorError'),message=sourceUnavailable?'The continuation video did not finish, so this scene has no valid opening frame. Choose a ready video before retrying.':(sc.error||'The generation failed before producing media.');
  const shortMessage=message.startsWith('ACE Music generation failed.')?'The song could not be generated. Try again.':message.split('\n')[0];
  card.innerHTML='<strong>'+esc(shortMessage)+'</strong>'+(message!==shortMessage?'<details><summary>Details</summary><pre>'+esc(message)+'</pre></details>':'')+'<div><button class="btn ghost" data-delete-failed>Delete</button><button class="btn primary" data-retry-failed '+(sourceUnavailable?'disabled':'')+'>Retry generation</button></div>';
  $('[data-delete-failed]',card).addEventListener('click',async()=>{if(!confirm('Delete '+sc.name+'?'))return;await api('/api/scenes/'+sc.id,{method:'DELETE'});sel=null;await refresh();});
  $('[data-retry-failed]',card).addEventListener('click',async()=>{try{await api('/api/scenes/'+sc.id+'/generate',{method:'POST'});toast(sc.name+' queued','ok');await refresh();}catch(error){toast(error.message,'err');}});
  return card;
}

function renderClipInsp(body, hint, id) {
  const c = findClip(id); if (!c) { sel = null; return renderInspector(); }
  const tr = trackOfClip(c); const m = mediaById(c.mediaId);
  const isAudio=tr&&tr.kind==='audio',isVideo=tr&&tr.kind==='video';
  hint.textContent = '';
  body.classList.add('clipInspector');
  const identityFields=[];
  if(m)identityFields.push(inspectorTitleField(m.name,name=>{
    const request=c.sceneId?api('/api/scenes/'+c.sceneId,{method:'PUT',body:{name}}):api('/api/media/'+m.id,{method:'PUT',body:{name}});
    request.then(refresh).catch(e=>toast(e.message,'err'));
  }));
  if(m){identityFields.push(revealMediaField(m));const generation=generationMetadataField(m);if(generation)identityFields.push(generation);const songEdit=songEditField(m,c);if(songEdit)identityFields.push(songEdit);}
  const definitions=[
    ['captions','Captions','<svg viewBox="0 0 24 24"><path d="M4 5h16M12 5v15M7 20h10"/></svg>'],
    ['clip','Clip','<svg viewBox="0 0 24 24"><path d="M5 4h14v16H5zM9 4v16M15 4v16M5 9h4M15 9h4M5 15h4M15 15h4"/></svg>'],
    ['transform','Transform','<svg viewBox="0 0 24 24"><path d="M8 3H3v5M16 3h5v5M8 21H3v-5M16 21h5v-5M8 8l-5-5M16 8l5-5M8 16l-5 5M16 16l5 5"/></svg>'],
    ['color','Color','<svg viewBox="0 0 24 24"><path d="M12 3s6 6.7 6 11a6 6 0 0 1-12 0c0-4.3 6-11 6-11Z"/></svg>'],
    ['animate','Animate','<svg viewBox="0 0 24 24"><path d="m5 8-4 4 4 4 4-4-4-4Zm14 0-4 4 4 4 4-4-4-4ZM9 12h6"/></svg>'],
    ['transitions','Transitions','<svg viewBox="0 0 24 24"><path d="M4 6h10M10 3l4 3-4 3M20 18H10M14 15l-4 3 4 3"/></svg>'],
    ['effects','Effects','<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="18" r="2"/></svg>']
  ];
  const available=new Set(isAudio?['clip','animate','effects']:['clip','transform',...(isVideo?['color','animate','effects']:['animate','effects'])]);
  available.add('captions');
  if(inspectorClipTab==='transitions')inspectorClipTab='animate';
  if(!available.has(inspectorClipTab))inspectorClipTab='clip';
  const nav=div('clipInspectorTabs');nav.style.gridTemplateColumns='repeat('+available.size+',minmax(30px,1fr))';nav.setAttribute('role','tablist');nav.setAttribute('aria-label','Clip controls');
  const panels=div('clipInspectorPanels'),panelById={};
  const activate=(tab,persist=true)=>{if(tab==='transitions')tab='animate';if(!available.has(tab))return;if(persist&&tab!=='captions'&&sel?.type==='caption'){inspectorClipTab=tab;select({type:'clip',id:c.id});return;}inspectorClipTab=tab;$$('[data-clip-tab]',nav).forEach(button=>{const on=button.dataset.clipTab===tab;button.classList.toggle('on',on);button.setAttribute('aria-selected',String(on));button.tabIndex=on?0:-1;});Object.entries(panelById).forEach(([key,panel])=>panel.hidden=key!==tab);if(persist)saveProjectLayout();};
  definitions.forEach(([key,label,icon])=>{
    if(!available.has(key))return;
    const button=document.createElement('button');button.type='button';button.dataset.clipTab=key;button.title=label;button.setAttribute('aria-label',label);button.setAttribute('role','tab');button.setAttribute('aria-controls','clip-panel-'+key);button.innerHTML=icon;button.addEventListener('click',()=>activate(key));nav.appendChild(button);
    const panel=div('clipInspectorPanel');panel.id='clip-panel-'+key;panel.dataset.clipPanel=key;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-label',label);panelById[key]=panel;panels.appendChild(panel);
  });
  nav.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;const buttons=$$('[data-clip-tab]',nav),current=Math.max(0,buttons.indexOf(document.activeElement));let next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(current+(event.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;event.preventDefault();buttons[next].focus();activate(buttons[next].dataset.clipTab);});
  // The clip tools are secondary navigation, so keep them directly beneath
  // Inspector / Generate / Cast rather than below the selected clip details.
  body.prepend(nav);
  body.appendChild(panels);

  panelById.captions.appendChild(captionClipField(c,m));
  const clipPanel=panelById.clip;
  identityFields.forEach(field=>clipPanel.appendChild(field));
  clipPanel.appendChild(appliedEffectsField(c,activate,isAudio));
  clipPanel.appendChild(numField('Timeline start', c.start, 0, 9999, 0.01, v => putClip(c, { start: v })));
  clipPanel.appendChild(numField('Trim in', c.in, 0, m ? m.duration : 9999, 0.01, v => putClip(c, { in: Math.min(v, c.out - 0.05) })));
  clipPanel.appendChild(numField('Trim out', c.out, 0, (m && m.kind === 'image') ? Number.POSITIVE_INFINITY : (m ? m.duration : 9999), 0.01, v => putClip(c, { out: Math.max(v, c.in + 0.05) })));
  if(m&&m.kind!=='image'){clipPanel.appendChild(speedField(c));clipPanel.appendChild(subtitleField(c,m));}
  const linkedCaptions=captionView.cues.filter(cue=>cue.owner_clip_id===c.id);
  if(linkedCaptions.length){
   const list=document.createElement('details');
   const title=document.createElement('summary');
   title.textContent='Linked captions ('+linkedCaptions.length+')';
   list.appendChild(title);
   for(const cue of linkedCaptions){
    const link=toolButton(cue.text+' →',()=>{playTime=cue.start;drawNow();select({type:'caption',id:cue.id});});
    link.className='captionNavigation';list.appendChild(link);
   }
   const detach=toolButton('Detach on-screen text',()=>captionEdit({action:'detach',scope:{clip_ids:[c.id]}}));
   detach.className='btn ghost inspectorAction';
   list.appendChild(detach);
   list.className='linkedCaptionList';
   clipPanel.appendChild(list);
  }

  if(!isAudio){
    panelById.transform.appendChild(zoomAmountField(c));
    panelById.transform.appendChild(positionField(c));
  }
  if(isVideo)panelById.color.appendChild(colorEffectsField(c));
  // motion (pan-and-zoom / "Ken Burns") — only for still images
  if (!isAudio && m && m.kind === 'image') {
    const mf = div('field');
    const ml = document.createElement('label'); ml.textContent = 'Motion (pan & zoom)'; mf.appendChild(ml);
    const seg = div('motionPresets');
    const presets = [['none','None'],['push-in','Push in'],['pull-out','Pull out'],['pan-left','Pan ←'],['pan-right','Pan →'],['pan-up','Pan ↑'],['pan-down','Pan ↓']];
    const cur = (c.motion && c.motion.type) || 'none';
    for (const [val, lab] of presets) {
      const b = document.createElement('button'); b.className = 'motionPreset'; b.dataset.motion=val; b.textContent = lab;
      if (val === 'pan-left') b.style.setProperty('--mx','-8px');
      if (val === 'pan-right') b.style.setProperty('--mx','8px');
      if (val === 'pan-up') b.style.setProperty('--my','-5px');
      if (val === 'pan-down') b.style.setProperty('--my','5px');
      if (cur === val) b.classList.add('on');
      b.addEventListener('pointerenter', () => startEffectPreview(c, val, lab));
      b.addEventListener('pointerleave', () => endEffectPreview(c, false));
      b.addEventListener('click', () => {
        endEffectPreview(c, true);
        c.motion = { type: val }; c.keyframes = null; drawNow();
        putClip(c, { motion: { type: val }, keyframes: null });
        $$('.motionPreset', mf).forEach(x => x.classList.remove('on')); b.classList.add('on');
      });
      seg.appendChild(b);
    }
    mf.appendChild(seg); panelById.animate.appendChild(mf);
  }
  if (isVideo) {
    const animations=transformLanes(c).filter(lane=>storedTransformPoints(lane).length);
    animations.forEach((lane,index)=>panelById.animate.appendChild(transformKeyframesField(lane,'Animation '+(index+1))));
    if(transitionItems(c).length)panelById.animate.appendChild(transitionStackField(c));
    const add=document.createElement('button');add.className='keyframeAddAt';add.textContent='+ Add animation';add.setAttribute('aria-expanded','false');
    const choices=div('animationTypePicker');choices.hidden=true;choices.setAttribute('role','group');choices.setAttribute('aria-label','Animation type');
    add.addEventListener('click',()=>{choices.hidden=!choices.hidden;add.setAttribute('aria-expanded',String(!choices.hidden));});
    const transform=toolButton('Zoom & position',()=>{
      const id='transform-'+Date.now(),keyframes={enabled:true,points:[{id:id+'-start',at:0,zoom:1,x:.5,y:.5},{id:id+'-end',at:1,zoom:1.25,x:.5,y:.5}]};
      if(!storedTransformPoints(c).length)putClip(c,{keyframes,motion:{type:'none'}});
      else putClip(c,{transformLayers:[...(c.transformLayers||[]),{id,name:'Animation '+(animations.length+1),keyframes}]});
    });choices.appendChild(transform);
    for(const type of ['dissolve','fade','wipe','slide','circle']){
      const button=toolButton(type[0].toUpperCase()+type.slice(1),()=>{
        const items=transitionItems(c).map(item=>({...item})),edges=new Set(items.filter(item=>item.enabled!==false&&+item.dur>0).map(item=>item.edge||'start'));
        const edge=edges.has('start')&&!edges.has('end')?'end':'start',item={id:'tr-'+Date.now()+'-'+Math.random().toString(36).slice(2,6),type,edge,dur:Math.min(.5,Math.max(.05,clipDuration(c))),enabled:true};
        items.push(item);selectedTransition={clipId:c.id,transitionId:item.id};putClip(c,{transition:transitionPayload(items)});
      });choices.appendChild(button);
    }
    panelById.animate.append(add,choices);
  }
  if(isAudio){
    clipPanel.appendChild(precisionRangeField('Volume',Number.isFinite(+c.volume)?+c.volume:1,0,2,.01,v=>{c.volume=v;drawNow();},v=>putClip(c,{volume:v},false),'×'));
  }else{
    const effects=panelById.effects;
    effects.appendChild(blurEffectField(c));
    effects.appendChild(maskEffectField(c));
  }
  if(isAudio){panelById.animate.appendChild(audioFadeField(c));panelById.effects.appendChild(audioProcessingField(c));}
  else if(isVideo){clipPanel.appendChild(audioFadeField(c));clipPanel.appendChild(audioProcessingField(c));}
  clipPanel.appendChild(toggleRow('Mute clip audio', c.muted, v => putClip(c, { muted: v })));
  const del = div('field'); const db = document.createElement('button'); db.className = 'btn ghost'; db.textContent = 'Delete clip';
  db.style.color = 'var(--err)'; db.addEventListener('click', () => deleteClip(c)); del.appendChild(db); clipPanel.appendChild(del);
  activate(inspectorClipTab,false);
}

function startEffectPreview(c, type, label) {
  if (c._effectPreview) {
    c.motion = { type }; c.keyframes = null; c._effectPreview.started = performance.now();
    $('#previewWrap').dataset.effectPreview = 'Preview · ' + label; drawNow(); return;
  }
  c._effectPreview = { motion: c.motion, keyframes:c.keyframes, time: playTime, wasPlaying: playing, started: performance.now() };
  pause(); c.motion = { type }; c.keyframes = null;
  $('#previewWrap').classList.add('effect-previewing');
  $('#previewWrap').dataset.effectPreview = 'Preview · ' + label;
  const duration = Math.max(.35, clipDuration(c));
  const animate = now => {
    if (!c._effectPreview) return;
    const progress = ((now - c._effectPreview.started) / 1800) % 1;
    playTime = c.start + Math.min(duration - .001, progress * duration);
    drawNow();
    effectPreviewRaf = requestAnimationFrame(animate);
  };
  cancelAnimationFrame(effectPreviewRaf);
  drawNow();
  effectPreviewRaf = requestAnimationFrame(animate);
}

function endEffectPreview(c, commit) {
  const preview = c._effectPreview; if (!preview) return;
  cancelAnimationFrame(effectPreviewRaf); effectPreviewRaf = 0;
  if (!commit) { c.motion = preview.motion; c.keyframes = preview.keyframes; }
  playTime = preview.time;
  delete c._effectPreview;
  $('#previewWrap').classList.remove('effect-previewing');
  delete $('#previewWrap').dataset.effectPreview;
  drawNow();
  if (preview.wasPlaying) play();
}

async function detachAudio(clip,on) {
  try {
    await editorTool('detach-audio',{clip_id:clip.id,detach:on});
    await refresh(true);
    toast(on?'Audio detached to its own clip':'Audio reattached','ok');
  } catch(error) {toast(error.message,'err');}
}

async function putClip(c, fields, refreshUI=true) {
  if(c._stackClip){
    if('keyframes' in fields)c.keyframes=fields.keyframes;
    fields={transformLayers:c._stackClip.transformLayers};c=c._stackClip;
  }
  Object.assign(c, fields);
  clipMutationEpoch++;clipSavePending++;
  let saved=false;
  try{await api('/api/clips/' + c.id, { method: 'PUT', body: fields });saved=true;}
  catch(e){toast(e.message, 'err');}
  finally{clipSavePending=Math.max(0,clipSavePending-1);}
  // Force a GET that begins after the PUT instead of reusing an older poll.
  if(!saved||refreshUI)await refresh(true);
  return saved;
}
async function undoTimeline() {
  try { const result=await api('/api/undo',{method:'POST'}); if(!result.ok){toast('Nothing to undo','err');return;} selectedKeyframe=null; sel=null; toast('Timeline edit undone','ok'); await refresh(); }
  catch(e){toast(e.message,'err');}
}
async function deleteClip(c) {
  try { await api('/api/clips/' + c.id, { method: 'DELETE' }); if (sel && sel.type === 'clip' && sel.id === c.id) sel = null; toast('Clip deleted', 'ok'); refresh(); }
  catch (e) { toast(e.message, 'err'); }
}

function numField(label, val, min, max, step, onInput) {
  const f = div('field'); const lab = document.createElement('label'); lab.textContent = label; f.appendChild(lab);
  const row = div('row'); const inp = document.createElement('input'); inp.className = 'txt'; inp.type = 'number'; inp.step = step; inp.min = min; if(Number.isFinite(max))inp.max=max; inp.value = Number(val.toFixed(3));
  let timer=0;const apply=()=>{clearTimeout(timer);const v=parseFloat(inp.value);if(!isNaN(v))onInput(clamp(v,min,max));};
  inp.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(apply,140);});inp.addEventListener('change',apply);
  row.appendChild(inp); f.appendChild(row); return f;
}

function audioFadeField(c){
  const duration=Math.max(.05,clipDuration(c)),fades={in:0,out:0,...(c.audioFade||{})},field=div('field audioFadeField'),title=document.createElement('label');title.textContent='Audio fades';field.appendChild(title);
  const note=document.createElement('small');note.className='audioFadeNote';note.textContent='Smooth the clip volume at its beginning and end.';field.appendChild(note);
  const add=(key,label)=>{const wrap=div('precisionField'),head=div('precisionHead'),lab=document.createElement('label');lab.textContent=label;head.appendChild(lab);const value=div('precisionValue hasUnit'),number=document.createElement('input');number.type='number';number.className='precisionNumber';number.min=0;number.max=duration;number.step=.01;number.value=clamp(+fades[key]||0,0,duration).toFixed(2);const unit=document.createElement('span');unit.textContent='s';value.append(number,unit);head.appendChild(value);wrap.appendChild(head);const range=document.createElement('input');range.type='range';range.min=0;range.max=duration;range.step=.01;range.value=number.value;let raf=0,saveTimer=0;const redraw=()=>{raf=0;drawNow();renderTimeline();};const save=()=>{clearTimeout(saveTimer);putClip(c,{audioFade:{...c.audioFade}},false);};const apply=(raw,commit,format=true)=>{const v=clamp(+raw||0,0,duration);if(format)number.value=v.toFixed(2);range.value=String(v);fades[key]=v;c.audioFade={...fades};if(!raf)raf=requestAnimationFrame(redraw);if(commit){if(raf){cancelAnimationFrame(raf);raf=0;}redraw();save();}};range.addEventListener('input',()=>apply(range.value,false));range.addEventListener('change',()=>apply(range.value,true));number.addEventListener('input',()=>{if(number.value==='')return;apply(number.value,false,false);clearTimeout(saveTimer);saveTimer=setTimeout(save,140);});number.addEventListener('change',()=>apply(number.value,true));wrap.appendChild(range);field.appendChild(wrap);};
  add('in','Fade in');add('out','Fade out');return field;
}
function appendAudioFadeRail(el,c){
  const duration=Math.max(.05,clipDuration(c)),fades={in:0,out:0,...(c.audioFade||{})},rail=div('keyframeRail audioFadeRail'),label=div('keyframeLabel');
  label.textContent='Audio level · fade in '+(+fades.in||0).toFixed(2)+'s · fade out '+(+fades.out||0).toFixed(2)+'s';rail.appendChild(label);
  const add=(edge,seconds)=>{const diamond=document.createElement('button'),at=edge==='in'?clamp(seconds/duration,0,1):clamp(1-seconds/duration,0,1);diamond.className='timelineKeyframe audioKeyframe';diamond.style.left=(at*100)+'%';diamond.title=(edge==='in'?'Fade in ends':'Fade out starts')+' at '+(at*duration).toFixed(2)+'s';diamond.setAttribute('aria-label',diamond.title);diamond.addEventListener('pointerdown',event=>{if(event.button!==0)return;event.preventDefault();event.stopPropagation();let ratio=at;diamond.setPointerCapture?.(event.pointerId);diamond.classList.add('dragging');const move=e=>{const rect=rail.getBoundingClientRect();ratio=clamp((e.clientX-rect.left)/Math.max(1,rect.width),0,1);const value=edge==='in'?ratio*duration:(1-ratio)*duration;fades[edge]=value;c.audioFade={...fades};diamond.style.left=(ratio*100)+'%';label.textContent='Audio level · fade in '+(+fades.in||0).toFixed(2)+'s · fade out '+(+fades.out||0).toFixed(2)+'s';drawNow();};const up=e=>{move(e);diamond.classList.remove('dragging');window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);putClip(c,{audioFade:c.audioFade},false);};window.addEventListener('pointermove',move);window.addEventListener('pointerup',up);});rail.appendChild(diamond);};
  add('in',+fades.in||0);add('out',+fades.out||0);el.appendChild(rail);
}
function rangeField(label, val, min, max, step, onInput) {
  const f = div('field'); const lab = document.createElement('label'); lab.textContent = label; f.appendChild(lab);
  const row = div('row');
  const r = document.createElement('input'); r.type = 'range'; r.min = min; r.max = max; r.step = step; r.value = val;
  const v = div('val'); v.textContent = Number(val).toFixed(2);
  r.addEventListener('input', () => { v.textContent = Number(r.value).toFixed(2); onInput(parseFloat(r.value)); });
  row.appendChild(r); row.appendChild(v); f.appendChild(row); return f;
}
function precisionRangeField(label, val, min, max, step, onPreview, onCommit, unitText='') {
  const f = div('field precisionField'); const head = div('precisionHead'); const lab = document.createElement('label'); lab.textContent = label;
  const valueWrap=div('precisionValue'+(unitText?' hasUnit':''));
  const n = document.createElement('input'); n.type = 'number'; n.min = min; n.max = max; n.step = step; n.value = Number(val).toFixed(step < .1 ? 2 : 1); n.className = 'precisionNumber'; valueWrap.appendChild(n);
  if(unitText){const unit=document.createElement('span');unit.textContent=unitText;valueWrap.appendChild(unit);}
  head.appendChild(lab); head.appendChild(valueWrap); f.appendChild(head);
  const r = document.createElement('input'); r.type = 'range'; r.min = min; r.max = max; r.step = step; r.value = val; f.appendChild(r);
  let current = +val,previewRaf=0,pending=current,numberCommitTimer=0;
  const runPreview=()=>{previewRaf=0;onPreview(pending);};
  const queuePreview=value=>{pending=value;if(!previewRaf)previewRaf=requestAnimationFrame(runPreview);};
  const flushPreview=()=>{if(previewRaf){cancelAnimationFrame(previewRaf);previewRaf=0;}pending=current;onPreview(current);};
  const precision=Math.max(0,(String(step).split('.')[1]||'').length);
  const normalized=raw=>{const parsed=parseFloat(raw);if(!isFinite(parsed))return null;const snapped=Math.round((clamp(parsed,min,max)-min)/step)*step+Number(min);return +clamp(snapped,min,max).toFixed(Math.max(precision,4));};
  const preview = raw => { const next=normalized(raw);if(next===null)return;current=next;r.value=String(current);n.value=current.toFixed(step < .1 ? 2 : 1);queuePreview(current); };
  const commit=()=>{clearTimeout(numberCommitTimer);flushPreview();onCommit(current);inspectorControlActive=false;};
  const fromPointer=event=>{const rect=r.getBoundingClientRect(),ratio=clamp((event.clientX-rect.left)/Math.max(1,rect.width),0,1);preview(Number(min)+(Number(max)-Number(min))*ratio);};
  r.addEventListener('input', () => preview(r.value));
  r.addEventListener('change', commit);
  r.addEventListener('pointerdown',event=>{if(event.button!==0)return;inspectorControlActive=true;r.setPointerCapture?.(event.pointerId);fromPointer(event);event.preventDefault();});
  r.addEventListener('pointermove',event=>{if(!inspectorControlActive||!(event.buttons&1))return;fromPointer(event);event.preventDefault();});
  r.addEventListener('pointerup',event=>{if(!inspectorControlActive)return;fromPointer(event);r.releasePointerCapture?.(event.pointerId);commit();event.preventDefault();});
  r.addEventListener('pointercancel',()=>{inspectorControlActive=false;});
  r.addEventListener('keyup',event=>{if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End','PageUp','PageDown'].includes(event.key))flushPreview();});
  n.addEventListener('focus',()=>{inspectorControlActive=true;});
  n.addEventListener('input', () => { const v = parseFloat(n.value); if (isFinite(v)) { current = clamp(v,min,max); r.value = current; queuePreview(current);clearTimeout(numberCommitTimer);numberCommitTimer=setTimeout(()=>{flushPreview();onCommit(current);},140); } });
  n.addEventListener('change', () => { preview(n.value);commit(); });
  n.addEventListener('blur',()=>{inspectorControlActive=false;});
  return f;
}
function zoomAmountField(c) {
  const toAmount = zoom => Math.round((clamp(+zoom || 1, .1, 8) - 1) * 100);
  const toZoom = amount => clamp(1 + amount / 100, .1, 8);
  const f = div('field precisionField zoomAmountField');
  const head = div('precisionHead'); const lab = document.createElement('label'); lab.textContent = 'Zoom size';
  const valueWrap = div('zoomAmountInput');
  const n = document.createElement('input'); n.type = 'number'; n.min = -90; n.max = 700; n.step = 1; n.value = toAmount(c.zoom); n.className = 'precisionNumber'; n.setAttribute('aria-label','Zoom size adjustment in percent');
  const unit = document.createElement('span'); unit.textContent = '%'; valueWrap.append(n,unit); head.append(lab,valueWrap); f.appendChild(head);
  const r = document.createElement('input'); r.type = 'range'; r.min = -90; r.max = 700; r.step = .1; r.value = toAmount(c.zoom);r.setAttribute('aria-label','Zoom size'); f.appendChild(r);
  const note = document.createElement('small'); note.className = 'zoomAmountNote'; note.textContent = 'Negative shrinks · 0% is original size · positive enlarges'; f.appendChild(note);
  let amount = +r.value,numberCommitTimer=0;
  let redrawRaf=0;const redraw=()=>{redrawRaf=0;drawNow();};
  const preview = raw => { const parsed=parseFloat(raw); if(!Number.isFinite(parsed))return; amount=clamp(parsed,-90,700); r.value=amount; n.value=Math.round(amount); c.zoom=toZoom(amount);if(!redrawRaf)redrawRaf=requestAnimationFrame(redraw); };
  r.addEventListener('input',()=>preview(r.value));
  r.addEventListener('change',()=>{if(redrawRaf){cancelAnimationFrame(redrawRaf);redrawRaf=0;}drawNow();putClip(c,{zoom:toZoom(amount)},false);});
  n.addEventListener('input',()=>{if(n.value!==''){preview(n.value);clearTimeout(numberCommitTimer);numberCommitTimer=setTimeout(()=>putClip(c,{zoom:toZoom(amount)},false),140);}});
  n.addEventListener('change',()=>{clearTimeout(numberCommitTimer);if(n.value==='')n.value=Math.round(amount);preview(n.value);putClip(c,{zoom:toZoom(amount)},false);});
  return f;
}
function positionField(c) {
  const f=div('field positionField'),head=div('positionFieldHead');
  head.innerHTML='<div><label>Position</label><small>Move the object within the frame</small></div>';
  const reset=document.createElement('button');reset.textContent='Reset';reset.className='colorReset';head.appendChild(reset);f.appendChild(head);
  const values={x:Number.isFinite(+(c.position||{}).x)?+(c.position||{}).x:0,y:Number.isFinite(+(c.position||{}).y)?+(c.position||{}).y:0};
  const update=(key,value,commit)=>{values[key]=value;c.position={...values};drawNow();if(commit)putClip(c,{position:{...values}},false);};
  f.appendChild(precisionRangeField('Position X',values.x,-100,100,1,v=>update('x',v,false),v=>update('x',v,true),'%'));
  f.appendChild(precisionRangeField('Position Y',values.y,-100,100,1,v=>update('y',v,false),v=>update('y',v,true),'%'));
  reset.addEventListener('click',()=>{values.x=values.y=0;c.position={x:0,y:0};drawNow();putClip(c,{position:{x:0,y:0}});renderInspector();});
  return f;
}
function hasColorWheels(c){return Object.values(c.color?.wheels||{}).some(w=>Math.abs(+w.x||0)>.0001||Math.abs(+w.y||0)>.0001);}
function colorWheelsField(c,v){
 const row=div('colorWheels');
 for(const [key,label] of [['shadows','Shadows'],['midtones','Midtones'],['highlights','Highlights']]){
  const group=div('colorWheelGroup'),wheel=document.createElement('button'),puck=div('colorWheelPuck');
  wheel.type='button';wheel.className='colorWheel';wheel.setAttribute('aria-label',label+' color balance. Arrow keys adjust; Home resets.');wheel.title=label+' · drag to tint · arrow keys to adjust · double-click to reset';wheel.appendChild(puck);
  const caption=document.createElement('span');caption.textContent=label;
  const reset=document.createElement('button');reset.className='colorWheelReset';reset.textContent='Reset';reset.type='button';reset.setAttribute('aria-label','Reset '+label.toLowerCase()+' color wheel');
  const value=()=>v.wheels?.[key]||{x:0,y:0};
  const sync=()=>{const w=value();puck.style.left=(50+w.x*43)+'%';puck.style.top=(50-w.y*43)+'%';wheel.setAttribute('aria-description',`Red/cyan ${w.x.toFixed(2)}, yellow/blue ${w.y.toFixed(2)}`);reset.disabled=!w.x&&!w.y;};
  const update=(x,y,commit=false)=>{const r=Math.hypot(x,y);if(r>1){x/=r;y/=r;}v.wheels={...(v.wheels||{}),[key]:{x:Math.round(x*1000)/1000,y:Math.round(y*1000)/1000}};c.color={...v};focusClipPreview(c);sync();drawNow();if(commit)putClip(c,{color:structuredClone(v)},false).then(saved=>saved&&prepareColorPreview(c,group)).catch(e=>toast(e.message,'err'));};
  let dragging=false;const point=e=>{const r=wheel.getBoundingClientRect();update((e.clientX-r.left-r.width/2)/(r.width*.43),-(e.clientY-r.top-r.height/2)/(r.height*.43));};
  wheel.addEventListener('pointerdown',e=>{if(e.button!==0)return;e.preventDefault();dragging=true;wheel.setPointerCapture(e.pointerId);point(e);});
  wheel.addEventListener('pointermove',e=>{if(dragging)point(e);});
  const finish=()=>{if(!dragging)return;dragging=false;const w=value();update(w.x,w.y,true);};wheel.addEventListener('pointerup',finish);wheel.addEventListener('pointercancel',finish);
  wheel.addEventListener('dblclick',()=>update(0,0,true));reset.addEventListener('click',()=>update(0,0,true));
  wheel.addEventListener('keydown',e=>{if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home'].includes(e.key))return;e.preventDefault();const w=value(),step=e.shiftKey?.1:.02;update(e.key==='Home'?0:w.x+(e.key==='ArrowRight'?step:e.key==='ArrowLeft'?-step:0),e.key==='Home'?0:w.y+(e.key==='ArrowUp'?step:e.key==='ArrowDown'?-step:0),true);});
  sync();group.append(wheel,caption,reset);row.appendChild(group);
 }
 return row;
}
function colorEffectsField(c){
  const f=div('field colorEffects'),v=colorSettings(c),head=div('colorEffectsHead');head.innerHTML='<div><label>Color</label><small>Clip-level correction · included in export</small></div>';
  const controls=div('colorHeadControls'),toggle=document.createElement('button');toggle.className='colorBypass transitionToggle'+(v.enabled===false?'':' on');toggle.setAttribute('role','switch');toggle.setAttribute('aria-checked',v.enabled===false?'false':'true');toggle.title='Bypass color effects';toggle.innerHTML='<span></span>';toggle.addEventListener('click',()=>{focusClipPreview(c);v.enabled=v.enabled===false;c.color={...v};drawNow();putClip(c,{color:v});});
  const reset=document.createElement('button');reset.className='colorReset';reset.textContent='Reset';reset.addEventListener('click',()=>{focusClipPreview(c);c.color={enabled:true,exposure:0,contrast:1,saturation:1,temperature:0,tint:0,highlights:0,shadows:0};drawNow();putClip(c,{color:c.color});});controls.append(toggle,reset);head.appendChild(controls);f.appendChild(head);
  const section=div('colorSectionLabel');section.textContent='Base correction';f.appendChild(section);f.appendChild(colorWheelsField(c,v));
  const add=(label,key,min,max,step)=>f.appendChild(precisionRangeField(label,v[key],min,max,step,value=>{focusClipPreview(c);v[key]=value;c.color={...v};drawNow();},value=>{v[key]=value;c.color={...v};drawNow();putClip(c,{color:{...v}},false);}));
  add('Exposure', 'exposure',-2,2,.01);add('Contrast','contrast',0,2,.01);add('Saturation','saturation',0,2,.01);add('Temperature','temperature',-1,1,.01);add('Tint','tint',-1,1,.01);
  f.appendChild(colorManagementField(c));
  const expanded=div('colorSectionLabel');expanded.textContent='Tonal range';f.appendChild(expanded);add('Highlights','highlights',-1,1,.01);add('Shadows','shadows',-1,1,.01);return f;
}
function blurEffectField(c){
  const value={enabled:true,amount:0,...(c.blur||{})},f=div('field effectControl'),head=div('effectControlHead');head.innerHTML='<label>Blur</label>';
  const toggle=document.createElement('button');toggle.className='transitionToggle'+(value.enabled!==false?' on':'');toggle.setAttribute('role','switch');toggle.setAttribute('aria-checked',String(value.enabled!==false));toggle.innerHTML='<span></span>';head.appendChild(toggle);f.appendChild(head);
  const update=(amount,commit)=>{value.amount=amount;c.blur={...value};focusClipPreview(c);drawNow();if(commit)putClip(c,{blur:{...value}},false);};
  const control=precisionRangeField('Intensity',value.amount,0,40,.1,v=>update(v,false),v=>update(v,true),'px');f.appendChild(control);
  toggle.addEventListener('click',()=>{value.enabled=value.enabled===false;toggle.classList.toggle('on',value.enabled);toggle.setAttribute('aria-checked',String(value.enabled));c.blur={...value};focusClipPreview(c);drawNow();putClip(c,{blur:{...value}},false);});return f;
}
function maskEffectField(c){
  const value=maskSettings(c),f=div('field effectControl maskControl'),head=div('effectControlHead');head.innerHTML='<label>Mask</label>';
  const toggle=document.createElement('button');toggle.className='transitionToggle'+(value.enabled!==false&&value.type!=='none'?' on':'');toggle.setAttribute('role','switch');toggle.innerHTML='<span></span>';head.appendChild(toggle);f.appendChild(head);
  const type=document.createElement('select');type.className='txt maskType';for(const [id,label] of [['none','None'],['split','Split'],['cinematic','Cinematic Bars'],['rectangle','Rectangle'],['rounded','Rounded Rectangle'],['ellipse','Ellipse'],['circle','Circle'],['diamond','Diamond'],['heart','Heart'],['star','Star']]){const option=document.createElement('option');option.value=id;option.textContent=label;type.appendChild(option);}type.value=value.type;f.appendChild(type);
  const save=()=>{c.mask={...value};focusClipPreview(c);drawNow();putClip(c,{mask:{...value}},false);};
  const update=(key,number,commit)=>{value[key]=number;c.mask={...value};focusClipPreview(c);drawNow();if(commit)putClip(c,{mask:{...value}},false);};
  const controls=div('maskControls');for(const [label,key,min,max] of [['Position X','x',0,100],['Position Y','y',0,100],['Width','width',1,100],['Height','height',1,100]])controls.appendChild(precisionRangeField(label,value[key],min,max,1,v=>update(key,v,false),v=>update(key,v,true),'%'));f.appendChild(controls);
  const invert=toggleRow('Invert mask',!!value.invert,v=>{value.invert=v;save();});invert.classList.add('maskInvert');f.appendChild(invert);
  const sync=()=>{const on=value.enabled!==false&&value.type!=='none';toggle.classList.toggle('on',on);toggle.setAttribute('aria-checked',String(on));controls.hidden=value.type==='none';invert.hidden=value.type==='none';};
  type.addEventListener('change',()=>{value.type=type.value;value.enabled=type.value!=='none';sync();save();});toggle.addEventListener('click',()=>{if(value.type==='none'){value.type='rectangle';type.value=value.type;value.enabled=true;}else value.enabled=value.enabled===false;sync();save();});sync();return f;
}
function transformKeyframesField(c,animationName="Animation") {
  const f=div('field keyframeField'),stored=storedTransformPoints(c),enabled=stored.length>0&&c.keyframes.enabled!==false,top=div('keyframeHead transformKeyframeHead');const title=document.createElement('label');title.textContent=animationName;top.appendChild(title);
  const toggle=document.createElement('button');toggle.className='transformToggle transitionToggle'+(enabled?' on':'');toggle.setAttribute('role','switch');toggle.setAttribute('aria-checked',enabled?'true':'false');toggle.setAttribute('aria-label','Enable '+animationName.toLowerCase());toggle.title='Enable or pause this animation';toggle.innerHTML='<span></span>';top.appendChild(toggle);f.appendChild(top);
  const removeAnimation=document.createElement('button');removeAnimation.className='animationRemove';removeAnimation.textContent='×';removeAnimation.title='Remove '+animationName.toLowerCase()+' and its keyframes';removeAnimation.setAttribute('aria-label','Remove '+animationName.toLowerCase());
  removeAnimation.addEventListener('click',()=>{
    selectedKeyframe=null;
    if(c._layer)putClip(c._stackClip,{transformLayers:c._stackClip.transformLayers.filter(layer=>layer.id!==c._layer.id)});
    else putClip(c,{keyframes:null});
  });top.appendChild(removeAnimation);
  toggle.addEventListener('click',()=>{let value;if(!stored.length)value={enabled:true,points:[{id:'kf-'+Date.now(),at:0,zoom:1,x:.5,y:.5},{id:'kf-'+(Date.now()+1),at:1,zoom:1.25,x:.5,y:.5}]};else value={...c.keyframes,enabled:!enabled,points:stored};if(value.enabled)c.motion={type:'none'};putClip(c,{keyframes:value,motion:c.motion});});
  if(!enabled)return f;
  const points=stored;c.keyframes={...c.keyframes,enabled:true,points};
  const addAtPlayhead = document.createElement('button'); addAtPlayhead.className='keyframeAddAt'; addAtPlayhead.textContent='◇ Add keyframe';addAtPlayhead.title='Save zoom and position at the current playhead time';
  addAtPlayhead.addEventListener('click',()=>{
    const at=clamp((playTime-c.start)/Math.max(.05,clipDuration(c)),0,1), current=singleClipMotion(c,at*Math.max(.05,clipDuration(c)));
    const id='kf-'+Date.now()+'-'+Math.random().toString(36).slice(2,7);
    const existing=transformPoints(c).map(p=>({...p}));
    const keyframes={enabled:true,points:[...existing,{id,at,zoom:current.zoom/Math.max(.1,c.zoom||1),x:current.center.x,y:current.center.y}].sort((a,b)=>a.at-b.at)};
    selectedKeyframe={clipId:c.id,pointId:id}; putClip(c,{keyframes});
  }); f.appendChild(addAtPlayhead);
  const list=div('keyframeList');
  points.forEach((point,index)=>{
    const card=div('keyframePoint'); card.innerHTML='<div class="keyframePointHead"><b>◆ Keyframe '+(index+1)+'</b><span>'+((point.at*(clipDuration(c))).toFixed(2))+'s</span></div>';
    card.dataset.keyframeId=point.id;
    if (selectedKeyframe && selectedKeyframe.clipId===c.id && selectedKeyframe.pointId===point.id) card.classList.add('selected');
    card.querySelector('.keyframePointHead').addEventListener('click',()=>{if(document.activeElement&&f.contains(document.activeElement))document.activeElement.blur();selectedKeyframe={clipId:c.id,pointId:point.id};playTime=c.start+point.at*(clipDuration(c));drawNow();renderTimeline();$$('.keyframePoint',f).forEach(x=>x.classList.toggle('selected',x===card));const zoomInput=card.querySelector('input');if(zoomInput){zoomInput.focus({preventScroll:true});zoomInput.select();}});
    const grid=div('keyframeGrid');
    for (const [prop,label,min,max] of [['zoom','Zoom',.1,8],['x','Position X',0,1],['y','Position Y',0,1]]) {
      const wrap=div('keyframeControl'); wrap.innerHTML='<label>'+label+'</label>'; const inp=document.createElement('input'); inp.type='number'; inp.min=min; inp.max=max; inp.step=.01; inp.value=(+point[prop]).toFixed(2);
      inp.addEventListener('focus',()=>{inp.select();card.classList.add('editing');}); inp.addEventListener('blur',()=>card.classList.remove('editing'));
      let saveTimer=0;inp.addEventListener('input',()=>{if(inp.value==='')return;const v=clamp(+inp.value,min,max);if(Number.isFinite(v)){point[prop]=v;playTime=c.start+point.at*(clipDuration(c));drawNow();clearTimeout(saveTimer);saveTimer=setTimeout(()=>putClip(c,{keyframes:c.keyframes},false),140);}}); inp.addEventListener('change',()=>{if(inp.value==='')inp.value=(+point[prop]).toFixed(2);clearTimeout(saveTimer);putClip(c,{keyframes:c.keyframes},false);}); wrap.appendChild(inp); grid.appendChild(wrap);
    }
    const remove=document.createElement('button'); remove.className='keyframeRemove'; remove.textContent='×'; remove.title='Remove this keyframe'; remove.setAttribute('aria-label','Remove keyframe '+(index+1)); remove.addEventListener('click',()=>{if(selectedKeyframe&&selectedKeyframe.pointId===point.id)selectedKeyframe=null;c.keyframes.points=c.keyframes.points.filter(p=>p.id!==point.id);putClip(c,{keyframes:c.keyframes.points.length?c.keyframes:null});});
    card.appendChild(remove); card.appendChild(grid); list.appendChild(card);
  });
  f.appendChild(list);
  if (revealSelectedKeyframe && selectedKeyframe && selectedKeyframe.clipId===c.id && points.some(p=>p.id===selectedKeyframe.pointId)) { revealSelectedKeyframe=false; requestAnimationFrame(()=>{const active=f.querySelector('.keyframePoint.selected');if(active)active.scrollIntoView({block:'nearest'});}); }
  return f;
}
function audioProcessingField(c){
  const field=div('field'),label=document.createElement('label');label.textContent='Audio processing · export only';field.appendChild(label);
  const value={...(c.audioProcessing||{})};
  for(const [key,name] of [['voice','Voice filter'],['denoise','Noise reduction'],['compress','Compression'],['loudness','Loudness normalization']])field.appendChild(toggleRow(name,!!value[key],enabled=>putClip(c,{audioProcessing:{...value,[key]:enabled}})));
  return field;
}
function appliedEffectsField(c,activate,isAudio=false){
  const field=div('field appliedEffects');
  const title=document.createElement('label');title.textContent='Effect stack';field.appendChild(title);
  const note=div('effectStatus');note.textContent='All listed types combine on this clip. Restore removes Magia’s changes to that type; Undo steps back one application.';field.appendChild(note);
  const definitions=[
    ['transitions','Transitions','transitions',transitionItems(c).length>0,{transition:{items:[]}}],
    ['transforms','Motion & reframing',c.keyframes||(c.transformLayers||[]).length?'animate':'transform',!!c.keyframes||(c.transformLayers||[]).length>0||(c.motion&&c.motion.type!=='none')||!!c.position&&(+c.position.x!==0||+c.position.y!==0)||!!c.zoom&&c.zoom!==1,{zoom:1,position:{x:0,y:0},motion:{type:'none'},keyframes:null,transformLayers:[]}],
    ['color','Color','color',!!c.color,{color:null}],
    ['blur','Blur','effects',!!c.blur,{blur:null}],
    ['overlays','Mask / overlay layout','effects',!!c.mask,{mask:null}],
    ['audio','Audio fades',isAudio?'animate':'clip',!!c.audioFade,{audioFade:null}],
    ['audio_cleanup','Audio processing',isAudio?'effects':'clip',!!c.audioProcessing,{audioProcessing:null}],
    ['pacing','Preset pacing','clip',!!(c.magiaEffects||{}).pacing,{}]
  ];
  let count=0;
  for(const [key,label,tab,present,reset] of definitions){
    const categories=key==='audio_cleanup'?['audio_cleanup','loudness']:[key];
    const owned=categories.some(category=>Object.prototype.hasOwnProperty.call(c.magiaEffects||{},category));
    if(!present&&!owned)continue;count++;
    const row=div('appliedEffectRow'),text=document.createElement('span');text.textContent=label+(owned?' · '+((c.magiaRecipe||{}).name||'Magia'):'');row.appendChild(text);
    const edit=document.createElement('button');edit.className='btn ghost';edit.textContent='Edit';edit.addEventListener('click',()=>activate(tab));row.appendChild(edit);
    const remove=document.createElement('button');remove.className='btn ghost';remove.textContent=owned?'Restore':'Remove';remove.title=owned?'Restore settings from before this preset':'Remove '+label;remove.addEventListener('click',()=>putClip(c,owned?{removeMagiaEffects:categories}:reset));row.appendChild(remove);field.appendChild(row);
  }
  if(!count){const empty=div('effectStatus');empty.textContent='No effects applied.';field.appendChild(empty);}
  return field;
}

function transitionStackField(c) {
  const clipDur=Math.max(.05,clipDuration(c)),f=div('field keyframeField transitionEditor'),items=transitionItems(c).map(x=>({...x}));
  const top=div('keyframeHead');top.innerHTML='<div><label>Transitions</label></div>';f.appendChild(top);
  const list=div('keyframeList');
  items.forEach((item,index)=>{
    const selected=selectedTransition&&selectedTransition.clipId===c.id&&selectedTransition.transitionId===item.id;
    const card=div('keyframePoint transitionPoint'+(selected?' selected':'')+(item.enabled===false?' disabled':''));card.dataset.transitionId=item.id;
    const head=div('keyframePointHead');head.innerHTML='<b>◆ '+esc(item.type)+' '+((item.edge||'start')==='end'?'end':'start')+'</b><span>'+clamp(+item.dur||0,0,clipDur).toFixed(2)+'s</span>';head.addEventListener('click',()=>{selectedTransition={clipId:c.id,transitionId:item.id};playTime=c.start+((item.edge||'start')==='end'?clipDur-item.dur/2:item.dur/2);drawNow();renderTimeline();renderInspector();});card.appendChild(head);
    const status=div('effectStatus');status.textContent=item.enabled===false?'Disabled':+item.dur<=0?'Zero duration':enabledTransitions(c,item.edge||'start').some(x=>x.id===item.id)?'Active on this edge':'Overridden by a later transition';card.appendChild(status);
    const type=document.createElement('select');type.className='txt';type.setAttribute('aria-label','Transition type');for(const name of ['dissolve','fade','wipe','slide','circle']){const option=document.createElement('option');option.value=name;option.textContent=name;type.appendChild(option);}type.value=item.type;type.addEventListener('change',()=>{item.type=type.value;putClip(c,{transition:transitionPayload(items)});});card.appendChild(type);
    const remove=document.createElement('button');remove.className='keyframeRemove';remove.textContent='×';remove.title='Remove transition';remove.addEventListener('click',()=>{const next=items.filter(x=>x.id!==item.id);if(selectedTransition&&selectedTransition.transitionId===item.id)selectedTransition=null;putClip(c,{transition:transitionPayload(next)});});card.appendChild(remove);
    const edge=div('transitionEdge seg');['start','end'].forEach(value=>{const b=document.createElement('button');b.textContent=value==='start'?'Clip start':'Clip end';if((item.edge||'start')===value)b.classList.add('on');b.addEventListener('click',()=>{item.edge=value;c.transition=transitionPayload(items);selectedTransition={clipId:c.id,transitionId:item.id};putClip(c,{transition:c.transition});});edge.appendChild(b);});card.appendChild(edge);
    const grid=div('keyframeGrid'),control=div('keyframeControl');control.innerHTML='<label>Duration (s)</label>';const input=document.createElement('input');input.type='number';input.min=0;input.max=clipDur;input.step=.01;input.value=clamp(+item.dur||0,0,clipDur).toFixed(2);let saveTimer=0;const saveDuration=()=>{clearTimeout(saveTimer);putClip(c,{transition:transitionPayload(items)},false);};input.addEventListener('focus',()=>{selectedTransition={clipId:c.id,transitionId:item.id};input.select();card.classList.add('selected');});input.addEventListener('input',()=>{if(input.value==='')return;const dur=clamp(+input.value,0,clipDur);if(Number.isFinite(dur)){item.dur=dur;c.transition=transitionPayload(items);playTime=c.start+((item.edge||'start')==='end'?clipDur-dur:dur);drawNow();renderTimeline();clearTimeout(saveTimer);saveTimer=setTimeout(saveDuration,140);}});input.addEventListener('change',saveDuration);control.appendChild(input);grid.appendChild(control);
    const toggle=div('keyframeControl');toggle.innerHTML='<label>Enabled</label>';const tb=document.createElement('button');tb.className='transitionToggle'+(item.enabled===false?'':' on');tb.setAttribute('role','switch');tb.setAttribute('aria-checked',item.enabled===false?'false':'true');tb.setAttribute('aria-label','Enable '+item.type+' transition');tb.innerHTML='<span></span>';tb.addEventListener('click',()=>{item.enabled=item.enabled===false;tb.classList.toggle('on',item.enabled);tb.setAttribute('aria-checked',item.enabled?'true':'false');c.transition=transitionPayload(items);putClip(c,{transition:c.transition});});toggle.appendChild(tb);grid.appendChild(toggle);card.appendChild(grid);list.appendChild(card);
  });f.appendChild(list);return f;
}
function toggleRow(label, on, onToggle) {
  const f = div('field'); const row = div('togglerow');
  const t = div('t'); t.textContent = label; row.appendChild(t);
  const sw = div('switch' + (on ? ' on' : ''));
  sw.addEventListener('click', () => { const next = !on; sw.classList.toggle('on', next); onToggle(next); });
  row.appendChild(sw); f.appendChild(row); return f;
}
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

/* ---------------- generation ---------------- */
const PROMPT_TIPS = {
  subject: 'Lead with the subject and what they are doing. Be specific: "a woman in a red coat", "a dog running through shallow water". One clear subject per shot keeps results coherent.',
  camera: 'Name the camera move and lens feel: "slow dolly-in", "handheld", "wide establishing shot", "close-up", "over-the-shoulder". This drives composition and motion.',
  light: 'Set the lighting and mood: "golden hour", "soft blue dawn light", "neon glow", "harsh midday sun", "candlelit". Light defines the emotional tone.',
  style: 'Pin the visual style: "cinematic", "3D animated", "documentary", "film grain", "shallow depth of field". Keep it consistent across your scenes for a unified look.',
};
function bindPromptHelp() {
  const help = $('#promptHelp'); const tip = $('#promptTip');
  if (!help) return;
  $$('#promptHelp button').forEach(b => b.addEventListener('click', () => {
    const k = b.dataset.k;
    if (tip.dataset.k === k) { tip.dataset.k = ''; tip.textContent = ''; return; }
    tip.dataset.k = k; tip.textContent = PROMPT_TIPS[k] || '';
  }));
}
function bindInfoTooltips() {
  const tip=div('floatingInfoTooltip');tip.setAttribute('role','tooltip');document.body.appendChild(tip);
  const show=icon=>{const copy=icon.dataset.tooltip;if(!copy)return;tip.textContent=copy;tip.classList.add('on');tip.style.left='0px';tip.style.top='0px';const r=icon.getBoundingClientRect(),tr=tip.getBoundingClientRect(),left=clamp(r.left+r.width/2-tr.width/2,8,window.innerWidth-tr.width-8);let top=r.top-tr.height-8;if(top<8)top=r.bottom+8;tip.style.left=Math.round(left)+'px';tip.style.top=Math.round(top)+'px';};
  const hide=()=>tip.classList.remove('on');
  $$('.info[data-tooltip]').forEach(icon=>{icon.addEventListener('pointerenter',()=>show(icon));icon.addEventListener('pointerleave',hide);icon.addEventListener('focus',()=>show(icon));icon.addEventListener('blur',hide);});
  window.addEventListener('scroll',hide,true);window.addEventListener('resize',hide);
}
function updateSecsHint() {
  const f = $('#genFrames'); const hint = $('#genSecsHint');
  renderModelCapability();
  if (f && hint) { const v = parseFloat(f.value); const seconds = isFinite(v) ? (v / 24).toFixed(1) : '0'; hint.textContent = '≈ ' + seconds + 's'; if ($('#composerDuration')) $('#composerDuration').textContent = seconds + 's'; }
}
let selChars = new Set();
let selRefs = new Set();
let selectedCharRefs = new Map();
let selCharsInitialized = false;
let chainDefault = false; // legacy scene-chain flag; explicit media sources are used in the composer
function prioritizedCharacterRefs(character){
  const score=id=>{const name=String((mediaById(id)||{}).name||'').toLowerCase();return name.includes('three-quarter')?1:name.includes('front face')?2:name.includes('front')?0:name.includes('left')?3:name.includes('right')?4:name.includes('back')?5:6;};
  return charImageIds(character).filter(id=>mediaById(id)).map((id,index)=>({id,index})).sort((a,b)=>score(a.id)-score(b.id)||a.index-b.index).map(x=>x.id);
}
function readySheetRefs(sheet){
  return sheet&&sheet.status==='ready'?(sheet.frames||[]).map(frame=>frame.mediaId).filter(id=>mediaById(id)):[];
}
function normalizeCharacterReferenceSelection(){
  if(!state)return;
  for(const id of Array.from(selectedCharRefs.keys()))if(!selChars.has(id))selectedCharRefs.delete(id);
  for(const id of selChars){const c=state.characters.find(x=>x.id===id);if(!c)continue;const valid=prioritizedCharacterRefs(c);if(!selectedCharRefs.has(id))selectedCharRefs.set(id,new Set(valid));else selectedCharRefs.set(id,new Set(Array.from(selectedCharRefs.get(id)).filter(mid=>valid.includes(mid))));}
  const visual=Array.from(selRefs).filter(id=>state.media.some(m=>m.id===id&&m.kind==='image')).length+(sourceSelection?1:0),budget=Math.max(0,9-visual),ids=Array.from(selChars).filter(id=>selectedCharRefs.has(id));
  let total=ids.reduce((n,id)=>n+selectedCharRefs.get(id).size,0);
  while(total>budget){let candidate=null;for(const id of ids){const size=selectedCharRefs.get(id).size;if(size>1&&(!candidate||size>selectedCharRefs.get(candidate).size))candidate=id;}if(!candidate)break;const ordered=prioritizedCharacterRefs(state.characters.find(c=>c.id===candidate));for(let i=ordered.length-1;i>=0;i--)if(selectedCharRefs.get(candidate).delete(ordered[i])){total--;break;}}
}
function selectedReferenceKinds(ids=Array.from(selRefs)){
  const media=ids.map(mediaById).filter(Boolean),images=media.filter(m=>m.kind==='image'),audio=media.filter(m=>m.kind==='audio');
  return {media,images,audio,audioSeconds:audio.reduce((sum,m)=>sum+(+m.duration||0),0)};
}
function referenceSelectionError(ids=Array.from(selRefs),includeCast=true){
  const refs=selectedReferenceKinds(ids),visual=refs.images.length+(includeCast?Array.from(allocatedCharacterReferenceCounts().values()).reduce((s,n)=>s+n,0):0)+(sourceSelection?1:0);
  if(refs.audio.length>3)return 'MiniMax H3 accepts at most 3 audio references.';
  if(refs.audio.some(m=>(+m.duration||0)<2||(+m.duration||0)>15))return 'Each audio reference must be between 2 and 15 seconds.';
  if(refs.audioSeconds>15.001)return 'Audio references may total at most 15 seconds.';
  if(refs.audio.length&&!visual)return 'Add at least one image or video reference when using audio as an H3 reference.';
  if(sourceSelection&&refs.audio.length)return 'Audio references cannot be combined with an exact opening-frame anchor. Remove the opening frame or use storyboard reference continuity.';
  return '';
}
function allocatedCharacterReferenceCounts(){normalizeCharacterReferenceSelection();return new Map(Array.from(selChars).map(id=>[id,(selectedCharRefs.get(id)||new Set()).size]));
}
function characterReferencePayload(){normalizeCharacterReferenceSelection();return Object.fromEntries(Array.from(selChars).map(id=>[id,Array.from(selectedCharRefs.get(id)||[])]));
}
function recoverStructuredPromptCast(prompt){
  if(!isStructuredH3Prompt(prompt)||selChars.size||!state)return;
  const header=String(prompt).split(/\b(?:summary|retention_analysis|detailed_description):/i)[0];
  const recovered=[];
  for(const character of state.characters){
    const escaped=character.name.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    if(new RegExp('<Subject\\s+\\d+>[^\\n.]{0,220}\\b'+escaped+'\\b','i').test(header)){
      selChars.add(character.id);selectedCharRefs.set(character.id,new Set(prioritizedCharacterRefs(character)));recovered.push(character.name);
    }
  }
  if(recovered.length){normalizeCharacterReferenceSelection();renderGenerate();toast('Attached Cast from structured prompt: '+recovered.join(' and '),'ok');}
}
function promptSkillInstruction(skill) {
  if (!skill) return '';
  return skill.instruction || (skill.description + ' Follow this workflow: ' + (skill.steps || []).join('; ') + '. Keep the result chronological, duration-safe, reference-safe, and compliant with MiniMax H3 shot, text, dialogue, soundscape, and music fields.');
}
function renderActivePromptSkill() {
  const wrap = $('#activePromptSkills'); if (!wrap) return; wrap.innerHTML = '';
  if (!activePromptSkill) return;
  const chip = document.createElement('button'); chip.className = 'activeSkillChip';
  chip.innerHTML = '<span>/' + esc(activePromptSkill.id) + '</span><b>×</b>';
  chip.title = 'Remove prompt skill'; chip.addEventListener('click', () => { activePromptSkill = null; renderActivePromptSkill(); });
  wrap.appendChild(chip);
}
const MODEL_CATALOG = [
  { id: 'h3', name: 'MiniMax H3', type: 'Video', detail: 'Local h3.c engine · 24fps · 4–15s', available: true },
  { id: 'music', name: 'YuE 2', type: 'Music', detail: 'Music generation · runtime not detected', available: false }
];
let selectedModel = 'h3';
let composerPickerMode = 'prompt';
let sideSheetOpenToken=0;
function revealSideSheet(root,panel){
  const token=++sideSheetOpenToken;
  root.classList.remove('on');root.setAttribute('aria-hidden','false');
  void panel.offsetWidth;
  requestAnimationFrame(()=>requestAnimationFrame(()=>{if(token===sideSheetOpenToken)root.classList.add('on');}));
}
function closeComposerPicker() {
  sideSheetOpenToken++;
  $('#composerPicker').classList.remove('on','detail-open','template-sheet','context-picker');
  $('#composerPickerDetail').classList.remove('characterEditor', 'sheetComposer', 'castReferenceEditor');
  $('.sheetHead', $('#composerPicker')).classList.remove('nosub');
  const sub = $('#composerPickerSubtitle');
  if (sub) sub.style.display = '';
  $('#composerPicker').setAttribute('aria-hidden','true');
}
function applyProjectStyle(t) {
  selectedTemplate = t;
  const profile = { name: t.name, prompt: t.style, skill_id: t.id, source: 'OpenMagia H3 style' };
  api('/api/project', { method: 'POST', body: { style_profile: profile, style_enabled:state.style_enabled!==false } }).then(() => {
    state.style_profile = profile; renderGenerate(); closeComposerPicker(); toast('Project style applied', 'ok');
  }).catch(e => toast(e.message, 'err'));
}
function renderComposerPicker() {
  const wrap = $('#composerPickerList'); wrap.innerHTML = ''; $('#composerPickerDetail').innerHTML = '';
  wrap.classList.toggle('sourcePickerGrid', composerPickerMode === 'source');
  const filters = $('#composerPickerFilters'); filters.innerHTML = '';
  const q = ($('#composerPickerSearch').value || '').toLowerCase();
  if (composerPickerMode === 'models') {
    $('#composerPickerTitle').textContent = 'Models';
    syncVideoModelCards();
    $('#composerPickerSubtitle').style.display = 'none';
    const speech=$('#genType').value==='speech',avatar=$('#genType').value==='avatar',models=avatar?avatarModelCards():speech?speechModelCards():$('#genType').value==='image'?imageModelCards():MODEL_CATALOG.filter(m=>m.type==='Video');
    const active=avatar?engine?.avatar?.id:speech?engine?.speech?.active:$('#genType').value==='image'?currentImageModel():selectedModel;
    for (const model of models.filter(m => (m.name + ' ' + m.type + ' ' + m.detail).toLowerCase().includes(q))) {
      const b = document.createElement('button'); b.className = 'pickerRow' + (active === model.id && model.available ? ' on' : ''); b.disabled = !model.available;
      b.innerHTML = '<span class="pickerIcon">' + (model.type === 'Video' ? '▶' : model.type === 'Speech' ? '♫' : '▣') + '</span><span><strong>' + esc(model.name) + '</strong><small>' + esc(model.type + ' · ' + model.detail) + '</small></span><em>' + (!model.available ? 'Install in settings' : active === model.id ? 'Selected' : 'Select') + '</em>';
      b.addEventListener('click', () => { selectedPickerItem = model; renderPickerDetail(); }); wrap.appendChild(b);
    }
    return;
  }
  if (composerPickerMode === 'source') {
    $('#composerPickerTitle').textContent = 'Continue frame from media';
    $('#composerPickerSubtitle').textContent = 'Choose the exact media frame that should open the new scene.'; $('#composerPickerSubtitle').style.display = '';
    const items = state.media.filter(m => ['image','video'].includes(m.kind) && (!m.status || ['ready','queued','running'].includes(m.status)) && (m.name + ' ' + m.source).toLowerCase().includes(q));
    items.sort((a,b) => (['queued','running'].includes(b.status) ? 1 : 0) - (['queued','running'].includes(a.status) ? 1 : 0));
    for (const m of items) {
      const generating = ['queued','running'].includes(m.status);
      const b = document.createElement('button'); b.className = 'sourcePickerCard' + (sourceSelection && sourceSelection.mediaId === m.id ? ' on' : '');
      const scene = state.scenes.find(s => s.mediaId === m.id);
      const preview = generating ? '<span class="generationPending"><span></span><b>Generating</b></span>' : m.kind === 'image' ? '<img src="' + esc(mediaUrl(m)) + '" alt="">' : '<video src="' + esc(mediaUrl(m)) + '" muted preload="metadata"' + (m.thumb ? ' poster="' + esc(mediaPathUrl(m.thumb)) + '"' : '') + '></video>';
      b.innerHTML = '<span class="sourceThumb">' + preview + '<em>' + (generating ? 'Next' : scene ? 'Scene' : m.kind === 'image' ? 'Image' : 'Video') + '</em></span><span class="sourceMeta"><strong>' + esc(m.name) + '</strong><small>' + esc(generating ? 'Continue from this generating media' : m.kind === 'image' ? 'Still image' : fmtDur(m.duration)) + '</small></span>';
      b.addEventListener('click', () => { selectedPickerItem = m; pendingSourceFrame = m.kind === 'image' ? 'image' : 'last'; renderPickerDetail(); }); wrap.appendChild(b);
    }
    return;
  }
  if (composerPickerMode === 'references') {
    $('#composerPickerTitle').textContent = 'Add references';
    $('#composerPickerSubtitle').textContent = 'Use images for visual identity and audio for music, rhythm, voice timbre, dialogue timing, or sound.'; $('#composerPickerSubtitle').style.display = '';
    const upload=document.createElement('button');upload.className='btn ghost referenceUpload';upload.textContent='＋ Upload image or audio';upload.addEventListener('click',()=>$('#referenceFile').click());filters.appendChild(upload);
    wrap.classList.add('sourcePickerGrid');
    const items=state.media.filter(m=>(!m.status||m.status==='ready')&&['image','audio'].includes(m.kind)&&(m.name+' '+m.source).toLowerCase().includes(q));
    for(const m of items){const b=document.createElement('button');b.className='sourcePickerCard'+(selRefs.has(m.id)?' on':'');const preview=m.kind==='image'?'<img src="'+esc(mediaUrl(m))+'" alt="">':'<span class="audioReferenceIcon">♫</span>';b.innerHTML='<span class="sourceThumb">'+preview+'<em>'+(m.kind==='audio'?'Audio':'Image')+'</em></span><span class="sourceMeta"><strong>'+esc(m.name)+'</strong><small>'+(selRefs.has(m.id)?'Added to prompt':m.kind==='audio'?fmtDur(m.duration)+' · H3 audio reference':'Available in Media')+'</small></span>';b.addEventListener('click',()=>{selectedPickerItem=m;renderPickerDetail();});wrap.appendChild(b);}
    if(!items.length)wrap.innerHTML='<div class="gempty"><p>Upload an image or compatible audio file to use it as an H3 reference.</p></div>';
    return;
  }
  if (composerPickerMode === 'cast') {
    $('#composerPickerTitle').textContent = 'Add cast';
    $('#composerPickerSubtitle').textContent = 'Choose characters whose references should be used in this scene.'; $('#composerPickerSubtitle').style.display = '';
    const create=document.createElement('button');create.className='btn ghost referenceUpload';create.textContent='＋ Create character';create.addEventListener('click',()=>openCharacterSheet());filters.appendChild(create);
    for (const character of state.characters.filter(c => c.name.toLowerCase().includes(q))) {
      const count = charImageIds(character).length;
      const b = document.createElement('button'); b.className = 'pickerRow' + (selChars.has(character.id) ? ' on' : '');
      const first=mediaById(charImageIds(character)[0]);
      const thumb=first?'<img src="'+esc(mediaUrl(first))+'" alt="">':'<span>◉</span>';
      b.innerHTML = '<span class="pickerIcon castPickerThumb">'+thumb+'</span><span><strong>' + esc(character.name) + '</strong><small>' + count + ' identity reference' + (count === 1 ? '' : 's') + (character.description?' · identity notes':'') + '</small></span><em>' + (selChars.has(character.id) ? 'Added' : 'Cast') + '</em>';
      b.addEventListener('click', () => { selectedPickerItem = character; renderPickerDetail(); }); wrap.appendChild(b);
    }
    if (!state.characters.length) wrap.innerHTML = '<div class="storyboardPickerEmpty"><span aria-hidden="true">◎</span><h3>No saved Cast members</h3><p>Save a character to Cast first, then return here to select its reference screenshots.</p></div>';
    return;
  }
  const styleMode = composerPickerMode === 'style',musicSkillMode=composerPickerMode==='music-skills';
  $('#composerPickerTitle').textContent = styleMode ? 'Project style skills' : musicSkillMode?'Music skills':'Prompt skills';
  $('#composerPickerSubtitle').textContent = styleMode ? 'Persistent visual direction applied to every new scene.' : musicSkillMode?'Choose one workflow for this song.':'Add a structured workflow to this scene prompt.'; $('#composerPickerSubtitle').style.display = '';
  if (styleMode) {
    for (const t of promptTemplates.filter(t => (t.name + ' ' + t.tagline + ' ' + t.style).toLowerCase().includes(q))) {
      const b = document.createElement('button'); b.className = 'pickerRow skillPickerRow' + (selectedTemplate && selectedTemplate.id === t.id ? ' on' : '');
      b.innerHTML = '<span class="skillPickerPreview skillStyleMini">✦</span><span><strong>' + esc(t.name) + '</strong><small>' + esc(t.tagline) + '</small></span><em>Persistent</em>';
      b.addEventListener('click', () => { closeComposerPicker(); openSkillDetail({...t,scope:'style',description:t.tagline,icon:'✦'}, 'style-picker'); }); wrap.appendChild(b);
    }
  } else {
    for (const skill of [...customSkills(),...SKILL_CATALOG].filter(s => (musicSkillMode?s.type==='music':!['music','workflow'].includes(s.type)) && (s.name + ' ' + s.id + ' ' + s.description).toLowerCase().includes(q))) {
      const selected=musicSkillMode?musicSkillId===skill.id:activePromptSkill&&activePromptSkill.id===skill.id;
      const b = document.createElement('button'); b.className = 'pickerRow skillPickerRow' + (selected ? ' on' : '');
      const preview=musicSkillMode?'<span class="musicSkillThumb" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M9 17.5a3 3 0 1 1-2-2.83V7l10-2v9.5a3 3 0 1 1-2-2.83V8L9 9.2z"/></svg></span>':skillPreviewMarkup(skill,'picker');
      b.innerHTML = '<span class="skillPickerPreview'+(skill.custom?' customSkillArt':'')+'">'+preview+'</span><span><strong>' + esc(skill.name) + '</strong><small>' + esc(skill.description) + '</small></span><em>'+esc(skill.custom?'Your skill':(skill.source_short||'OpenMagia'))+'</em>';
      bindSkillPreviewFallback(b);
      b.addEventListener('click', () => { closeComposerPicker(); openSkillDetail(skill, 'prompt-picker'); }); wrap.appendChild(b);
    }
    kickAutoplay(wrap);
  }
}
function renderPickerDetail() {
  const item = selectedPickerItem; const box = $('#composerPickerDetail'); if (!item) { box.innerHTML = ''; return; }
  const modelMode = composerPickerMode === 'models'; const styleMode = composerPickerMode === 'style'; const sourceMode = composerPickerMode === 'source'; const castMode = composerPickerMode === 'cast'; const referenceMode=composerPickerMode==='references';
  const title = item.name; const summary = item.detail || item.tagline || item.description || '';
  box.classList.toggle('referenceDetail', referenceMode);
  if(castMode){
    const refs=charImageIds(item).map(id=>mediaById(id)).filter(Boolean);
    const draft=new Set(selectedCharRefs.get(item.id)||refs.map(m=>m.id));
    box.classList.add('castReferenceEditor');
    box.innerHTML='<div class="castReferenceBody"><span class="scopeLabel">Scene cast</span><h3>'+esc(item.name)+'</h3><p class="castReferenceIntro">Choose the exact views H3 should use for this scene. All views are selected by default; the total cast and visual-reference budget is nine.</p><div class="castDetailRefs">'+refs.map((m,i)=>'<button class="castRefOption '+(draft.has(m.id)?'on':'')+'" data-char-ref="'+esc(m.id)+'"><img src="'+esc(mediaUrl(m))+'" alt="'+esc(m.name||('Reference '+(i+1)))+'"><span>'+esc((m.name||('Reference '+(i+1))).replace(item.name+' · ','').replace(item.name+' - ',''))+'</span><b>'+(draft.has(m.id)?'✓':'')+'</b></button>').join('')+'</div><label class="castIdentityLabel" for="castIdentityNotes">Identity notes <small id="castSaveState">Saved automatically</small></label><textarea id="castIdentityNotes" class="txt" placeholder="Describe stable traits that must remain consistent: hairstyle, wardrobe, materials, accessories, palette…">'+esc(item.description||'')+'</textarea><p class="castModelNote">These notes remain attached to the character. Only the selected images above are sent with this scene.</p><button class="btn ghost" id="castEnrich">✦ Enrich with model</button></div><div class="castReferenceFoot"><button class="btn ghost" id="castRemove">'+(selChars.has(item.id)?'Remove from scene':'Cancel')+'</button><button class="btn primary" id="pickerApply">'+(selChars.has(item.id)?'Save references':'Add to scene')+'</button></div>';
    $$('[data-char-ref]',box).forEach(button=>button.addEventListener('click',()=>{const id=button.dataset.charRef;if(draft.has(id))draft.delete(id);else draft.add(id);button.classList.toggle('on',draft.has(id));$('b',button).textContent=draft.has(id)?'✓':'';}));
    let castSaveTimer=0;const notes=$('#castIdentityNotes'),saveState=$('#castSaveState');
    const saveNotes=async()=>{clearTimeout(castSaveTimer);const description=notes.value.trim();item.description=description;saveState.textContent='Saving…';try{await api('/api/characters/'+item.id,{method:'PUT',body:{description}});saveState.textContent='Saved automatically';}catch(e){saveState.textContent='Save failed';toast(e.message,'err');}};
    notes.addEventListener('input',()=>{saveState.textContent='Unsaved changes';clearTimeout(castSaveTimer);castSaveTimer=setTimeout(saveNotes,350);});notes.addEventListener('blur',e=>{if(e.relatedTarget&&e.relatedTarget.id==='castEnrich')return;saveNotes();});
    $('#castEnrich').addEventListener('click',async()=>{clearTimeout(castSaveTimer);const btn=$('#castEnrich'),description=notes.value.trim();btn.disabled=true;btn.textContent='Formatting locally…';try{const out=await api('/api/characters/'+item.id+'/enrich',{method:'POST',body:{description}});item.description=out.description;notes.value=out.description;saveState.textContent='Saved automatically';toast((out.used_ai?'Enriched':'Structured')+' identity notes','ok');}catch(e){toast(e.message,'err');}finally{btn.disabled=false;btn.textContent='✦ Enrich with model';}});
    $('#castRemove',box).addEventListener('click',()=>{const remove=selChars.has(item.id);closeComposerPicker();if(remove){selChars.delete(item.id);selectedCharRefs.delete(item.id);renderGenerate();}});
    $('#pickerApply',box).addEventListener('click',()=>{if(!draft.size){toast('Select at least one reference image for '+item.name,'err');return;}if(!selChars.has(item.id)&&selChars.size+selRefs.size>=9){toast('The nine-reference budget needs at least one reference per character','err');return;}closeComposerPicker();selChars.add(item.id);selectedCharRefs.set(item.id,draft);normalizeCharacterReferenceSelection();renderGenerate();toast(item.name+' added to scene','ok');});
    $('#composerPicker').classList.add('detail-open');return;
  }
  if(referenceMode){
    const audio=item.kind==='audio';box.innerHTML='<div class="sourceDetailPreview">'+(audio?'<span class="audioReferenceIcon">♫</span>':'<img src="'+esc(mediaUrl(item))+'" alt="">')+'</div><span class="scopeLabel">'+(audio?'Audio reference':'Visual reference')+'</span><h3>'+esc(item.name)+'</h3><p>'+(audio?'Use this clip for music, rhythm, voice timbre, dialogue timing, lip sync, ambience, or sound characteristics explicitly named in your prompt. It requires at least one visual reference.':'Use this image for the product, environment, material, palette, label, or design details named in your prompt.')+'</p><div class="referenceDetailActions"><button class="btn primary" id="pickerApply">'+(selRefs.has(item.id)?'Remove reference':'Add reference')+'</button></div>';
    $('#pickerApply').addEventListener('click',()=>{if(selRefs.has(item.id))selRefs.delete(item.id);else{const next=[...selRefs,item.id],error=referenceSelectionError(next);if(error&&!error.startsWith('Add at least one image')){toast(error,'err');return;}selRefs.add(item.id);}normalizeCharacterReferenceSelection();renderGenerate();closeComposerPicker();});
    $('#composerPicker').classList.add('detail-open');return;
  }
  const body = castMode ? 'Include this character’s ordered identity references in the next generation.' : sourceMode ? (item.kind === 'image' ? 'This still image will become the opening visual reference for the generated scene.' : 'Choose whether the first or last frame of this media should become the opening visual reference.') : modelMode ? (item.type === 'Video' ? item.detail : 'Composes a finished song from a style description and lyrics. It takes no length, tempo, key, reference audio, or negative prompt - YuE 2 has no such argument, so OpenMagia offers none.')
    : styleMode ? item.style : promptSkillInstruction(item);
  const steps = item.steps || (item.defaults ? Object.entries(item.defaults).map(([k,v]) => k + ': ' + v) : []);
  const sourceGenerating = sourceMode && ['queued','running'].includes(item.status);
  const sourcePreview = sourceMode ? '<div class="sourceDetailPreview">' + (sourceGenerating ? '<span class="generationPending"><span></span><b>Generating media</b><small>The last frame will be used when it is ready</small></span>' : item.kind === 'image' ? '<img src="' + esc(mediaUrl(item)) + '" alt="">' : '<video src="' + esc(mediaUrl(item)) + '" muted controls preload="metadata"' + (item.thumb ? ' poster="' + esc(mediaPathUrl(item.thumb)) + '"' : '') + '></video>') + '</div>' : '';
  box.innerHTML = sourcePreview + '<span class="scopeLabel">' + (castMode ? 'Scene cast' : sourceMode ? 'Opening reference' : modelMode ? 'Model details' : styleMode ? 'Persistent project style' : 'Scene prompt skill') + '</span><h3>' + esc(title) + '</h3><p>' + esc(sourceGenerating ? 'Continue directly from this generation. OpenMagia will take its last frame when ready and locally refine the next prompt for visual continuity.' : summary) + '</p><div class="pickerPreview">' + esc(body) + '</div>' + (sourceMode && item.kind !== 'image' && !sourceGenerating ? '<div class="frameChoice"><button data-frame="first">First frame</button><button class="on" data-frame="last">Last frame</button></div>' : '') + (steps.length ? '<ul>' + steps.map(s => '<li>' + esc(s) + '</li>').join('') + '</ul>' : '') + '<div class="pickerDetailActions"><button class="btn primary" id="pickerApply"' + (modelMode && !item.available ? ' disabled' : '') + '>' + (castMode ? (selChars.has(item.id) ? 'Remove from scene' : 'Add to scene') : sourceMode ? (sourceGenerating ? 'Continue from this generating media' : 'Use as opening frame') : modelMode ? (item.available ? 'Use this model' : 'Coming soon') : styleMode ? 'Apply as project style' : 'Add to scene prompt') + '</button></div>';
  if(modelMode)box.innerHTML='<h3>'+esc(item.name)+'</h3><p>'+esc(item.detail)+'</p><div class="pickerDetailActions"><button class="btn primary" id="pickerApply"'+(!item.available?' disabled':'')+'>'+(item.type==='Avatar'?'Use for avatars':item.type==='Speech'?'Use for speech':item.type==='Image'?'Use for images':'Use for video')+'</button></div>';
  $$('.frameChoice button', box).forEach(b => b.addEventListener('click', () => { pendingSourceFrame = b.dataset.frame; $$('.frameChoice button', box).forEach(x => x.classList.toggle('on', x === b)); }));
  $('#pickerApply').addEventListener('click', async() => {
    if (castMode) {
      if (selChars.has(item.id)) selChars.delete(item.id);
      else {
        if (selChars.size+selRefs.size>=9) { toast('The nine-reference budget needs at least one reference per character', 'err'); return; }
        selChars.add(item.id);
      }
      renderGenerate(); closeComposerPicker();
    }
    else if (sourceMode) { sourceSelection = { mediaId:item.id, frame:pendingSourceFrame, name:item.name }; renderSourceContext(); closeComposerPicker(); }
    else if (modelMode) { try{if(item.type==='Avatar'){closeComposerPicker();return;}if(item.type==='Speech'){await selectSpeechModel(item.id);closeComposerPicker();return;}if(item.id==='huashu-motion')setVideoEngine('huashu-motion');else if(item.type==='Video')setVideoEngine('');if(item.type==='Image')await selectImageBackend(item.id);else if(item.backend)await api('/api/models/select',{method:'POST',body:{kind:'h3_backend',model_id:item.backend,role:'video_generation'}});else if(item.id==='music')$('#genType').value='music';await refresh();applyGenerationType();closeComposerPicker();}catch(error){toast(error.message,'err');} }
    else if (styleMode) applyProjectStyle(item);
    else if(composerPickerMode==='music-skills'){if(musicSkillId!==item.id)musicSkillCustomization='';musicSkillId=item.id;renderMusicSkills();compileMusicPreview(true);closeComposerPicker();$('#musicPrompt').focus();}
    else { activePromptSkill = item; renderActivePromptSkill(); closeComposerPicker(); $('#genPrompt').focus(); }
  });
  if (sourceMode && sourceSelection) {
    const clear = document.createElement('button'); clear.className = 'btn ghost pickerClear'; clear.textContent = 'Generate without opening reference';
    clear.addEventListener('click', () => { sourceSelection = null; renderSourceContext(); closeComposerPicker(); }); box.appendChild(clear);
  }
  $('#composerPicker').classList.add('detail-open');
}
function openComposerPicker(mode) {
  composerPickerMode = mode; selectedPickerItem = null; $('#composerPickerDetail').classList.remove('characterEditor','castReferenceEditor'); $('#composerPickerSearch').value = ''; $('#composerPicker').classList.toggle('context-picker',['cast','references','source'].includes(mode)); renderComposerPicker();
  revealSideSheet($('#composerPicker'),$('.pickerPanel',$('#composerPicker')));
  setTimeout(() => $('#composerPickerSearch').focus(), 0);
}
function openCharacterSheet(character=null) {
  const st={name:character&&character.name||'',notes:character&&character.description||'',selected:charImageIds(character||{}).filter(id=>mediaById(id)),query:'',browserFolder:''};
  composerSheetTemplate({
    id:'character',mode:'character',title:character?'Edit character':'Create character',
    subtitle:'Choose ordered identity references and keep stable character details together.',state:()=>st,
    topHtml:s=>'<label class="castIdentityLabel">Name</label><input id="characterName" class="txt" value="'+esc(s.name)+'" placeholder="Character name">',
    bindTop:(box,s)=>$('#characterName').addEventListener('input',e=>{s.name=e.target.value;}),
    gallery:{folderAware:true,columns:3,
      heading:()=> 'Identity references',small:s=>s.selected.length+' / 9 ordered',items:()=>state.media.filter(m=>m.kind==='image'),
      matches:(m,q)=>(m.name||'').toLowerCase().includes(q),searchPlaceholder:'Search images',wrapId:'characterGridWrap',queryKey:'query',
      gridHtml:(m,s)=>'<button class="sourcePickerCard '+(s.selected.includes(m.id)?'on':'')+'" data-character-media="'+esc(m.id)+'"><span class="sourceThumb"><img src="'+esc(mediaUrl(m))+'" alt="" loading="lazy" decoding="async"><em>'+(s.selected.includes(m.id)?'Ref '+(s.selected.indexOf(m.id)+1):'Image')+'</em></span><span class="sourceMeta"><strong>'+esc(m.name)+'</strong></span></button>',
      emptyText:(s,hasItems)=>hasItems?'No images match your search.':'Import or upload an image to create this character.',
      bindGrid:(box,s)=>$$('[data-character-media]',box).forEach(button=>button.addEventListener('click',()=>{const id=button.dataset.characterMedia,i=s.selected.indexOf(id);if(i>=0)s.selected.splice(i,1);else if(s.selected.length<9)s.selected.push(id);else{toast('MiniMax H3 supports at most 9 reference images','err');return;}$$('[data-character-media]',box).forEach(card=>{const order=s.selected.indexOf(card.dataset.characterMedia);card.classList.toggle('on',order>=0);const tag=$('em',card);if(tag)tag.textContent=order>=0?'Ref '+(order+1):'Image';});$('.characterGalleryHead small',box).textContent=s.selected.length+' / 9 ordered';}))
    },
    middleHtml:s=>'<label class="castIdentityLabel">Identity notes <small>Optional</small></label><textarea id="characterNotes" class="txt" placeholder="Stable hairstyle, wardrobe, materials, accessories and colors…">'+esc(s.notes)+'</textarea><input id="characterFile" type="file" accept="image/*" multiple hidden><button class="btn ghost characterUpload" id="characterUpload">＋ Upload images</button>',
    bindMiddle:(box,s,ctl)=>{$('#characterNotes').addEventListener('input',e=>{s.notes=e.target.value;});$('#characterUpload').addEventListener('click',()=>$('#characterFile').click());$('#characterFile').addEventListener('change',async e=>{const files=Array.from(e.target.files||[]);if(!files.length)return;try{for(const file of files){const m=await api('/api/upload',{method:'POST',raw:file,headers:{'X-File-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'}});s.selected.push(m.id);}await refresh();ctl.redraw();}catch(error){toast(error.message,'err');}});},
    actionsHtml:()=>'<div class="sheetActions"><button class="btn ghost" id="characterCancel">Cancel</button><button class="btn primary" id="characterSave">'+(character?'Save character':'Create character')+'</button></div>',
    bindActions:(box,s,ctl)=>{$('#characterCancel').addEventListener('click',ctl.close);$('#characterSave').addEventListener('click',async()=>{const name=s.name.trim()||'Character',description=s.notes.trim();if(!s.selected.length){toast('Choose at least one identity reference','err');return;}try{if(character)await api('/api/characters/'+character.id,{method:'PUT',body:{name,description,images:s.selected}});else{const created=await api('/api/characters',{method:'POST',body:{name,description,images:s.selected}});selChars.add(created.id);}await refresh();ctl.close();toast(character?'Character updated':'Character created','ok');}catch(error){toast(error.message,'err');}});}
  });
}
function openCustomSkillSheet(){
  const st={name:'',purpose:'',trigger:'',inputs:'',workflow:'',constraints:'',output:''};
  composerSheetTemplate({
    id:'custom-skill',mode:'custom-skill',title:'Create custom skill',subtitle:'Answer a short brief. The local prompt model will turn it into a reusable prompt workflow.',state:()=>st,
    topHtml:s=>'<label class="castIdentityLabel">Skill name</label><input id="customSkillName" class="txt" value="'+esc(s.name)+'" placeholder="Example: Architectural walkthrough director">',
    bindTop:(box,s)=>$('#customSkillName').addEventListener('input',e=>{s.name=e.target.value;}),
    middleHtml:s=>'<div class="customSkillForm"><label class="wide">What should this skill help create?<textarea id="customSkillPurpose" class="txt" placeholder="The outcome and creative specialty…">'+esc(s.purpose)+'</textarea></label><label>When should it be used?<input id="customSkillTrigger" class="txt" placeholder="Requests or situations that activate it"></label><label>What inputs does it need?<input id="customSkillInputs" class="txt" placeholder="Brief, references, copy, duration…"></label><label class="wide">What workflow should it follow?<textarea id="customSkillWorkflow" class="txt" placeholder="Important questions, decisions, and ordered steps…">'+esc(s.workflow)+'</textarea></label><label>What must it preserve or avoid?<textarea id="customSkillConstraints" class="txt" placeholder="Facts, identity, text, safety, continuity…">'+esc(s.constraints)+'</textarea></label><label>What should the final output contain?<textarea id="customSkillOutput" class="txt" placeholder="Prompt structure, checks, deliverables…">'+esc(s.output)+'</textarea></label></div>',
    bindMiddle:(box,s)=>{for(const [id,key] of [['customSkillPurpose','purpose'],['customSkillTrigger','trigger'],['customSkillInputs','inputs'],['customSkillWorkflow','workflow'],['customSkillConstraints','constraints'],['customSkillOutput','output']])$('#'+id).addEventListener('input',e=>{s[key]=e.target.value;});},
    actionsHtml:()=>'<div class="sheetActions"><button class="btn ghost" id="customSkillCancel">Cancel</button><button class="btn primary" id="customSkillCreate">Create custom skill</button></div>',
    bindActions:(box,s,ctl)=>{$('#customSkillCancel').addEventListener('click',ctl.close);$('#customSkillCreate').addEventListener('click',async()=>{const button=$('#customSkillCreate');if(!s.name.trim()||!s.purpose.trim()){toast('Add a skill name and describe what it should create','err');return;}button.disabled=true;button.textContent='Composing locally…';try{const out=await api('/api/prompt/custom-skill',{method:'POST',body:s});const skill={id:out.id,name:s.name.trim(),description:out.description,category:'custom',type:'video',scope:'prompt',custom:true,icon:'✦',steps:out.steps||[],specification:out.specification};saveCustomSkills([skill,...customSkills().filter(x=>x.id!==skill.id)]);ctl.close();skillFilter='custom';$$('[data-skill-filter]').forEach(x=>x.classList.toggle('on',x.dataset.skillFilter==='custom'));renderSkillsCenter();toast((out.used_ai?'Composed':'Structured')+' custom skill locally','ok');}catch(error){toast(error.message,'err');button.disabled=false;button.textContent='Create custom skill';}});}
  });
}
function openReferenceSheet(){
  // Standalone references may use every slot except one identity view per
  // attached character. Adding one automatically releases lower-priority
  // cast views, so the sheet must not count every saved character image.
  const maxRefs=Math.max(0,12-selChars.size-(sourceSelection?1:0));
  const st={sel:Array.from(selRefs).filter(id=>mediaById(id)),q:'',browserFolder:''};
  composerSheetTemplate({id:'reference',mode:'references',title:'Add references',subtitle:'Choose images for visual guidance and audio for music, rhythm, voice, dialogue timing, lip sync, ambience, or sound.',state:()=>st,
    gallery:{folderAware:true,columns:3,heading:()=> 'Image and audio references',small:s=>s.sel.length+' / '+maxRefs+' selected',items:()=>state.media.filter(m=>['image','audio'].includes(m.kind)),matches:(m,q)=>(m.name||'').toLowerCase().includes(q),searchPlaceholder:'Search images, audio, and folders',wrapId:'referenceGridWrap',queryKey:'q',
      gridHtml:(m,s)=>mediaCardHtml(m,{picked:s.sel.includes(m.id),tag:s.sel.includes(m.id)?'Selected':m.kind.charAt(0).toUpperCase()+m.kind.slice(1),sub:m.kind==='audio'?fmtDur(m.duration)+' · reference audio':m.folder||'Media'}),emptyText:(s,has)=>has?'No references match your search.':'Import an image or audio file to use it as a reference.',
      bindGrid:(box,s)=>$$('[data-media-card]',box).forEach(card=>card.addEventListener('click',()=>{const id=card.dataset.mediaCard,i=s.sel.indexOf(id);if(i>=0)s.sel.splice(i,1);else{const next=[...s.sel,id],error=referenceSelectionError(next);if(error&&!error.startsWith('Add at least one image')){toast(error,'err');return;}if(s.sel.length<maxRefs)s.sel.push(id);else{toast('MiniMax H3 supports at most 12 mixed reference files','err');return;}}card.classList.toggle('on',s.sel.includes(id));const m=mediaById(id),tag=$('em',card);if(tag)tag.textContent=s.sel.includes(id)?'Selected':m.kind.charAt(0).toUpperCase()+m.kind.slice(1);$('.characterGalleryHead small',box).textContent=s.sel.length+' / '+maxRefs+' selected';}))},
    middleHtml:()=>'<input id="referenceSheetFile" type="file" accept="image/*,audio/wav,audio/mpeg,audio/mp4,audio/aac,audio/flac,audio/ogg,.opus" multiple hidden><button class="btn ghost characterUpload" id="referenceSheetUpload">＋ Upload images or audio</button><p class="pickerDetailNote">Audio: WAV, MP3, M4A, AAC, FLAC, OGG, or Opus · 2–15 seconds each · 15 seconds total.</p>',
    bindMiddle:(box,s,ctl)=>{$('#referenceSheetUpload').addEventListener('click',()=>$('#referenceSheetFile').click());$('#referenceSheetFile').addEventListener('change',async e=>{const files=Array.from(e.target.files||[]);try{for(const file of files){const m=await api('/api/upload',{method:'POST',raw:file,headers:{'X-File-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'}});if(['image','audio'].includes(m.kind)&&s.sel.length<maxRefs)s.sel.push(m.id);}await refresh();ctl.redraw();}catch(error){toast(error.message,'err');}});},
    actionsHtml:()=>'<div class="sheetActions"><button class="btn ghost" id="referenceCancel">Cancel</button><button class="btn primary" id="referenceApply">Add references</button></div>',
    bindActions:(box,s,ctl)=>{$('#referenceCancel').addEventListener('click',ctl.close);$('#referenceApply').addEventListener('click',()=>{const error=referenceSelectionError(s.sel);if(error){toast(error,'err');return;}selRefs=new Set(s.sel);normalizeCharacterReferenceSelection();renderGenerate();ctl.close();toast(s.sel.length+' reference'+(s.sel.length===1?'':'s')+' ready','ok');});}
  });
}
function openSourceSheet(){
  const st={selected:sourceSelection&&sourceSelection.mediaId||'',frame:sourceSelection&&sourceSelection.frame||'last',updateStyle:false,q:'',browserFolder:''};
  composerSheetTemplate({id:'source',mode:'source',title:'Continue frame from media',subtitle:'Use a video edge as the exact opening frame. Cast identity notes remain active.',state:()=>st,
    gallery:{folderAware:true,columns:3,heading:()=> 'Videos',small:s=>s.selected?'1 selected':'Choose one',items:()=>state.media.filter(m=>m.kind==='video'&&(!m.status||['ready','queued','running'].includes(m.status))),matches:(m,q)=>(m.name||'').toLowerCase().includes(q),searchPlaceholder:'Search videos and folders',wrapId:'sourceGridWrap',queryKey:'q',
      gridHtml:(m,s)=>mediaCardHtml(m,{picked:s.selected===m.id,tag:['queued','running'].includes(m.status)?'Generating':'Video',sub:['queued','running'].includes(m.status)?'Final frame available when generation finishes':m.folder||fmtDur(m.duration)}),emptyText:(s,has)=>has?'No videos match your search.':'Generate or import a video first.',
      bindGrid:(box,s,ctl)=>$$('[data-media-card]',box).forEach(card=>card.addEventListener('click',()=>{s.selected=card.dataset.mediaCard;s.frame='last';ctl.redraw();}))},
    middleHtml:s=>{const m=mediaById(s.selected);if(!m)return '<p class="pickerDetailNote">Choose a video above.</p>';const pending=['queued','running'].includes(m.status);return '<div class="selectedMediaSummary"><strong>'+esc(m.name)+'</strong><small>'+esc(pending?'The next scene will wait, then use this generation’s exact final frame.':'Choose the exact edge frame that must open the next scene. H3 keeps Cast identity through its saved identity notes in this mode.')+'</small></div>'+(!pending?'<div class="frameChoice"><button data-source-frame="first" class="'+(s.frame==='first'?'on':'')+'">First frame</button><button data-source-frame="last" class="'+(s.frame!=='first'?'on':'')+'">Last frame</button></div>':'')+'<label class="continuityOption"><input id="sourceUpdateStyle" type="checkbox" '+(s.updateStyle?'checked':'')+'><span><b>Update project continuity style</b><small>Optional and separate from selecting the frame.</small></span></label>';},
    bindMiddle:(box,s)=>{$$('[data-source-frame]',box).forEach(button=>button.addEventListener('click',()=>{s.frame=button.dataset.sourceFrame;$$('[data-source-frame]',box).forEach(x=>x.classList.toggle('on',x===button));}));const update=$('#sourceUpdateStyle',box);if(update)update.addEventListener('change',()=>s.updateStyle=update.checked);},
    actionsHtml:()=>'<div class="sheetActions"><button class="btn ghost" id="sourceCancel">Cancel</button><button class="btn primary" id="sourceApply">Use as opening frame</button></div>',
    bindActions:(box,s,ctl)=>{$('#sourceCancel').addEventListener('click',ctl.close);$('#sourceApply').addEventListener('click',()=>{const m=mediaById(s.selected);if(!m){toast('Choose a video first','err');return;}sourceSelection={mediaId:m.id,frame:s.frame||'last',name:m.name};renderSourceContext();ctl.close();if(s.updateStyle)createOrUpdateContinuityStyle(m.id,null);});}
  });
}

function sourceContinuityContext(mediaId){
  const m=mediaById(mediaId),scene=state.scenes.find(s=>s.mediaId===mediaId||s.id===(m&&m.scene_id));if(!m)return '';
  const chars=(scene&&scene.character_ids||[]).map(id=>state.characters.find(c=>c.id===id)).filter(Boolean).map(c=>c.name+': '+(c.description||'identity locked by references'));
  return ['Selected continuation media: '+m.name,scene&&scene.prompt?'Previous scene action: '+compactScenePrompt(scene.prompt):'',chars.length?'Attached character locks: '+chars.join(' | '):'',scene&&scene.guide_answers?'Original refinement context: '+JSON.stringify(scene.guide_answers):''].filter(Boolean).join('\n');
}
function compactScenePrompt(prompt){const text=String(prompt||'').trim();if(text.length<=6000)return text;const start=text.lastIndexOf('CUT 01'),end=text.indexOf('overall_soundscape:',start);return start>=0?text.slice(start,end>start?end:undefined).trim().slice(0,5500):text.slice(-5500);}

function storyboardCurrentReferences(){
  normalizeCharacterReferenceSelection();
  return {character_ids:Array.from(selChars),character_reference_ids:characterReferencePayload(),reference_media_ids:Array.from(selRefs)};
}
function storyboardNewCard(index){
  const refs=storyboardCurrentReferences();
  return {id:'draft-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,7),name:'Scene '+(index+1),prompt:'',...refs,continue_previous:index>0,source_media_id:index===0&&sourceSelection?sourceSelection.mediaId:null,source_name:index===0&&sourceSelection?sourceSelection.name:''};
}
function ensureStoryboardDraft(){
  if(storyboardProjectSlug!==(state&&state.slug)){clearTimeout(storyboardSaveTimer);storyboardDraft=null;storyboardProjectSlug=state&&state.slug;}
  if(storyboardDraft)return storyboardDraft;
  const saved=state&&state.storyboard_draft;
  if(saved&&Array.isArray(saved.scenes)&&saved.scenes.length>=2)storyboardDraft=JSON.parse(JSON.stringify(saved));
  else storyboardDraft={id:'storyboard-'+Date.now().toString(36),style_profile:{...(state.style_profile||{}),prompt:String($('#genStyle').value||((state.style_profile||{}).prompt||''))},use_project_style:state.style_enabled!==false,optimize_scenes:false,output:{aspect:$('#genAspect').value||canvasAspect(state.canvas),resolution:$('#genResolution').value,quality:$('#genQuality').value,frames:+$('#genFrames').value||56,steps:+$('#genSteps').value||30,seed:+$('#genSeed').value||42,audio_mode:$('#genAudioMode').value,audio_notes:$('#genAudioNotes').value},scenes:[]};
  while(storyboardDraft.scenes.length<2)storyboardDraft.scenes.push(storyboardNewCard(storyboardDraft.scenes.length));
  return storyboardDraft;
}
function storyboardReferenceItems(card){
  const items=[];
  for(const cid of card.character_ids||[]){const character=state.characters.find(c=>c.id===cid);if(!character)continue;const ids=(card.character_reference_ids||{})[cid]||[];for(const mid of ids){const media=mediaById(mid);if(media)items.push({media,label:character.name,type:'cast',characterId:cid});}}
  for(const mid of card.reference_media_ids||[]){const media=mediaById(mid);if(media)items.push({media,label:media.name,type:'reference'});}
  return items;
}
function storyboardPromptSkills(){return [...customSkills(),...SKILL_CATALOG.filter(skill=>!['music','workflow'].includes(skill.type))];}
function storyboardPromptSkill(card){return storyboardPromptSkills().find(skill=>skill.id===card.prompt_skill_id)||null;}
async function storyboardSkillWithSpecification(card){
  const skill=storyboardPromptSkill(card);if(!skill)return null;
  // Execution uses the concise catalog contract. Full SKILL.md documents are
  // for the human detail view and must never be injected into the local model.
  return skill;
}
function storyboardReferenceCount(card,index){return storyboardReferenceItems(card).length+((card.source_media_id||(index>0&&card.continue_previous!==false))?1:0);}
function storyboardBudgetLabel(card,index){
  const anchored=!!(card.source_media_id||(index>0&&card.continue_previous!==false));
  const audio=(card.reference_media_ids||[]).filter(id=>(mediaById(id)||{}).kind==='audio').length;
  if(!anchored)return storyboardReferenceItems(card).length+' refs'+(audio?' · '+audio+' audio':'');
  if(audio)return '1 continuity frame · Ref2VA · '+audio+' audio';
  const cast=(card.character_ids||[]).length;
  return '1 frame'+(cast?' · '+cast+' Cast identity note'+(cast===1?'':'s'):'');
}
function constrainStoryboardReferences(card,index){
  let remaining=9-((card.source_media_id||(index>0&&card.continue_previous!==false))?1:0),kept=0;
  const selected={};
  for(const cid of card.character_ids||[]){const ids=((card.character_reference_ids||{})[cid]||[]).slice(0,Math.max(0,remaining));if(ids.length){selected[cid]=ids;remaining-=ids.length;kept+=ids.length;}}
  card.character_reference_ids=selected;card.character_ids=(card.character_ids||[]).filter(cid=>selected[cid]);const audio=(card.reference_media_ids||[]).filter(id=>(mediaById(id)||{}).kind==='audio').slice(0,3),images=(card.reference_media_ids||[]).filter(id=>(mediaById(id)||{}).kind==='image').slice(0,Math.max(0,remaining));card.reference_media_ids=[...images,...audio];kept+=card.reference_media_ids.length;
  return kept;
}
function storyboardAnchorCount(card,index){return (card.source_media_id||(index>0&&card.continue_previous!==false))?1:0;}
function openStoryboardReferencePicker(card,index,mode){
  const selected=new Set(mode==='cast'?Object.values(card.character_reference_ids||{}).flat():mode==='skill'?(card.prompt_skill_id?[card.prompt_skill_id]:[]):(card.reference_media_ids||[]));storyboardPickerState={card,index,mode,selected,q:'',folder:''};
  $('#storyboardPickerTitle').textContent=mode==='cast'?'Add cast':mode==='skill'?'Add skill':'Add references';$('#storyboardPickerSubtitle').textContent=mode==='cast'?'Choose the exact character views used for this scene.':mode==='skill'?'Choose one prompt workflow for this scene. It will be applied during Refine and before generation.':'Choose visual references and up to three audio references for music, rhythm, voice, timing, or sound.';$('#storyboardPickerSearch').value='';$('#storyboardPickerSearch').placeholder=mode==='cast'?'Search cast':mode==='skill'?'Search skills':'Search images and audio';$('#storyboardPickerApply').textContent=mode==='cast'?'Save cast':mode==='skill'?'Use skill':'Save references';
  const picker=$('#storyboardReferencePicker'),panel=$('.storyboardPickerPanel',picker);panel.classList.toggle('skillMode',mode==='skill');panel.classList.toggle('referenceMode',mode==='references');renderStoryboardReferencePicker();picker.classList.add('on');picker.setAttribute('aria-hidden','false');$('#storyboardPickerSearch').focus({preventScroll:true});
}
function closeStoryboardReferencePicker(){storyboardPickerState=null;const picker=$('#storyboardReferencePicker');picker.classList.remove('on');picker.setAttribute('aria-hidden','true');$('.storyboardPickerPanel',picker).classList.remove('skillMode','referenceMode');}
function storyboardPickerFixedCount(){if(!storyboardPickerState)return 0;const {card,index,mode}=storyboardPickerState;const other=mode==='cast'?(card.reference_media_ids||[]).length:Object.values(card.character_reference_ids||{}).reduce((sum,ids)=>sum+ids.length,0);return storyboardAnchorCount(card,index)+other;}
function toggleStoryboardPickerItem(id){const picker=storyboardPickerState;if(!picker)return;if(picker.selected.has(id))picker.selected.delete(id);else{const m=mediaById(id),audio=Array.from(picker.selected).filter(x=>(mediaById(x)||{}).kind==='audio').length;if(m&&m.kind==='audio'&&audio>=3){toast('MiniMax H3 accepts at most 3 audio references','err');return;}const limit=picker.mode==='references'?12:9;if(storyboardPickerFixedCount()+picker.selected.size>=limit){toast('This scene already uses all reference slots','err');return;}picker.selected.add(id);}renderStoryboardReferencePicker();}
function renderStoryboardReferencePicker(){
  const picker=storyboardPickerState;if(!picker)return;const content=$('#storyboardPickerContent'),q=picker.q.toLowerCase();content.innerHTML='';
  if(picker.mode==='skill'){
    const skills=storyboardPromptSkills().filter(skill=>(skill.name+' '+skill.id+' '+skill.description).toLowerCase().includes(q));
    const group=div('storyboardPickerGroup storyboardSkillPickerList');
    group.innerHTML=skills.map(skill=>'<button class="pickerRow skillPickerRow '+(picker.selected.has(skill.id)?'on':'')+'" data-storyboard-skill="'+esc(skill.id)+'"><span class="skillPickerPreview '+(skill.custom?'customSkillArt':'')+'">'+skillPreviewMarkup(skill,'picker')+'</span><span><strong>'+esc(skill.name)+'</strong><small>'+esc(skill.description)+'</small></span><em>'+(picker.selected.has(skill.id)?'Selected':skill.custom?'Custom':'Prompt')+'</em></button>').join('')||'<div class="gempty"><p>No skills match this search.</p></div>';
    content.appendChild(group);bindSkillPreviewFallback(group);kickAutoplay(group);
    $$('[data-storyboard-skill]',content).forEach(button=>button.addEventListener('click',()=>{picker.selected=new Set([button.dataset.storyboardSkill]);renderStoryboardReferencePicker();}));
    $('#storyboardPickerBudget').textContent='';
    return;
  }else if(picker.mode==='cast'){
    let visibleCharacters=0;
    for(const character of state.characters){const refs=prioritizedCharacterRefs(character).map(mediaById).filter(Boolean).filter(m=>!q||(character.name+' '+m.name).toLowerCase().includes(q));if(!refs.length)continue;visibleCharacters++;const group=div('storyboardPickerGroup');group.innerHTML='<h3>'+esc(character.name)+'</h3><p>Select only the views this scene needs.</p><div class="storyboardPickerGrid">'+refs.map(m=>'<button class="storyboardPickerItem '+(picker.selected.has(m.id)?'on':'')+'" data-storyboard-pick="'+esc(m.id)+'"><img src="'+esc(mediaUrl(m))+'" alt=""><span>'+esc((m.name||character.name).replace(character.name+' · ','').replace(character.name+' - ',''))+'</span>'+(picker.selected.has(m.id)?'<b>✓</b>':'')+'</button>').join('')+'</div>';content.appendChild(group);}
    // A completed character sheet is shown in the Cast tab, so it must also
    // be selectable here. It is promoted to a saved character when applied.
    for(const sheet of (state.sheets||[]).filter(item=>item.status==='ready')){const refs=readySheetRefs(sheet).map(mediaById).filter(Boolean).filter(m=>!q||((sheet.name||'')+' '+m.name).toLowerCase().includes(q));if(!refs.length)continue;visibleCharacters++;const group=div('storyboardPickerGroup');group.innerHTML='<h3>'+esc(sheet.name||'Character')+'</h3><p>Select only the views this scene needs.</p><div class="storyboardPickerGrid">'+refs.map(m=>'<button class="storyboardPickerItem '+(picker.selected.has(m.id)?'on':'')+'" data-storyboard-pick="'+esc(m.id)+'"><img src="'+esc(mediaUrl(m))+'" alt=""><span>'+esc((m.name||sheet.name||'Character').replace((sheet.name||'Character')+' · ','').replace((sheet.name||'Character')+' - ',''))+'</span>'+(picker.selected.has(m.id)?'<b>✓</b>':'')+'</button>').join('')+'</div>';content.appendChild(group);}
    if(!visibleCharacters){const empty=div('storyboardPickerEmpty');empty.innerHTML='<span aria-hidden="true">◎</span><h3>No saved Cast members</h3><p>Save a character to Cast first, then return here to select its reference screenshots.</p><button class="btn ghost" data-close-cast-picker>Back to storyboard</button>';content.appendChild(empty);$('[data-close-cast-picker]',empty).addEventListener('click',closeStoryboardReferencePicker);}
  }else{
    const folder=picker.folder||'';
    const images=state.media.filter(m=>['image','audio'].includes(m.kind)&&(m.folder||'')===folder&&(!q||(m.name||'').toLowerCase().includes(q)));
    const folderTiles=!folder&&!q?(state.mediaFolders||[]).map(path=>({path,count:state.media.filter(m=>['image','audio'].includes(m.kind)&&(m.folder||'')===path).length})).filter(x=>x.count):[];
    const group=div('storyboardPickerGroup');
    group.innerHTML=(folder?'<div class="storyboardFolderNav"><button class="sheetFolderBack" data-storyboard-folder-back>← All media</button><span class="sheetFolderCurrent">'+esc(folder)+'</span></div>':'')+'<div class="storyboardPickerGrid">'+folderTiles.map(x=>'<button class="sheetFolderCard" data-storyboard-folder="'+esc(x.path)+'"><span>📁</span><strong>'+esc(x.path)+'</strong><small>'+x.count+' reference'+(x.count===1?'':'s')+'</small></button>').join('')+images.map(m=>'<button class="storyboardPickerItem '+(picker.selected.has(m.id)?'on':'')+'" data-storyboard-pick="'+esc(m.id)+'">'+(m.kind==='audio'?'<i class="audioReferenceIcon">♫</i>':'<img src="'+esc(mediaUrl(m))+'" alt="">')+'<span>'+esc(m.name||(m.kind==='audio'?'Audio':'Image'))+'</span>'+(picker.selected.has(m.id)?'<b>✓</b>':'')+'</button>').join('')+'</div>';
    content.appendChild(group);
    $$('[data-storyboard-folder]',content).forEach(button=>button.addEventListener('click',()=>{picker.folder=button.dataset.storyboardFolder;picker.q='';$('#storyboardPickerSearch').value='';renderStoryboardReferencePicker();}));
    const back=$('[data-storyboard-folder-back]',content);if(back)back.addEventListener('click',()=>{picker.folder='';picker.q='';$('#storyboardPickerSearch').value='';renderStoryboardReferencePicker();});
  }
  $$('[data-storyboard-pick]',content).forEach(button=>button.addEventListener('click',()=>toggleStoryboardPickerItem(button.dataset.storyboardPick)));const used=storyboardPickerFixedCount()+picker.selected.size;$('#storyboardPickerBudget').textContent=picker.mode==='references'?'':used+' / 9 references';
}
async function applyStoryboardReferencePicker(){
  const picker=storyboardPickerState;if(!picker)return;const {card,index,mode,selected}=picker;
  if(mode==='cast'){
    const apply=$('#storyboardPickerApply');apply.disabled=true;apply.textContent='Saving…';
    try{
      for(const sheet of [...(state.sheets||[])]){
        const images=readySheetRefs(sheet).filter(id=>selected.has(id));if(!images.length)continue;
        const character=await api('/api/sheets/'+sheet.id+'/save',{method:'POST',body:{name:sheet.name,description:sheet.identity,images}});
        state.sheets=state.sheets.filter(item=>item.id!==sheet.id);state.characters=[...state.characters.filter(item=>item.id!==character.id),character];delete sheetSel[sheet.id];
      }
      const mapping={};for(const character of state.characters){const ids=prioritizedCharacterRefs(character).filter(id=>selected.has(id));if(ids.length)mapping[character.id]=ids;}card.character_reference_ids=mapping;card.character_ids=Object.keys(mapping);
    }catch(error){apply.disabled=false;apply.textContent='Save cast';toast(error.message,'err');return;}
  }else if(mode==='skill')card.prompt_skill_id=Array.from(selected)[0]||null;else card.reference_media_ids=Array.from(selected);
  if(mode!=='skill')constrainStoryboardReferences(card,index);closeStoryboardReferencePicker();if(card._magia){renderMagiaContext();return;}renderStoryboard();scheduleStoryboardSave();toast(mode==='cast'?'Scene cast updated':mode==='skill'?(card.prompt_skill_id?'Skill added to Scene '+(index+1):'Skill removed from scene'):'Scene references updated','ok');
}
function captureStoryboardFields(){
  if(!storyboardDraft)return;
  const style=$('#storyboardStyle');if(style)storyboardDraft.style_profile={...(storyboardDraft.style_profile||{}),name:(storyboardDraft.style_profile||{}).name||'Storyboard project style',prompt:style.value,source:(storyboardDraft.style_profile||{}).source||'custom'};
  const value=id=>$(id)&&$(id).value;storyboardDraft.output={aspect:value('#storyboardAspect')||'1:1',resolution:value('#storyboardResolution')||'native',quality:value('#storyboardQuality')||'high',frames:+(storyboardDraft.output||{}).frames||56,steps:+value('#storyboardSteps')||30,seed:Number(value('#storyboardSeed')||42),audio_mode:value('#storyboardAudioMode')||'effects',audio_notes:value('#storyboardAudioNotes')||''};
  storyboardDraft.optimize_scenes=false;
}
function scheduleStoryboardSave(){if(productionReview)return;captureStoryboardFields();clearTimeout(storyboardSaveTimer);const slug=storyboardProjectSlug,draft=JSON.parse(JSON.stringify(storyboardDraft));if(!slug||!draft)return;storyboardSaveTimer=setTimeout(()=>api('/api/projects/'+encodeURIComponent(slug)+'/storyboard',{method:'POST',body:{project_slug:slug,storyboard_draft:draft}}).catch(()=>{}),300);}
function renderStoryboard(){
  const draft=ensureStoryboardDraft(),style=draft.style_profile||{};
  const fastvideo=engine&&engine.h3_backend==='fastvideo';
  ['storyboardQuality','storyboardSteps'].forEach(id=>{$('#'+id).closest('label').hidden=fastvideo;});
  if(fastvideo)draft.output.steps=8;
  renderStoryboardModelCapability(draft);
  $('#storyboardStyle').value=style.prompt||'';$('#storyboardStyleEnabled').checked=draft.use_project_style!==false;
  draft.optimize_scenes=false;const out=draft.output||{};$('#storyboardAspect').value=out.aspect||canvasAspect(state.canvas);$('#storyboardResolution').value=out.resolution||'native';$('#storyboardQuality').value=out.quality||'high';$('#storyboardSteps').value=out.steps||30;$('#storyboardSeed').value=out.seed??42;$('#storyboardAudioMode').value=out.audio_mode||'effects';$('#storyboardAudioNotes').value=out.audio_notes||'';
  const wrap=$('#storyboardScenes');wrap.innerHTML='';
  draft.scenes.forEach((card,index)=>{
    const el=div('storyboardScene');el.dataset.cardId=card.id;
    const refs=storyboardReferenceItems(card),continuity=index>0&&card.continue_previous!==false;
    const promptSkill=storyboardPromptSkill(card);
    const castChips=(card.character_ids||[]).map(cid=>{const character=state.characters.find(c=>c.id===cid),count=((card.character_reference_ids||{})[cid]||[]).length;return character&&count?'<button class="storyboardCastChip" data-edit-storyboard-cast><span>'+esc(character.name)+'</span><b>Cast · '+count+' ref'+(count===1?'':'s')+'</b></button>':'';}).join('');
    el.innerHTML='<div class="storyboardSceneHead"><span class="storyboardSceneNumber">'+(index+1)+'</span><input class="txt storyboardSceneName" value="'+esc(card.name||('Scene '+(index+1)))+'" aria-label="Scene name"><button class="storyboardSceneRemove" aria-label="Remove scene" '+(draft.scenes.length<=2?'disabled':'')+'>×</button></div><div class="storyboardSceneBody"><textarea class="txt storyboardScenePrompt" placeholder="Describe this scene in chronological H3 format…">'+esc(card.prompt||'')+'</textarea><div class="storyboardSceneContext">'+(promptSkill?'<button class="storyboardSkillChip" data-edit-storyboard-skill><span>✦ '+esc(promptSkill.name)+'</span><b aria-label="Remove skill">×</b></button>':'')+castChips+'<button class="storyboardContextAdd storyboardAddSkill">✦ Skills</button><button class="storyboardContextAdd storyboardAddCast">＋ Add cast</button><button class="storyboardContextAdd storyboardAddReferences">＋ Add references</button>'+(index>0?'<button class="storyboardCopyPrevious">Copy Scene '+index+' references</button>':'')+'</div><div class="storyboardCardLabel"><span>Visual references</span></div><div class="storyboardRefs">'+(refs.length?refs.map((r,i)=>'<div class="storyboardRef" data-ref-index="'+i+'"><img src="'+esc(mediaUrl(r.media))+'" alt=""><span>'+esc(r.label)+'</span><button aria-label="Remove reference">×</button></div>').join(''):'<span class="storyboardNoRefs">No Cast or visual-reference images attached.</span>')+'</div><label class="storyboardContinuity"><input type="checkbox" '+(continuity?'checked':'')+' '+(index===0?'disabled':'')+'><span class="storyboardContinuityMark"></span><span><strong>'+(index===0?(card.source_media_id?'Include selected opening frame':'Start a new sequence'):'Include Scene '+index+' last frame')+'</strong><small>'+(index===0?(card.source_media_id?esc(card.source_name||'The selected frame is the opening authority.'):'This scene has no predecessor.'):'Optional. The last frame becomes the visual opening authority; attached Cast remains as identity notes because H3 cannot combine both conditioning modes.')+'</small></span></label><div class="storyboardCardActions"><label class="storyboardDuration">Duration<input class="txt" type="number" min="0.34" max="15" step="0.1" value="'+(((+(card.params||{}).frames||+out.frames||56)/24).toFixed(1))+'"><span>s</span></label><button class="btn ghost storyboardRefine">✦ Refine</button><span class="storyboardBudget">'+storyboardBudgetLabel(card,index)+'</span></div></div>';
    if(productionReview){
     $('.storyboardContinuity',el).hidden=true;
     $('.storyboardSceneRemove',el).hidden=true;
     $('.storyboardAddSkill',el).hidden=true;
     $('.storyboardRefine',el).hidden=true;
     if(card.preview_url){const image=document.createElement('img');image.src=mediaPathUrl(card.preview_url);image.alt='Storyboard composition reference';image.className='approvedComposition';$('.storyboardSceneBody',el).prepend(image);}
    }
    $('.storyboardCardLabel span',el).textContent='References';const emptyRefs=$('.storyboardNoRefs',el);if(emptyRefs)emptyRefs.textContent='No Cast, visual, or audio references attached.';$$('.storyboardRef',el).forEach((node,i)=>{if((refs[i].media||{}).kind==='audio'){const img=$('img',node),icon=document.createElement('i');icon.className='audioReferenceIcon';icon.textContent='♫';img.replaceWith(icon);}});if(index>0&&refs.some(r=>(r.media||{}).kind==='audio')){$('.storyboardContinuity small',el).textContent='The previous final frame becomes Picture 1 in Ref2VA, followed by the selected visual and audio references.';}
    $('.storyboardSceneName',el).addEventListener('input',e=>{card.name=e.target.value;scheduleStoryboardSave();});$('.storyboardScenePrompt',el).addEventListener('input',e=>{card.prompt=e.target.value;updateStoryboardSummary();scheduleStoryboardSave();});$('.storyboardSceneRemove',el).addEventListener('click',()=>{if(draft.scenes.length<=2)return;draft.scenes.splice(index,1);draft.scenes.forEach((x,i)=>{if(!x.name||/^Scene \d+$/.test(x.name))x.name='Scene '+(i+1);if(i===0)x.continue_previous=false;});renderStoryboard();scheduleStoryboardSave();});
    $('.storyboardAddSkill',el).addEventListener('click',()=>openStoryboardReferencePicker(card,index,'skill'));const skillChip=$('[data-edit-storyboard-skill]',el);if(skillChip){skillChip.addEventListener('click',event=>{if(event.target.closest('b')){card.prompt_skill_id=null;renderStoryboard();scheduleStoryboardSave();}else openStoryboardReferencePicker(card,index,'skill');});}$('.storyboardAddCast',el).addEventListener('click',()=>openStoryboardReferencePicker(card,index,'cast'));$('.storyboardAddReferences',el).addEventListener('click',()=>openStoryboardReferencePicker(card,index,'references'));$$('[data-edit-storyboard-cast]',el).forEach(button=>button.addEventListener('click',()=>openStoryboardReferencePicker(card,index,'cast')));if(index>0)$('.storyboardCopyPrevious',el).addEventListener('click',()=>{const previous=draft.scenes[index-1];card.character_ids=[...(previous.character_ids||[])];card.character_reference_ids=JSON.parse(JSON.stringify(previous.character_reference_ids||{}));card.reference_media_ids=[...(previous.reference_media_ids||[])];card.prompt_skill_id=previous.prompt_skill_id||card.prompt_skill_id||null;const kept=constrainStoryboardReferences(card,index);renderStoryboard();scheduleStoryboardSave();toast(kept+' reference'+(kept===1?'':'s')+' and scene skill copied from Scene '+index,'ok');});$('.storyboardContinuity input',el).addEventListener('change',e=>{card.continue_previous=e.target.checked;const before=storyboardReferenceItems(card).length,kept=constrainStoryboardReferences(card,index);renderStoryboard();scheduleStoryboardSave();if(kept<before)toast('One reference was removed to reserve the last-frame continuity slot','ok');});
    $$('.storyboardRef',el).forEach(node=>node.querySelector('button').addEventListener('click',()=>{const item=refs[+node.dataset.refIndex];if(item.type==='reference')card.reference_media_ids=(card.reference_media_ids||[]).filter(id=>id!==item.media.id);else{card.character_reference_ids[item.characterId]=(card.character_reference_ids[item.characterId]||[]).filter(id=>id!==item.media.id);if(!card.character_reference_ids[item.characterId].length)card.character_ids=(card.character_ids||[]).filter(id=>id!==item.characterId);}renderStoryboard();scheduleStoryboardSave();}));
    const durationInput=$('.storyboardDuration input',el),effectiveFrames=+(card.params||{}).frames||+out.frames||56;durationInput.type='text';durationInput.inputMode='decimal';durationInput.removeAttribute('min');durationInput.removeAttribute('max');durationInput.removeAttribute('step');$('.storyboardDuration span',el).textContent='seconds';const framesLabel=document.createElement('label');framesLabel.className='storyboardDuration storyboardFrames';framesLabel.innerHTML='Frames<input class="txt" type="text" inputmode="numeric" value="'+effectiveFrames+'"><span>frames</span>';const framesInput=$('input',framesLabel);$('.storyboardCardActions',el).insertBefore(framesLabel,$('.storyboardRefine',el));const timingChanged=()=>{draft.optimized_fingerprint=null;draft.continuity_review=null;scheduleStoryboardSave();};durationInput.addEventListener('input',event=>{const raw=parseFloat(event.target.value);if(!Number.isFinite(raw))return;const frames=clamp(Math.round(clamp(raw,.34,15)*24),8,360);card.params={...(card.params||{}),frames};framesInput.value=frames;timingChanged();});durationInput.addEventListener('change',event=>{event.target.value=(((card.params||{}).frames||effectiveFrames)/24).toFixed(1);});framesInput.addEventListener('input',event=>{const raw=parseInt(event.target.value,10);if(!Number.isFinite(raw))return;const frames=clamp(raw,8,360);card.params={...(card.params||{}),frames};durationInput.value=(frames/24).toFixed(1);timingChanged();});framesInput.addEventListener('change',event=>{event.target.value=String((card.params||{}).frames||effectiveFrames);});$('.storyboardRefine',el).addEventListener('click',()=>refineStoryboardCard(card,el));wrap.appendChild(el);
  });updateStoryboardSummary();
}
function updateStoryboardSummary(){if(!storyboardDraft)return;const label=$('#storyboardGenerate span');if(label)label.textContent='Generate '+storyboardDraft.scenes.length+' scene'+(storyboardDraft.scenes.length===1?'':'s');}
function openStoryboard(){ensureStoryboardDraft();renderStoryboard();renderStoryboardModelCapability(ensureStoryboardDraft());$('#storyboardWorkspace').classList.add('on');$('#storyboardWorkspace').setAttribute('aria-hidden','false');document.body.classList.add('storyboardOpen');$('.storyboardBody').scrollTop=0;$('#storyboardClose').focus({preventScroll:true});ensureProductionView();renderProductionBoard();}
function closeStoryboard(){if(productionReview)leaveApprovedSceneForm();else scheduleStoryboardSave();$('#storyboardWorkspace').classList.remove('on');$('#storyboardWorkspace').setAttribute('aria-hidden','true');document.body.classList.remove('storyboardOpen');}
function renderMagiaContext(){if(!magiaCard)return;const wrap=$('#magiaContext'),skill=storyboardPromptSkill(magiaCard),parts=[];for(const id of magiaCard.character_ids||[]){const character=state.characters.find(item=>item.id===id);if(character)parts.push('<span>'+esc(character.name)+'</span>');}for(const id of magiaCard.reference_media_ids||[]){const media=mediaById(id);if(media)parts.push('<span>'+esc(media.name)+'</span>');}if(skill)parts.push('<span>✦ '+esc(skill.name)+'</span>');wrap.innerHTML=parts.join('')||'<small>No context added</small>';updateMagiaPlan();}
function updateMagiaPlan(){const seconds=Math.max(1,parseFloat($('#magiaDuration')&&$('#magiaDuration').value)||30),block=$('#magiaOptimize')&&$('#magiaOptimize').checked?5:15,count=Math.ceil(seconds/block),plan=$('#magiaPlan');if(plan)plan.textContent=count<2?'Increase duration to create at least 2 scenes':count>24?'Maximum 24 scenes':count+' scenes · '+block+' seconds each'+(seconds%block?' · shorter final scene':'')+' · up to 24';}
function openMagia(){openTimelineMagia('storyboard');}

function closeMagia(){const sheet=$('#magiaSheet');sheet.classList.remove('on');sheet.setAttribute('aria-hidden','true');magiaCard=null;}
function localMagiaStoryboard(idea,seconds,optimize){
  const block=optimize?5:15,count=Math.ceil(seconds/block),base=Date.now();
  return Array.from({length:count},(_,index)=>{
    const duration=Math.min(block,seconds-index*block),card=storyboardNewCard(index),progress=index/Math.max(1,count-1),beat=index===0?'Establish the protagonist, setting, style, and initial emotional situation through a specific opening action.':index===count-1?'Complete the promised outcome and emotional resolution, then finish on a satisfying final image; do not end mid-action.':progress<.5?'Develop the discovery or pursuit through a new causal action that advances the story.':progress<.8?'Deliver the central encounter and emotional turn through visible behavior and reaction.':'Show the consequences of the emotional turn and prepare the final resolution.';
    return {...card,id:'magia-'+base+'-'+index,name:'Scene '+(index+1),prompt:'Scene '+(index+1)+' of '+count+', '+duration.toFixed(2)+' seconds. '+(index?'Continue from the exact final frame of the previous scene. ':'Begin the story. ')+beat+' Preserve this complete story intent without showing later beats early: '+idea,original_prompt:idea,continue_previous:index>0,params:{...(card.params||{}),frames:Math.max(8,Math.round(duration*24))},duration_seconds:duration,character_ids:[...(magiaCard.character_ids||[])],character_reference_ids:{...(magiaCard.character_reference_ids||{})},reference_media_ids:[...(magiaCard.reference_media_ids||[])],prompt_skill_id:magiaCard.prompt_skill_id||null,required_prompt_skill_id:magiaCard.prompt_skill_id||null};
  });
}
async function createMagiaStoryboard(){const idea=$('#magiaIdea').value.trim(),seconds=parseFloat($('#magiaDuration').value),optimize=$('#magiaOptimize').checked;if(!idea){toast('Describe the idea first','err');$('#magiaIdea').focus();return;}if(!Number.isFinite(seconds)||seconds<1){toast('Enter a duration of at least one second','err');return;}const count=Math.ceil(seconds/(optimize?5:15));if(count>24){toast('Magia supports up to 24 scenes for this scene length','err');return;}const button=$('#magiaCreate'),draft=ensureStoryboardDraft(),skill=storyboardPromptSkill(magiaCard);button.disabled=true;button.querySelector('span').textContent='Building storyboard…';try{let result;try{result=await api('/api/storyboards/magia',{method:'POST',body:{idea,duration_seconds:seconds,optimize_five_seconds:optimize,use_ai:true,style:(draft.style_profile||{}).prompt||'',skill_direction:promptSkillInstruction(skill),context:{character_ids:magiaCard.character_ids||[],character_reference_ids:magiaCard.character_reference_ids||{},reference_media_ids:magiaCard.reference_media_ids||[],prompt_skill_id:magiaCard.prompt_skill_id||null}}});}catch(error){if(error.status!==404)throw error;result={scenes:localMagiaStoryboard(idea,seconds,optimize),used_ai:false,compatibility_fallback:true};}draft.scenes=result.scenes;draft.output={...(draft.output||{}),audio_mode:(draft.output||{}).audio_mode||'effects'};if(result.project_style){draft.style_profile={...(draft.style_profile||{}),name:'Magia style',prompt:result.project_style,skill_id:null,source:'magia'};draft.use_project_style=true;}draft.optimize_scenes=false;draft.continuity_review=null;draft.optimized_fingerprint=null;closeMagia();renderStoryboard();scheduleStoryboardSave();$('.storyboardBody').scrollTop=0;toast(result.compatibility_fallback?'Storyboard created. Restart OpenMagia before AI refinement.':(result.used_ai?'Magia prepared ':'Created ')+result.scenes.length+' scene'+(result.scenes.length===1?'':'s')+' · '+((draft.output||{}).audio_mode||'effects')+' audio',result.compatibility_fallback?'warn':'ok');}catch(error){toast(error.message,'err');}finally{button.disabled=false;button.querySelector('span').textContent='Create storyboard';}}
function storyboardIdentityNotes(card){
  const notes=(card.character_ids||[]).map(id=>state.characters.find(c=>c.id===id)).filter(Boolean).map(c=>c.name+': '+String(c.description||c.identity_notes||'Preserve this character’s established identity and anatomy.').trim());
  return notes.length?' Cast identity notes (text only; these are not Picture references): '+notes.join(' '):'';
}
function selectedSceneIdentityNotes(){
  const notes=Array.from(selChars).map(id=>state.characters.find(c=>c.id===id)).filter(Boolean).map(c=>c.name+': '+String(c.description||c.identity_notes||'Preserve this character’s established identity and anatomy.').trim());
  return notes.length?' Cast identity notes (text only; these are not Picture references): '+notes.join(' '):'';
}
function singleSceneFormatContext(){
  const continuation=!!sourceSelection;
  const visualIds=Array.from(selRefs);
  const characterIds=Array.from(selChars);
  const hasReferences=visualIds.length||characterIds.length;
  const continuity=continuation?('Picture 1 is only the selected opening frame and is the exact frame-zero authority. Continue without a visual reset; preserve composition, anatomy, environment, camera axis, pose, motion direction, lighting, visible text, passenger count, seating, props, vehicle state, and spatial relationships; introduce no unlisted element. '+sourceContinuityContext(sourceSelection.mediaId)+selectedSceneIdentityNotes()):'';
  return {continuation,continuity_reference:false,mode:continuation?'i2va':(hasReferences?'ref2va':'t2va'),character_ids:continuation?[]:characterIds,character_reference_ids:continuation?{}:characterReferencePayload(),reference_media_ids:continuation?[]:visualIds,continuity};
}
function storyboardFormatContext(card,index){
  const continuation=!!(card.source_media_id||(index>0&&card.continue_previous!==false));
  const hasAudio=(card.reference_media_ids||[]).some(id=>(mediaById(id)||{}).kind==='audio');
  const continuityMode=continuation?(hasAudio?'reference':String(card.continuity_mode||'frame')):'none',hybrid=continuityMode==='reference';
  const hasLooseReferences=!!((card.character_ids||[]).length||(card.reference_media_ids||[]).length||Object.values(card.character_reference_ids||{}).some(ids=>(ids||[]).length));
  const continuity=continuation?(hybrid?'The previous scene final frame is ordered Picture 1 and is the highest authority for opening state. Cast pictures follow it as identity authorities. Continue the established passenger count, seating, props, vehicle, camera axis, motion direction, lighting, HUD, and spatial relationships; introduce no unlisted element.':'Picture 1 is only the previous scene final frame and is the exact opening authority. Continue without a visual reset; preserve composition, anatomy, environment, camera axis, pose, motion direction, lighting, HUD, passenger count, seating, props, vehicle state, and spatial relationships; introduce no unlisted element.'+storyboardIdentityNotes(card)):'';
  return {continuation,continuity_reference:hybrid,mode:continuation?(hybrid?'ref2va':'i2va'):(hasLooseReferences?'ref2va':'t2va'),character_ids:continuation&&!hybrid?[]:(card.character_ids||[]),character_reference_ids:continuation&&!hybrid?{}:(card.character_reference_ids||{}),reference_media_ids:continuation&&!hybrid?[]:(card.reference_media_ids||[]),continuity};
}
function storyboardCreativeBody(value){
  const text=String(value||'').trim();
  if(!isStructuredH3Prompt(text))return text;
  const marker=text.lastIndexOf('detailed_description:')>=0?'detailed_description:':'integrated_multimodal_description:';
  const start=text.lastIndexOf(marker);if(start<0)return text;
  let body=text.slice(start+marker.length);const stops=['overall_soundscape:','non_diegetic_music:'].map(field=>body.indexOf(field)).filter(index=>index>=0);
  if(stops.length)body=body.slice(0,Math.min(...stops));
  return body.trim();
}
async function refineStoryboardCard(card,el){
  const prompt=String(card.prompt||'').trim();if(!prompt){toast('Write this scene prompt first','err');return;}const button=$('.storyboardRefine',el),draft=ensureStoryboardDraft(),index=storyboardDraft.scenes.indexOf(card);button.disabled=true;button.textContent='Opening…';
  try{storyboardRefineTarget={card,index,skill:await storyboardSkillWithSpecification(card),draft};openPromptSheet('storyboard');}catch(error){storyboardRefineTarget=null;toast(error.message,'err');}finally{button.disabled=false;button.textContent='✦ Refine';}
}
function continuityReviewFingerprint(draft){return JSON.stringify({style:(draft.style_profile||{}).prompt||'',scenes:(draft.scenes||[]).map(s=>({prompt:s.prompt||'',frames:+(s.params||{}).frames||+(draft.output||{}).frames||56,duration:s.duration_seconds||null,skill:s.prompt_skill_id||null,requiredSkill:s.required_prompt_skill_id||null,cast:s.character_ids||[],refs:s.character_reference_ids||{},media:s.reference_media_ids||[],continue:s.continue_previous!==false,mode:s.continuity_mode||'frame'}))});}
function closeContinuityReview(){continuityAuditState=null;const sheet=$('#continuityReviewSheet');sheet.classList.remove('on');sheet.setAttribute('aria-hidden','true');}
function renderContinuityReview(result,draft,fingerprint){
  continuityAuditState={result,draft,fingerprint};const issues=result.issues||[],wrap=$('#continuityReviewIssues');wrap.innerHTML='';
  $('#continuityReviewStatus').textContent=result.fix_error || (result.fixes_used_ai?'Choose a local AI repair for each issue. Preview changes before applying.':'Review continuity issues or edit the storyboard manually.');
  issues.forEach((issue,i)=>{
    const scene=draft.scenes[issue.scene_index],el=div('continuityIssue');
    el.innerHTML='<h3>'+esc((scene&&scene.name)||('Scene '+(issue.scene_index+1)))+' · '+esc(issue.title)+'</h3><p>'+esc(issue.detail)+'</p><label class="continuityFixToggle"><input type="checkbox" data-continuity-enabled="'+i+'" checked> Include this repair</label><label>Local AI suggestion<select class="txt" data-continuity-resolution="'+i+'"><option value="">Choose a repair…</option></select></label>';
    const select=$('select',el);
    for(const option of issue.fix_options||[]){const node=document.createElement('option');node.value=option.id;node.textContent=option.label;select.appendChild(node);}
    const manual=document.createElement('option');manual.value='manual';manual.textContent='Edit this scene manually';select.appendChild(manual);
    wrap.appendChild(el);
  });
  const sheet=$('#continuityReviewSheet');sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');$('#continuityReviewConfirm').textContent='Preview selected fixes';
}
async function requestContinuityReview(draft){
  if(continuityAuditPending)return;continuityAuditPending=true;const button=$('#storyboardGenerate'),original=button.querySelector('span').textContent;button.querySelector('span').textContent='Checking continuity…';let generateAfterAudit=false;
  try{const fingerprint=continuityReviewFingerprint(draft);const result=await api('/api/continuity/audit',{method:'POST',body:{style_profile:draft.style_profile,scenes:draft.scenes,use_ai:true,suggest_fixes:true}});if((result.issues||[]).length){renderContinuityReview(result,draft,fingerprint);}else{draft.continuity_review={confirmed_at:new Date().toISOString(),resolutions:[],fingerprint};scheduleStoryboardSave();generateAfterAudit=true;}}catch(error){toast('Continuity review could not run: '+error.message,'err');}finally{continuityAuditPending=false;button.querySelector('span').textContent=original;}
  if(generateAfterAudit)await generateStoryboard();
}
async function confirmContinuityReview(){
  const audit=continuityAuditState;if(!audit)return;
  if(audit.fingerprint!==continuityReviewFingerprint(audit.draft)){closeContinuityReview();toast('The storyboard changed. Run continuity review again.','err');return;}
  if(audit.proposed){
    let count=0;
    for(const [i,edit] of audit.proposed.edits.entries()){
      if(!$('[data-continuity-accept="'+i+'"]').checked)continue;
      const card=audit.draft.scenes[edit.scene_index];card.prompt=edit.prompt;card.refined_prompt=edit.prompt;
      if(edit.params_patch)card.params={...(card.params||{}),...edit.params_patch};
      if(edit.prompt_skill_id)card.prompt_skill_id=edit.prompt_skill_id;
      card.guide_answers={...(card.guide_answers||{}),continuity_review:[edit.explanation]};count++;
    }
    if(!count){toast('Enable at least one proposed scene change','err');return;}
    delete audit.draft.continuity_review;scheduleStoryboardSave();closeContinuityReview();renderStoryboard();
    toast('Applied '+count+' scene repair'+(count===1?'':'s')+'. Review the changes, then generate to recheck continuity.','ok');return;
  }
  const choices=[];
  for(let i=0;i<(audit.result.issues||[]).length;i++){
    if(!$('[data-continuity-enabled="'+i+'"]').checked)continue;
    const value=$('[data-continuity-resolution="'+i+'"]').value;
    if(value==='manual'){closeContinuityReview();toast('Update the scene, then review continuity again','ok');return;}
    if(!value){toast('Choose a repair for each enabled issue','err');return;}
    choices.push({issue_index:i,option_id:value,enabled:true});
  }
  if(!choices.length){toast('Enable at least one repair','err');return;}
  const button=$('#continuityReviewConfirm');button.disabled=true;button.textContent='Preparing local AI edits…';
  try{
    const proposed=await api('/api/continuity/resolve',{method:'POST',body:{scenes:audit.draft.scenes,style_profile:audit.draft.style_profile||{},issues:audit.result.issues,choices,fingerprint:audit.result.fingerprint}});
    if(continuityAuditState!==audit)return;
    audit.proposed=proposed;const wrap=$('#continuityReviewIssues');wrap.innerHTML='';
    for(const [i,edit] of proposed.edits.entries()){
      const el=div('continuityIssue');el.innerHTML='<label class="continuityFixToggle"><input type="checkbox" data-continuity-accept="'+i+'" checked> Apply to '+esc(audit.draft.scenes[edit.scene_index].name||('Scene '+(edit.scene_index+1)))+'</label><p>'+esc(edit.explanation)+'</p><details><summary>Before</summary><pre></pre></details><h3>Proposed prompt</h3><pre class="continuityProposed"></pre>';
      $('details pre',el).textContent=edit.before;$('.continuityProposed',el).textContent=edit.prompt;
      if(edit.params_patch||edit.prompt_skill_id){const note=document.createElement('p');note.textContent=[edit.params_patch?'Restore '+edit.params_patch.frames+' frames':null,edit.prompt_skill_id?'Restore required skill: '+edit.prompt_skill_id:null].filter(Boolean).join(' · ');el.appendChild(note);}
      wrap.appendChild(el);
    }
    $('#continuityReviewStatus').textContent='Local AI preview. Only enabled scene changes will be applied. Nothing has been queued.';
    button.textContent='Apply enabled changes';
  }catch(error){toast(error.message,'err');button.textContent='Preview selected fixes';}finally{button.disabled=false;}
}
function renderStoryboardModelCapability(draft){
  const box=$('#storyboardModelCapability');if(!box)return false;
  const fastvideo=engine&&engine.h3_backend==='fastvideo';
  const short=fastvideo&&draft.scenes.some(card=>+(card.params||{}).frames<120||(!(card.params||{}).frames&&+(draft.output||{}).frames<120));
  const anchored=fastvideo&&draft.scenes.some((card,index)=>(card.source_media_id||(index>0&&card.continue_previous!==false))&&card.continuity_mode!=='reference');
  box.hidden=!(short||anchored);if(box.hidden){box.replaceChildren();return false;}
  const message=document.createElement('div');message.textContent=anchored?'FastVideo can’t use opening frames.':'FastVideo needs at least 5 seconds per scene.';box.replaceChildren(message);
  const button=document.createElement('button');button.className='actionLink';button.textContent='Switch to H3';box.appendChild(button);
  button.onclick=async()=>{button.disabled=true;try{const management=await api('/api/models/manage'),replacement=(management.installations||[]).find(item=>item.available&&['h3-metal','h3mlx'].includes(item.backend_id));if(!replacement){message.textContent='Install H3 to use this option.';button.textContent='Open settings';button.onclick=()=>{closeStoryboard();setHubView('settings');};button.disabled=false;return;}await api('/api/models/select',{method:'POST',body:{kind:'h3_backend',model_id:replacement.backend_id,role:'video_generation'}});await refresh();renderStoryboard();}catch(error){message.textContent=error.message;button.disabled=false;}};
  return true;
}
async function generateStoryboard(){
  if(productionReview)return generateApprovedSceneForm();
  if(storyboardSubmitting||continuityAuditPending)return;captureStoryboardFields();const draft=ensureStoryboardDraft();if(renderStoryboardModelCapability(draft)){$('#storyboardModelCapability').scrollIntoView({block:'nearest'});return;}const empty=draft.scenes.findIndex(s=>!String(s.prompt||'').trim());if(empty>=0){toast('Scene '+(empty+1)+' needs a prompt','err');return;}const fingerprint=continuityReviewFingerprint(draft);if(!draft.continuity_review||draft.continuity_review.fingerprint!==fingerprint){await requestContinuityReview(draft);return;}const out=draft.output||{},aspect=out.aspect||'1:1',native=out.resolution==='native',landscape=aspect==='16:9',portrait=aspect==='9:16',dims=native?(landscape?[1344,768]:portrait?[768,1344]:[768,768]):(landscape?[896,512]:portrait?[512,896]:[512,512]),h3mlx=engine&&engine.h3_backend==='h3mlx',quality=h3mlx?{layers:35,reuse:out.quality==='balanced'?2:1}:({balanced:{layers:45,reuse:2},high:{layers:50,reuse:1},reference:{layers:50,reuse:1}}[out.quality]||{layers:45,reuse:2});
  if(native&&(+out.frames||56)>=240&&(out.quality==='high'||out.quality==='reference'))toast('Attempting the selected full '+(out.quality==='reference'?'Reference':'High')+' schedule. Long native renders may take substantially longer; OpenMagia will use one clearly reported stable retry only if the process stalls.','ok');
  storyboardSubmitting=true;$('#storyboardWorkspace').classList.add('storyboardSubmitting');const button=$('#storyboardGenerate');button.querySelector('span').textContent='Queuing storyboard…';
  try{for(let index=0;index<draft.scenes.length;index++){const card=draft.scenes[index],cardFrames=clamp(+(card.params||{}).frames||+out.frames||56,8,360),context=storyboardFormatContext(card,index),structured=isStructuredH3Prompt(card.prompt),migrateContinuation=context.continuation&&structured,skill=await storyboardSkillWithSpecification(card);if(!migrateContinuation&&!skill)continue;button.querySelector('span').textContent=(migrateContinuation?'Preparing continuity and skill contract for':'Applying '+skill.name+' to')+' Scene '+(index+1)+'…';const originalPrompt=card.original_prompt||card.prompt;const refined=await api('/api/prompt/format',{method:'POST',body:{idea:migrateContinuation?storyboardCreativeBody(card.prompt):card.prompt,style:(draft.style_profile||{}).prompt||'',frames:cardFrames,character_ids:context.character_ids,character_reference_ids:context.character_reference_ids,reference_media_ids:context.reference_media_ids,continuity_reference:context.continuity_reference,mode:context.mode,task:'scene',use_ai:!structured,prompt_skill_id:skill&&skill.id,answers:{skill_instruction:promptSkillInstruction(skill),continuity:context.continuity}}});card.original_prompt=originalPrompt;card.refined_prompt=refined.expanded_idea;card.skill_compilation=refined.skill_compilation;card.prompt=refined.prompt;card.guide_answers={...(card.guide_answers||{}),prompt_skill_id:skill&&skill.id,skill_instruction:promptSkillInstruction(skill),continuity:context.continuity};}
    const payload={id:draft.id,style_profile:draft.style_profile,use_project_style:draft.use_project_style!==false,output:{width:dims[0],height:dims[1],frames:clamp(+out.frames||56,8,360),steps:clamp(+out.steps||30,1,h3mlx?30:60),seed:+out.seed||42,quality:out.quality||'high',layers:quality.layers,reuse:quality.reuse,audio_mode:out.audio_mode||'effects',audio_notes:out.audio_notes||''},scenes:draft.scenes};
    button.querySelector('span').textContent='Queuing storyboard…';const result=await api('/api/storyboards/generate',{method:'POST',body:payload});storyboardDraft=null;closeStoryboard();$('#genType').value='video';applyGenerationType();toast(result.scenes.length+' scenes queued in order','ok');await refresh(true);}catch(error){toast(error.message,'err');}finally{storyboardSubmitting=false;$('#storyboardWorkspace').classList.remove('storyboardSubmitting');if(storyboardDraft)updateStoryboardSummary();}
}

async function createOrUpdateContinuityStyle(mediaId,button){
  const original=button&&button.textContent;if(button){button.disabled=true;button.textContent='Building continuity style…';}
  try{const out=await api('/api/continuity/style',{method:'POST',body:{media_id:mediaId,use_ai:true}});state.style_profile={name:out.profile.name,prompt:out.profile.prompt,skill_id:out.profile.skill_id,source:out.profile.source};state.style_enabled=true;state.base_prompt=out.profile.prompt;state.project_style_skills=[...(state.project_style_skills||[]).filter(x=>x.id!==out.profile.id),out.profile];renderGenerate();toast((out.used_ai?'Refined':'Built')+' project continuity style','ok');return true;}
  catch(error){toast('Could not update project style: '+error.message,'err');return false;}
  finally{if(button){button.disabled=false;button.textContent=original;}}
}
function renderGenerate() {
  applyGenerationType();
  // Style (persistent across the whole film) + Continue-from-previous toggle
  const styleEl = $('#genStyle');
  const profile = state.style_profile || { name: state.base_prompt ? 'Custom project style' : 'No project style', prompt: state.base_prompt || '' };
  if (profile.skill_id && (!selectedTemplate || selectedTemplate.id !== profile.skill_id)) selectedTemplate = promptTemplates.find(t => t.id === profile.skill_id) || null;
  if (styleEl && document.activeElement !== styleEl) styleEl.value = profile.prompt || '';
  $('#sharedStyleEnabled').checked=state.style_enabled!==false;

  // Cast is opt-in per scene; selected members appear as removable context.
  if (!selCharsInitialized) selCharsInitialized = true;
  const wrap = $('#genChars'); wrap.innerHTML = '';
  for (const c of state.characters.filter(c => selChars.has(c.id))) {
    const allocated=allocatedCharacterReferenceCounts().get(c.id)||0;
    const b = document.createElement('button'); b.textContent = c.name + ' · Cast · '+allocated+' ref'+(allocated===1?'':'s');
    if (selChars.has(c.id)) b.classList.add('on');
    b.title = 'Edit the character references used in this scene';
    b.setAttribute('aria-pressed', selChars.has(c.id) ? 'true' : 'false');
    b.addEventListener('click', () => { openComposerPicker('cast'); selectedPickerItem=c; renderPickerDetail(); });
    wrap.appendChild(b);
  }
  const refWrap=$('#genRefs');refWrap.innerHTML='';
  for(const m of state.media.filter(m=>selRefs.has(m.id))){const chip=document.createElement('button');chip.className='referenceChip';chip.innerHTML=(m.kind==='audio'?'<i class="audioReferenceIcon">♫</i>':'<img src="'+esc(mediaUrl(m))+'" alt="">')+'<span>'+esc(m.name)+'</span><b>×</b>';chip.title='Remove '+(m.kind==='audio'?'audio':'visual')+' reference';chip.addEventListener('click',()=>{selRefs.delete(m.id);renderGenerate();});refWrap.appendChild(chip);}
  renderActivePromptSkill();
  renderSourceContext();
  const anchored=!!sourceSelection;
  $('#referencePickerBtn').hidden=false;
  $('#castPickerBtn').title=anchored?'Cast images are sent with the continuity frame through Ref2VA':'';
  const refs = selectedReferenceCount();
  $('#composerRefs').textContent = refs + ' / 9 references';
  $('#composerDuration').textContent = ((+$('#genFrames').value || 56) / 24).toFixed(1) + 's';
  $('#composerMode').textContent = anchored ? 'Ref2VA continuity' : (refs && engine && engine.ref2va ? 'Ref2VA' : 'T2VA');
  // This select is another view of the project canvas setting, not an
  // independent draft field. Keep it synchronized even while it has focus.
  const aspect=$('#genAspect');if(aspect)aspect.value=canvasAspect(state.canvas);
}

function currentImageModel(){return engine?.image_model||'h3';}
const H3_STILL_NAME='MiniMax H3 Video Stills';
function imageModelCards(){
  return [
    {id:'h3',name:H3_STILL_NAME,type:'Image',detail:'Exports a frame from a short render. Uses the H3 video installation.',available:!!engine?.video_backends?.find(item=>item.id==='h3-metal')?.ready},
    {id:'h3-image',name:'MiniMax H3 Images',type:'Image',detail:'Text to image and image editing · up to 4K',available:!!engine?.h3_image?.ready},
    {id:'qwen-image',name:'Qwen-Image-2.1-Turbo',type:'Image',detail:'Text to image and image editing',available:!!engine?.qwen_image?.ready}
  ];
}

function syncVideoModelCards(){
  const entries=[
    {id:'h3',backend:'h3-metal',name:'Default',type:'Video',detail:'h3.c · Text, image references and opening frames'},
    {id:'h3mlx',backend:'h3mlx',name:'H3MLX',type:'Video',detail:'Text, image references and opening frames'},
    {id:'fastvideo',backend:'fastvideo',name:'FastVideo',type:'Video',detail:'Text and image references · 8 passes · 5–15 seconds'}
  ];
  for(const entry of entries){const ready=(engine&&engine.video_backends||[]).find(item=>item.id===entry.backend);entry.available=ready?!!ready.ready:!!(engine&&engine.h3_bin_ok&&(entry.id==='h3'||entry.backend===engine.h3_backend));const current=MODEL_CATALOG.find(item=>item.id===entry.id);if(current)Object.assign(current,entry);else MODEL_CATALOG.push(entry);}
  const motion={id:'huashu-motion',name:'Huashu Motion',type:'Video',detail:'Motion graphics from a template · titles, lists and explainers',available:!!engine?.huashu_motion?.ready};
  const motionCard=MODEL_CATALOG.find(item=>item.id===motion.id);if(motionCard)Object.assign(motionCard,motion);else MODEL_CATALOG.push(motion);
  selectedModel=motionSelected()?'huashu-motion':(engine&&engine.h3_backend)==='h3-metal'?'h3':engine&&engine.h3_backend||'h3';
  const active=MODEL_CATALOG.find(item=>item.id===selectedModel);
  const model=$('#genType').value==='image'?imageModelCards().find(item=>item.id===currentImageModel()):active;
  $('#modelPickerBtn').textContent='▣ Models · '+(model?.name||'Default');
}
function syncMusicModelCard(){bindMusicComposer();const runtime=musicRuntime(),entry=(typeof MODEL_CATALOG!=='undefined'?MODEL_CATALOG:[]).find(item=>item.id==='music');if(!entry)return;
  entry.available=musicReady();
  const ace=runtime?.model?.includes('ACE');
  $('#musicLora')?.closest('.field')?.toggleAttribute('hidden',!!ace);
  const lora=$('#musicLora');if(lora)lora.disabled=!!ace;
  syncAceComposer(!!ace);
  if($('#musicDurationRow'))$('#musicDurationRow').hidden=!ace;
  entry.name=runtime?.model?.includes('ACE')?'ACE Music V1 Flash':'YuE 2';
  entry.detail=runtime?(runtime.ready?('Song composer · '+(runtime.device||'local runtime')+' · description, lyrics, '+(ace?'tempo, key, time signature, score, seed':'plan, score, seed')):('Not ready · '+(((runtime.missing||[]).join(' · '))||'no runtime selected'))):'Music generation · runtime not detected';
  entry.note=runtime&&!runtime.ready?'Install YuE 2 in Models':'';}
function openModelLibrary(){pendingModelTab='available';setHubView('settings');}
function openModelAddons(){pendingModelTab='addons';setHubView('settings');}
function syncAceComposer(ace){
  const status=engine?.ace_music||{},outdated=ace&&!!status.outdated,filter=$('#musicHissyfilter'),abc=$('#musicAbc'),help=$('#musicAbcHelp'),note=$('#musicAceNote');
  $$('[data-ace-control]').forEach(field=>{field.hidden=!ace;$$('input,select',field).forEach(input=>{input.disabled=outdated;});});
  if(filter)filter.disabled=!status.encoder||outdated;
  if(abc){abc.disabled=outdated;abc.placeholder=ace?'X:1\nM:4/4\nL:1/8\nQ:1/4=100\nK:C\nC2 E2 G2 c2 |':'Paste a complete native YuE two-voice ABC score';}
  if(help)help.textContent=ace?'The song follows this score. It needs a K: line and at least one bar of notes.':"A supplied score replaces YuE's symbolic planning and requires Full or Melody. Use a score exported by YuE and validate edits with its ABC tools.";
  if(!note)return;
  const key=outdated?'outdated':ace&&!status.encoder?'encoder':'';note.hidden=!key;
  if(note.dataset.state===key)return;note.dataset.state=key;note.replaceChildren();if(!key)return;
  const text=document.createElement('small');text.textContent=key==='outdated'?'Update ACE Music to choose tempo, key, time signature or a score. Open Models and select Check for updates.':'The Hissyfilter and editing of imported songs need the ACE Music audio encoder.';
  note.append(text,toolButton(key==='outdated'?'Open Models':'Get the audio encoder',()=>key==='outdated'?setHubView('settings'):openModelAddons()));
}
function fastVideoConflict(){
  if(!engine||engine.h3_backend!=='fastvideo'||$('#genType').value!=='video')return '';
  if(sourceSelection)return 'FastVideo can’t use an opening frame.';
  if(+$('#genFrames').value<120)return 'FastVideo needs at least 5 seconds.';
  return '';
}
function renderModelCapability(){
  const box=$('#modelCapabilityNotice');if(!box)return;
  const message=fastVideoConflict();box.hidden=!message;
  if(!message){box.replaceChildren();return;}
  const text=document.createElement('div');text.textContent=message;box.replaceChildren(text);
  if(!sourceSelection){const duration=document.createElement('button');duration.className='actionLink';duration.textContent='Use 5 seconds';duration.onclick=()=>{$('#genFrames').value=120;updateSecsHint();renderModelCapability();};box.appendChild(duration);}
  const change=document.createElement('button');change.className='actionLink';change.textContent='Switch to H3';
  change.onclick=async()=>{change.disabled=true;try{const management=await api('/api/models/manage');const replacement=(management.installations||[]).find(item=>item.available&&['h3-metal','h3mlx'].includes(item.backend_id));if(!replacement){text.textContent='Install H3 to use this option.';change.textContent='Open settings';change.onclick=()=>setHubView('settings');change.disabled=false;return;}await api('/api/models/select',{method:'POST',body:{kind:'h3_backend',model_id:replacement.backend_id,role:'video_generation'}});await refresh();applyGenerationType();renderModelCapability();}catch(error){text.textContent=error.message;change.disabled=false;}};
  box.appendChild(change);
}

async function selectImageBackend(modelId){
  await api('/api/models/select',{method:'POST',body:{kind:'image_backend',model_id:modelId,role:'image_generation'}});
  if(engine)engine.image_model=modelId;
  applyGenerationType();
  await refresh(true);
}

/* Huashu Motion in Generate → Video (phase 2 Quick path). The choice is kept in
   this browser; picking an H3 model in the same list switches back. */
/* Huashu Motion is a Type of its own ("Motion film"), listed once it is
   installed, and also a row in the video Models list; both select the same mode. */
var motionTemplates=[],motionDrafts={},motionLoading=null,motionOff=new Set(),motionUndo=null;
function syncMotionTypeOption(){
  const select=$('#genType');if(!select)return;
  const ready=!!engine?.huashu_motion?.ready;let option=select.querySelector('option[value="motion"]');
  if(ready&&!option){option=document.createElement('option');option.value='motion';option.textContent='Motion film';select.querySelector('option[value="video"]').after(option);}
  if(!ready&&option){if(select.value==='motion')select.value='video';option.remove();}
}
function setVideoEngine(id){const select=$('#genType');if(!select)return;syncMotionTypeOption();if(id==='huashu-motion'&&select.querySelector('option[value="motion"]'))select.value='motion';else if(!id&&select.value==='motion')select.value='video';}
function motionSelected(){return $('#genType')?.value==='motion'&&!!engine?.huashu_motion?.ready;}
function currentMotionTemplate(){return motionTemplates.find(item=>item.id===$('#motionTemplate')?.value)||motionTemplates[0]||null;}
async function loadMotionTemplates(){
  if(motionTemplates.length)return motionTemplates;
  motionLoading=motionLoading||api('/api/motion/templates').then(result=>{motionTemplates=result.templates||[];renderMotionOptions();return motionTemplates;}).finally(()=>{motionLoading=null;});
  return motionLoading;
}
function saveMotionDrafts(){$$('#motionFields input').forEach(input=>{motionDrafts[input.dataset.motionField]=input.value;});}
function renderMotionOptions(){
  const select=$('#motionTemplate');if(!select)return;
  const keep=select.value||localStorage.getItem('openmagia.motionTemplate')||'kinetic-type';
  select.innerHTML=motionTemplates.map(item=>'<option value="'+esc(item.id)+'">'+esc(item.name)+'</option>').join('');
  if(motionTemplates.some(item=>item.id===keep))select.value=keep;
  const template=currentMotionTemplate();
  $('#motionTemplateInfo').dataset.tooltip=template?template.summary:'';
  $('#motionLengthField').hidden=!template||template.duration==null;
  if(template&&template.duration!=null&&!$('#motionLength').dataset.edited)$('#motionLength').value=Math.round(template.duration);
  // Fields come grouped as the film shows them (a page, a point). Optional groups can be
  // left out; empty fields are written from the prompt when the film is made.
  const groups=[];for(const field of template?template.fields:[]){let group=groups.find(g=>g.name===field.group);if(!group){group={name:field.group,optional:!!field.optional,fields:[]};groups.push(group);}group.fields.push(field);}
  const key=name=>template.id+':'+name;let html='';const removed=[];
  for(const group of groups){
   if(group.optional&&motionOff.has(key(group.name))){removed.push(group);continue;}
   html+='<div class="motionWordGroupHead"><span>'+esc(group.name)+'</span>'+(group.optional?'<button class="inlineRefine" type="button" data-motion-remove="'+esc(group.name)+'">Remove</button>':'')+'</div>';
   html+=group.fields.map(field=>'<div class="field"><label for="motion-'+esc(field.id)+'">'+esc(field.label)+(field.help?' <span class="info" tabindex="0" role="img" aria-label="About '+esc(field.label)+'" data-tooltip="'+esc(field.help)+'">i</span>':'')+'</label><input class="txt" id="motion-'+esc(field.id)+'" data-motion-field="'+esc(template.id+':'+field.id)+'" placeholder="Written from your prompt" value="'+esc(motionDrafts[template.id+':'+field.id]||'')+'"></div>').join('');
  }
  if(removed.length)html+='<div class="motionWordGroupHead">'+removed.map(group=>'<button class="inlineRefine" type="button" data-motion-add="'+esc(group.name)+'">+ Add '+esc(group.name.toLowerCase())+'</button>').join('')+'</div>';
  $('#motionFields').innerHTML=html;
  const write=$('#motionWordsBtn');if(write){write.textContent=motionUndo?.template===template?.id?'Undo':'✦ Write from prompt';write.hidden=!template;}
}
function motionOffFields(template){return template.fields.filter(field=>field.optional&&motionOff.has(template.id+':'+field.group)).map(field=>field.id);}
async function writeMotionWords(){
  const template=currentMotionTemplate(),button=$('#motionWordsBtn');if(!template||!button)return;
  saveMotionDrafts();
  if(motionUndo?.template===template.id){Object.assign(motionDrafts,motionUndo.drafts);motionUndo=null;renderMotionOptions();return;}
  const prompt=$('#genPrompt').value.trim();if(!prompt){toast('Describe the film in the prompt first; the words are written from it.','err');$('#genPrompt').focus();return;}
  const off=motionOffFields(template),fields={};for(const field of template.fields){const value=(motionDrafts[template.id+':'+field.id]||'').trim();if(value&&!off.includes(field.id))fields[field.id]=value;}
  button.disabled=true;button.textContent='Writing…';
  try{
   const result=await api('/api/motion/words',{method:'POST',body:{template:template.id,prompt,fields,off}});
   const before={};for(const field of template.fields)before[template.id+':'+field.id]=motionDrafts[template.id+':'+field.id]||'';
   for(const field of template.fields)if(!fields[field.id]&&!off.includes(field.id))motionDrafts[template.id+':'+field.id]=result.values[field.id]||'';
   motionUndo={template:template.id,drafts:before};
   if(!result.used_model)toast('The text model is not available, so the prompt was split into the fields. Edit them as you like.','ok',5000);
  }catch(error){toast(error.message,'err');}
  finally{button.disabled=false;renderMotionOptions();}
}
function bindMotionOptions(){
  const select=$('#motionTemplate');if(!select||select.dataset.bound)return;select.dataset.bound='1';
  select.addEventListener('change',()=>{saveMotionDrafts();localStorage.setItem('openmagia.motionTemplate',select.value);$('#motionLength').dataset.edited='';renderMotionOptions();});
  $('#motionLength').addEventListener('input',()=>{$('#motionLength').dataset.edited='1';});
  $('#motionFields').addEventListener('input',()=>{saveMotionDrafts();if(motionUndo){motionUndo=null;$('#motionWordsBtn').textContent='✦ Write from prompt';}});
  $('#motionFields').addEventListener('click',event=>{const button=event.target.closest('[data-motion-remove],[data-motion-add]');const template=currentMotionTemplate();if(!button||!template)return;saveMotionDrafts();const name=template.id+':'+(button.dataset.motionRemove||button.dataset.motionAdd);if(button.dataset.motionRemove)motionOff.add(name);else motionOff.delete(name);renderMotionOptions();});
  $('#motionWordsBtn')?.addEventListener('click',writeMotionWords);
}
function applyMotionMode(on){
  const generate=$('#generate');if(!generate)return;
  generate.classList.toggle('motionMode',on);
  for(const element of [$('.composerContext',generate),$('.composerMeta',generate),$('#promptSkillBtn'),$('#guideBtn'),$('#activePromptSkills'),$('#sharedStyleDetails'),$('#videoGenerationControls > .generationOptions:not(#motionOptions)')])if(element)element.hidden=on;
  $('#motionOptions').hidden=!on;
  if(!on)return;
  if(activePromptSkill){activePromptSkill=null;renderActivePromptSkill();}
  $('#genPrompt').placeholder='Describe the film: what it is about and the words it should show…';
  bindMotionOptions();
  if(motionTemplates.length)renderMotionOptions();else loadMotionTemplates().catch(error=>toast(error.message,'err'));
}
async function generateMotion(){
  if(generationSubmitting)return;
  const template=currentMotionTemplate();
  if(!template){toast('Huashu Motion templates are still loading','err');return;}
  saveMotionDrafts();
  const off=motionOffFields(template),fields={};for(const field of template.fields){const value=(motionDrafts[template.id+':'+field.id]||'').trim();if(value&&!off.includes(field.id))fields[field.id]=value;}
  const prompt=$('#genPrompt').value.trim();
  if(!prompt&&!Object.keys(fields).length){toast('Describe the film or type its words first','err');return;}
  generationSubmitting=true;const button=$('#genBtn');button.disabled=true;button.setAttribute('aria-busy','true');applyGenerationType();
  let accepted=false;
  try{
    // Templates are drawn at their own size. An empty project takes the film's shape,
    // as H3 scenes set the canvas; a timeline with clips keeps its canvas.
    const filmAspect=canvasAspect({width:template.width,height:template.height});
    const empty=!(state.tracks||[]).some(track=>(track.clips||[]).length);
    if(filmAspect!==canvasAspect(state.canvas)){
      if(empty)await api('/api/project',{method:'POST',body:{canvas:aspectCanvas(filmAspect)}});
      else toast('This template makes a '+filmAspect+' film; your project canvas stays '+canvasAspect(state.canvas)+'.','ok');
    }
    const scene=await api('/api/scenes',{method:'POST',body:{video_model:'huashu-motion',prompt,motion:{template:template.id,fields,off,duration:$('#motionLengthField').hidden?null:+$('#motionLength').value||template.duration}}});
    await api('/api/scenes/'+scene.id+'/generate',{method:'POST'});
    accepted=true;toast('Motion film queued','ok');
    $('#genPrompt').value='';for(const field of template.fields)motionDrafts[template.id+':'+field.id]='';motionUndo=null;renderMotionOptions();
    await refresh();
  }catch(error){toast(error.message,'err');}
  finally{generationSubmitting=false;button.removeAttribute('aria-busy');applyGenerationType();if(accepted)button.focus({preventScroll:true});}
}

function applyGenerationType() {
  syncVideoModelCards();
  syncMusicModelCard();
  const select=$('#genType'),controls=$('#videoGenerationControls'),notice=$('#generationTypeNotice'),button=$('#genBtn');
  if(!select||!controls||!notice||!button)return;
  syncMotionTypeOption();
  const type=select.value||'video';
  button.closest('.generateFooter').hidden=type==='storyboard';
  if(!select.value)select.value='video';
  const isVideo=type==='video'||type==='motion',isImage=type==='image',isStoryboard=type==='storyboard',isMusic=type==='music',isSpeech=type==='speech',speechOk=isSpeech&&!!engine?.speech?.ready,isAvatar=type==='avatar',avatarOk=isAvatar&&!!engine?.avatar?.ready;
  notice.classList.toggle('storyboardLauncher',isStoryboard);
  const dedicatedImage=isImage&&currentImageModel()!=='h3';
  const h3Image=isImage&&currentImageModel()==='h3-image';
  const fastvideo=isVideo&&engine&&engine.h3_backend==='fastvideo';
  ['genQuality','genSteps'].forEach(id=>{$('#'+id).closest('.field').hidden=dedicatedImage||fastvideo;});
  $('#genFrames').min=fastvideo?'120':'8';
  if(fastvideo)$('#genSteps').value=8;
  renderModelCapability();
  const keepResolution=$('#genResolution').value;
  $('#genResolution').innerHTML=h3Image?'<option value="native">1K</option><option value="2k">2K</option><option value="4k">4K</option><option value="preview">512 px · Preview</option>':dedicatedImage?'<option value="native">1024 px</option><option value="preview">512 px · Preview</option>':'<option value="native">Native 768p</option><option value="preview">Preview</option>';
  if([...$('#genResolution').options].some(option=>option.value===keepResolution))$('#genResolution').value=keepResolution;

  const musicBox=$('#musicGenerationControls');const musicOk=isMusic&&musicReady();
  controls.hidden=!(isVideo||isImage);if(musicBox)musicBox.hidden=!isMusic;$('#speechGenerationControls').hidden=!isSpeech;$('#avatarGenerationControls').hidden=!isAvatar;
  notice.hidden=isVideo||isImage||(isMusic&&musicOk)||speechOk||avatarOk;button.disabled=!(isVideo||isImage||isMusic||isSpeech||isAvatar)||isAvatar&&!avatarOk||isMusic&&!musicOk||isSpeech&&!speechOk||generationSubmitting;
  $('#generate').classList.toggle('imageMode',isImage);$('#generate').classList.toggle('musicMode',isMusic);
  const motion=isVideo&&motionSelected();
  button.querySelector('span').textContent=generationSubmitting?'Generating…':(isMusic?'Generate song':isSpeech?'Generate speech':isAvatar?'Generate avatar':isImage?'Generate image':motion?'Make motion film':isVideo?'Generate scene':'Generation unavailable');
  $('#genPrompt').placeholder=isImage?'Describe one finished image: subject, composition, environment, lighting, materials, and exact text…':'Describe the scene, action, camera, dialogue or visible text…';
  applyMotionMode(motion);if(motion)$('#modelCapabilityNotice').hidden=true;
  if(isImage){notice.innerHTML='';sourceSelection=null;renderSourceContext();}
  else if(isStoryboard){notice.innerHTML='<button id="openStoryboardBtn" class="btn primary" type="button">Open storyboard full screen</button>';$('#openStoryboardBtn').addEventListener('click',openStoryboard);}
  else if(isMusic){notice.innerHTML=musicNoticeMarkup();const jump=$('#musicGoSettings');if(jump)jump.addEventListener('click',()=>setHubView('settings'));bindMusicComposer();compileMusicPreview(true);}
  else if(isSpeech){if(!speechOk){notice.innerHTML='<strong>No speech model ready</strong><span>Install VoxCPM2 or Qwen3-TTS to generate speech. <button id="speechGoSettings" class="btn primary" type="button">Open Models</button></span>';$('#speechGoSettings').addEventListener('click',openSpeechModels);}syncSpeechComposer();}
  else if(isAvatar){if(!avatarOk){notice.innerHTML='<strong>No avatar model ready</strong><span>Install LongCat Avatar to make a portrait speak. <button id="avatarGoSettings" class="btn primary" type="button">Open Models</button></span>';$('#avatarGoSettings').addEventListener('click',openSpeechModels);}syncAvatarComposer();}
}

/* Music composer. The fields here mirror the request schema and nothing else: style
   description, lyrics, planning mode, optional ABC score, seed. Length, tempo, key and
   time signature show only for ACE Music, because YuE 2 has no argument for them - the compile sheet says where anything written for them actually goes. */
let musicSkillId='',musicSkillCustomization='',musicCompileTimer=null,musicCompileFingerprint='',musicCompileRequest=0,musicBound=false,musicLoras=[];
function musicRuntime(){return (engine&&engine.music)||null;}
function musicReady(){const runtime=musicRuntime();return !!(runtime&&runtime.ready);}
async function refreshMusicLoras(selected){if(musicRuntime()?.model?.includes('ACE'))return;const select=$('#musicLora');if(!select)return;const keep=selected!==undefined?selected:select.value;
  try{const management=await api('/api/models/manage');musicLoras=(management.loras||[]).filter(item=>item.backend_id==='yue2');select.innerHTML='<option value="">None · Base YuE 2</option>'+musicLoras.map(item=>'<option value="'+esc(item.id)+'">'+esc(item.name)+'</option>').join('');select.value=musicLoras.some(item=>item.id===keep)?keep:'';}
  catch(error){select.innerHTML='<option value="">None · Base YuE 2</option>';}}
function syncMusicPlanAvailability(){
  const ace=musicRuntime()?.model?.includes('ACE');
  const options=$('#musicPlan');
  if(options){
    const key=ace?'ace':'yue';
    if(options.dataset.backend!==key){
      options.innerHTML=ace?'<option value="off">Direct to audio</option><option value="full">Generate score first</option>':'<option value="full">Full plan · score first</option><option value="melody">Melody only</option><option value="off">Off · straight to audio</option>';
      options.dataset.backend=key;
    }
  }
  if(ace)return;
  const plan=$('#musicPlan'),vocal=$('#musicVocal');if(!plan||!vocal)return;
  const instrumental=vocal.value==='instrumental',hasScore=!!(($('#musicAbc')||{}).value||'').trim();
  if(instrumental&&!hasScore)plan.value='off';else if(instrumental&&hasScore&&plan.value==='off')plan.value='full';}
function aceControlParams(){
  if(!musicRuntime()?.model?.includes('ACE')||engine?.ace_music?.outdated)return {};
  const out={};
  for(const [name,id] of [['bpm','musicBpm'],['keyscale','musicKey'],['timesignature','musicTime'],['hissyfilter','musicHissyfilter']]){const input=$('#'+id);if(input&&!input.disabled&&input.value!=='')out[name]=input.type==='number'?Number(input.value):input.value;}
  return out;
}
function musicComposerParams(){const plan=$('#musicPlan'),vocal=$('#musicVocal');
  return {...aceControlParams(),duration_seconds:musicRuntime()?.model?.includes('ACE')?(Number($('#musicDuration')?.value)||30):undefined,music_model:musicRuntime()?.model?.includes('ACE')?'ace-music':'yue2',plan_mode:plan?plan.value:'full',lyrics:$('#musicLyrics')?$('#musicLyrics').value:'',
    abc:$('#musicAbc')&&!$('#musicAbc').disabled?$('#musicAbc').value:'',instrumental:!!(vocal&&vocal.value==='instrumental'),
    seed:Number($('#musicSeed')?$('#musicSeed').value:0)||0,lora_id:musicRuntime()?.model?.includes('ACE')?'':($('#musicLora')?$('#musicLora').value:'')};}
function resetMusicComposer(){musicDraftContext=null;if($('#musicPrompt'))$('#musicPrompt').value='';if($('#musicLyrics'))$('#musicLyrics').value='';
  for(const id of ['musicAbc','musicBpm','musicKey','musicTime'])if($('#'+id))$('#'+id).value='';if($('#musicHissyfilter'))$('#musicHissyfilter').value=0;if($('#musicPlan'))$('#musicPlan').value='full';if($('#musicVocal'))$('#musicVocal').value='lead';if($('#musicLora'))$('#musicLora').value='';
  if($('#musicSeed'))$('#musicSeed').value=Math.floor(Math.random()*1e9);musicSkillId='';musicSkillCustomization='';musicCompileFingerprint='';musicCompileRequest++;
  if(musicCompileTimer)clearTimeout(musicCompileTimer);if($('#musicCompile'))$('#musicCompile').innerHTML='';
  if($('#musicLyricsRefineBtn'))$('#musicLyricsRefineBtn').textContent='✦ Write with model';renderMusicSkills();syncMusicPlanAvailability();}
function closeMusicLyricsSheet(){const sheet=$('#musicLyricsSheet');sheet.classList.remove('on');sheet.setAttribute('aria-hidden','true');}
async function openMusicLyricsSheet(){const params=musicComposerParams();if(params.instrumental){toast('No lead vocal is selected, so there are no words to write. Switch Voice to "Lead vocal" to add lyrics.','warn');return;}if(!engine||!engine.formatter){toast('Install Prompt refinement in Models to write or refine lyrics.','warn');setHubView('settings');return;}const idea=$('#musicPrompt').value.trim(),lyrics=$('#musicLyrics').value.trim();if(!idea&&!lyrics){toast('Describe the song first','err');return;}
  const button=$('#musicLyricsRefineBtn');button.disabled=true;button.textContent=lyrics?'Refining…':'Writing…';
  try{const out=await api('/api/music/refine',{method:'POST',body:{action:'lyrics',prompt:idea,lyrics,duration_seconds:params.duration_seconds,prompt_skill_id:musicSkillId,skill_customization:musicSkillCustomization}});if(out.duration_seconds&&musicRuntime()?.model?.includes('ACE'))$('#musicDuration').value=out.duration_seconds;$('#musicLyricsDraft').value=out.lyrics;$('#musicLyricsTitle').textContent=lyrics?'Review refined lyrics':'Review lyric draft';const sheet=$('#musicLyricsSheet');sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');$('#musicLyricsDraft').focus();}
  catch(error){toast(error.message,'err');}finally{button.disabled=false;button.textContent=lyrics?'✦ Refine lyrics':'✦ Write with model';}}
function musicSkills(){return [{id:'',name:'No skill',description:'Use the description and lyrics as written'},...SKILL_CATALOG.filter(item=>item.type==='music')];}
function renderMusicSkills(){const box=$('#activeMusicSkill');if(!box)return;box.innerHTML='';const item=musicSkills().find(skill=>skill.id===musicSkillId);if(!item||!item.id)return;
  box.innerHTML='<div class="activeMusicSkillHead"><span><b>'+esc(item.name)+'</b><small>'+esc(item.source_label||'OpenMagia workflow')+'</small></span><button type="button" aria-label="Remove '+esc(item.name)+'">×</button></div><p>'+esc(item.description)+'</p><label>Adapt this workflow for this song<textarea class="txt" id="musicSkillCustomization" rows="2" placeholder="Optional: what should this workflow emphasize?">'+esc(musicSkillCustomization)+'</textarea></label>';
  $('button',box).addEventListener('click',()=>{musicSkillId='';musicSkillCustomization='';renderMusicSkills();compileMusicPreview(true);});
  $('#musicSkillCustomization').addEventListener('input',event=>{musicSkillCustomization=event.target.value;compileMusicPreview(false);});}
function musicNoticeMarkup(){const runtime=musicRuntime();
  if(!runtime)return '<strong>Music runtime state unavailable</strong><span>Reload OpenMagia, or open Models and check again.</span>';
  if(runtime.ready)return '<strong>YuE 2 · '+(runtime.device?esc(runtime.device):'this machine')+'</strong><span>A song renders in one pass and lands on the audio track when it finishes. Stopping early keeps nothing: YuE 2 decodes audio only at the end.</span>';
  const missing=(runtime.missing||[]).map(esc).join(' · ');
  return '<strong>No music runtime ready</strong><span>'+(missing||'YuE 2 is not reachable.')+
    (runtime.local&&runtime.local.installed?'':' Install the runtime first: 7.3 GB model + 0.53 GB VAE, Apache 2.0.')+
    ' <button id="musicGoSettings" class="btn primary" type="button">Open Models</button></span>';}
async function compileMusicPreview(force){const box=$('#musicCompile');if(!box||($('#genType')||{}).value!=='music')return;
  const prompt=($('#musicPrompt')||{}).value||'',params=musicComposerParams();
  const fingerprint=JSON.stringify({prompt,params,skill:musicSkillId,skill_customization:musicSkillCustomization});
  if(fingerprint===musicCompileFingerprint)return;
  if(!prompt.trim()&&!String(params.lyrics).trim()){musicCompileFingerprint=fingerprint;box.innerHTML='';return;}
  const run=async()=>{const request=++musicCompileRequest;musicCompileFingerprint=fingerprint;
    try{await api('/api/music/preview',{method:'POST',body:{prompt,params,prompt_skill_id:musicSkillId,skill_customization:musicSkillCustomization}});
      if(request!==musicCompileRequest)return;
      box.innerHTML='';musicCompileFingerprint=fingerprint;}
    catch(error){if(request===musicCompileRequest){box.innerHTML='';musicCompileFingerprint=fingerprint;}}};
  if(musicCompileTimer)clearTimeout(musicCompileTimer);
  if(force){run();return;} musicCompileTimer=setTimeout(run,650);}
function bindMusicComposer(){syncMusicPlanAvailability();refreshMusicLoras();if(musicBound)return;musicBound=true;
  ['#musicPrompt','#musicLyrics','#musicAbc','#musicPlan','#musicVocal','#musicSeed','#musicLora','#musicDuration','#musicBpm','#musicKey','#musicTime','#musicHissyfilter'].forEach(sel=>{const el=$(sel);if(el)el.addEventListener('input',()=>{if(sel==='#musicPrompt'&&musicRuntime()?.model?.includes('ACE')){
    const match=el.value.match(/\b(\d+(?:[.,]\d+)?)\s*(minutos?|minutes?|mins?|segundos?|seconds?|secs?)\b/i);
    if(match)$('#musicDuration').value=Math.max(1,Math.min(600,Number(match[1].replace(',','.'))*(match[2].toLowerCase().startsWith('min')?60:1)));
  }
  if(sel==='#musicLyrics')$('#musicLyricsRefineBtn').textContent=el.value.trim()?'✦ Refine lyrics':'✦ Write with model';if(sel==='#musicVocal'||sel==='#musicAbc')syncMusicPlanAvailability();compileMusicPreview(false);});});
  const add=$('#musicLoraAdd'),file=$('#musicLoraFile');if(add&&file)add.addEventListener('click',()=>{const source=prompt('Paste a Hugging Face adapter link or repository ID. Leave blank to choose a local .zip.','');if(source===null)return;if(!source.trim()){file.click();return;}add.disabled=true;api('/api/models/loras/import',{method:'POST',body:{source:source.trim()}}).then(item=>{refreshMusicLoras(item.id);toast('Adapter installed and selected','ok');}).catch(error=>toast(error.message,'err')).finally(()=>{add.disabled=false;});});
  if(file)file.addEventListener('change',async()=>{const chosen=file.files&&file.files[0];file.value='';if(!chosen)return;add.disabled=true;try{const item=await api('/api/models/loras/import',{method:'POST',raw:chosen,headers:{'Content-Type':'application/zip','X-File-Name':encodeURIComponent(chosen.name)}});await refreshMusicLoras(item.id);toast('Adapter installed and selected','ok');}catch(error){toast(error.message,'err');}finally{add.disabled=false;}});
  const random=$('#musicRandom');if(random)random.addEventListener('click',()=>{$('#musicSeed').value=Math.floor(Math.random()*1e9);compileMusicPreview(true);});
  const refine=$('#musicRefineBtn');if(refine)refine.addEventListener('click',async()=>{if(!engine||!engine.formatter){toast('Install Prompt refinement in Models to use Refine.','warn');setHubView('settings');return;}refine.disabled=true;refine.textContent='Refining…';try{const params=musicComposerParams();const instrumental=!!params.instrumental;const original=$('#musicPrompt').value;const out=await api('/api/music/refine',{method:'POST',body:{prompt:original,lyrics:params.lyrics,prompt_skill_id:musicSkillId,skill_customization:musicSkillCustomization,instrumental:instrumental,duration_seconds:params.duration_seconds}});if(out.duration_seconds&&musicRuntime()?.model?.includes('ACE'))$('#musicDuration').value=out.duration_seconds;const refined=String(out.style||'').trim();const changed=!!refined&&refined!==original.trim();
  if(changed){
    $('#musicPrompt').value=refined;
    $('#musicPrompt').dispatchEvent(new Event('input',{bubbles:true}));
    toast('Prompt refined','ok');
  }else toast('No prompt changes. Try adding more detail.','warn');
  compileMusicPreview(true);}catch(error){toast(error.message,'err');}finally{refine.disabled=false;refine.textContent='✦ Refine';}});
  const skills=$('#musicSkillBtn');if(skills)skills.addEventListener('click',()=>openComposerPicker('music-skills'));
  $('#musicLyricsRefineBtn').addEventListener('click',event=>{event.preventDefault();openMusicLyricsSheet();});
  $('#musicLyricsScrim').addEventListener('click',closeMusicLyricsSheet);$('#musicLyricsClose').addEventListener('click',closeMusicLyricsSheet);$('#musicLyricsCancel').addEventListener('click',closeMusicLyricsSheet);
  $('#musicLyricsApply').addEventListener('click',()=>{$('#musicLyrics').value=$('#musicLyricsDraft').value;closeMusicLyricsSheet();$('#musicLyricsRefineBtn').textContent='✦ Refine lyrics';compileMusicPreview(true);toast('Lyrics updated','ok');});
  const clear=$('#musicClearBtn');if(clear)clear.addEventListener('click',()=>{const box=$('#musicLyrics');if(box.value&&!confirm('Clear the lyrics in this composer?'))return;if(box){box.value='';compileMusicPreview(true);}});
  renderMusicSkills();}
async function generateMusic(){
  if(generationSubmitting)return;
  const idea=$('#musicPrompt').value.trim(),lyrics=($('#musicLyrics')||{}).value||'';
  if(!idea&&!lyrics.trim()){toast('Describe the song or write lyrics first','err');return;}
  generationSubmitting=true;const button=$('#genBtn');button.disabled=true;button.setAttribute('aria-busy','true');
  try{const title=await api('/api/music/refine',{method:'POST',body:{action:'title',prompt:idea,lyrics,prompt_skill_id:musicSkillId}});
    await api('/api/music/preview',{method:'POST',body:{prompt:idea,params:musicComposerParams(),prompt_skill_id:musicSkillId,skill_customization:musicSkillCustomization}});
    const songTitle=String(title&&title.title||'').trim();// A real title needs a letter; reject junk like '...' so the server derives a fallback name.
    const usableTitle=/[^\W\d_]/i.test(songTitle)?songTitle:undefined;
    const scene=await api('/api/scenes',{method:'POST',body:{name:usableTitle,generation_type:'music',prompt:idea,prompt_skill_id:musicSkillId,skill_customization:musicSkillCustomization,params:musicComposerParams(),music_context:musicDraftContext}});
    await api('/api/scenes/'+scene.id+'/generate',{method:'POST',body:{}});
    resetMusicComposer();toast('Song queued · '+scene.name,'ok');await refresh(true);
  }catch(error){toast(error.message,'err');}
  finally{generationSubmitting=false;if(button){button.removeAttribute('aria-busy');applyGenerationType();}}
}

/* Speech composer. Both models share one set of fields. A setting the active model
   cannot use stays filled in, so switching models never loses it. */
// speechVoice is the attached recording; without one the voice comes from its description.
let speechBound=false,speechVoice={id:'',allowed:false};
function speechModels(){return engine?.speech?.models||[];}
function speechModelName(id){return speechModels().find(item=>item.id===id)?.name||id||'';}
function speechModelCards(){const detail={voxcpm2:'Voice cloning, new voices and directed emotion · 30 languages','qwen3-tts':'Voice cloning and new voices · 10 languages'};return speechModels().map(item=>({id:item.id,name:item.name,type:'Speech',detail:detail[item.id]||'',available:item.ready}));}
function openSpeechModels(){openModelLibrary();}
async function selectSpeechModel(id){await api('/api/models/select',{method:'POST',body:{kind:'speech_backend',model_id:id,role:'speech_generation'}});await refresh(true);applyGenerationType();}
function speechRecordings(){return (state?.media||[]).filter(m=>(!m.status||m.status==='ready')&&(m.kind==='audio'||m.kind==='video'&&m.hasAudio));}
function speechTranscriptOf(m){return (m?.transcript?.words||[]).filter(word=>word.end<=30).map(word=>String(word.word).trim()).join(' ').slice(0,1000);}
function setSpeechRecording(id,transcript,allowed){
  speechVoice={id:mediaById(id)?id:'',allowed:!!allowed};
  $('#speechTranscript').value=speechVoice.id?transcript||speechTranscriptOf(mediaById(id)):'';syncSpeechComposer();
}
function syncSpeechComposer(){
  bindSpeechComposer();
  const media=mediaById(speechVoice.id),recording=!!media,vox=engine?.speech?.active!=='qwen3-tts';
  if(!media)speechVoice={id:'',allowed:false};
  const wrap=$('#speechVoiceChip');wrap.innerHTML='';
  if(media){const chip=document.createElement('button');chip.type='button';chip.className='referenceChip';chip.title='Remove voice recording';chip.innerHTML='<i class="audioReferenceIcon">♫</i><span>'+esc(media.name)+'</span><b>×</b>';chip.addEventListener('click',()=>setSpeechRecording('','',false));wrap.appendChild(chip);}
  $('#speechRecordingBtn').textContent=recording?'＋ Change voice recording':'＋ Add voice recording';
  $('#speechTranscriptRow').hidden=!recording;$('#speechDescriptionRow').hidden=recording;$('#speechGuidanceRow').hidden=$('#speechStepsRow').hidden=!vox;
  const unused=recording&&!vox;$('#speechDelivery').disabled=unused;$('#speechDeliveryNote').hidden=!unused;
  $('#speechDeliveryNote').textContent='The active model follows the tone of the recording instead. Your text is kept.';
  const long=media&&media.duration>30;$('#speechTranscript').disabled=!!long;
  $('#speechTranscriptNote').textContent=long?'Only the first 30 seconds are used, with the words from Transcribe.':vox&&$('#speechDelivery').value.trim()?'Delivery is used instead of these words. Clear Delivery for the closest match.':'Adding the exact words gives a closer match.';
}
function openSpeechRecordingSheet(){
  const st={selected:speechVoice.id,allowed:speechVoice.allowed,q:'',browserFolder:''};
  composerSheetTemplate({id:'speechRecording',mode:'source',title:'Add voice recording',subtitle:'One person speaking clearly, without music. 5 to 30 seconds works best; the first 30 seconds are used.',state:()=>st,
    gallery:{folderAware:true,columns:3,heading:()=>'Recordings',small:s=>s.selected?'1 selected':'Choose one',items:speechRecordings,matches:(m,q)=>(m.name||'').toLowerCase().includes(q),searchPlaceholder:'Search recordings and folders',wrapId:'speechRecordingGridWrap',queryKey:'q',
      gridHtml:(m,s)=>mediaCardHtml(m,{picked:s.selected===m.id,tag:s.selected===m.id?'Selected':m.kind==='audio'?'Audio':'Video',sub:fmtDur(m.duration)}),emptyText:(s,has)=>has?'No recordings match your search.':'Upload a recording to clone its voice.',
      bindGrid:(box,s,ctl)=>$$('[data-media-card]',box).forEach(card=>card.addEventListener('click',()=>{if(s.selected!==card.dataset.mediaCard)s.allowed=false;s.selected=card.dataset.mediaCard;ctl.redraw();}))},
    middleHtml:s=>'<input id="speechRecordingFile" type="file" accept="audio/*,video/*" hidden><button class="btn ghost characterUpload" id="speechRecordingUpload">＋ Upload a recording</button><label class="continuityOption"><input id="speechPermission" type="checkbox" '+(s.allowed?'checked':'')+'><span><b>This is my voice, or I have permission to use it</b></span></label>',
    bindMiddle:(box,s,ctl)=>{$('#speechPermission').addEventListener('change',event=>{s.allowed=event.target.checked;});$('#speechRecordingUpload').addEventListener('click',()=>$('#speechRecordingFile').click());
      $('#speechRecordingFile').addEventListener('change',async event=>{const file=event.target.files[0];if(!file)return;
        try{const m=await api('/api/upload',{method:'POST',raw:file,headers:{'X-File-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'}});await refresh();if(speechRecordings().some(item=>item.id===m.id)){s.selected=m.id;s.allowed=false;}else toast('Choose a file that has sound','err');ctl.redraw();}
        catch(error){toast(error.message,'err');}});},
    actionsHtml:()=>'<div class="sheetActions"><button class="btn ghost" id="speechRecordingCancel">Cancel</button><button class="btn primary" id="speechRecordingApply">Use this voice</button></div>',
    bindActions:(box,s,ctl)=>{$('#speechRecordingCancel').addEventListener('click',ctl.close);$('#speechRecordingApply').addEventListener('click',()=>{
      if(!s.selected){toast('Choose a recording first','err');return;}if(!s.allowed){toast('Confirm that you can use this voice','err');$('#speechPermission').focus();return;}
      setSpeechRecording(s.selected,s.selected===speechVoice.id?$('#speechTranscript').value:'',true);ctl.close();});}
  });
}
function bindSpeechComposer(){
  if(speechBound)return;speechBound=true;
  $('#speechDelivery').addEventListener('input',syncSpeechComposer);
  $('#speechModelBtn').addEventListener('click',()=>openComposerPicker('models'));
  $('#speechRecordingBtn').addEventListener('click',openSpeechRecordingSheet);
  $('#speechTranscribe').addEventListener('click',async()=>{const id=speechVoice.id,project=state.slug,button=$('#speechTranscribe');if(!id)return;button.disabled=true;
    try{if(!(await editorTool('speech-status')).installed){toast('Install local speech recognition from a clip’s Subtitles panel first','warn');return;}
      await watchEditorJob(await editorTool('transcribe',{media_id:id}),$('#speechTranscriptRow'));
      if(state.slug!==project)return;await refresh(true);if(speechVoice.id===id){$('#speechTranscript').value=speechTranscriptOf(mediaById(id));toast('Check the words against the recording','ok');}}
    catch(error){toast(error.message,'err');}finally{button.disabled=false;}});
}
function speechParams(){return {speech_model:engine.speech.active,voice:speechVoice.id?'recording':'description',voice_description:$('#speechDescription').value.trim(),voice_media_id:speechVoice.id,reference_text:$('#speechTranscript').value.trim(),delivery:$('#speechDelivery').value.trim(),voice_permission:speechVoice.allowed,guidance:+$('#speechGuidance').value||2,steps:+$('#speechSteps').value||10,seed:Number($('#speechSeed').value)||0};}
function fillSpeechComposer(script,p){
  $('#speechScript').value=script||'';$('#speechDescription').value=p.voice_description||'';
  $('#speechDelivery').value=p.delivery||'';$('#speechGuidance').value=p.guidance??2;$('#speechSteps').value=p.steps??20;$('#speechSeed').value=p.seed??42;
  setSpeechRecording(p.voice==='description'?'':p.voice_media_id||'',p.reference_text,p.voice_permission);
}
async function runSpeechWithOtherModel(generation,other,button){
  if(!other.ready){toast('Install '+other.name+' in Models to compare','warn');openSpeechModels();return;}
  button.disabled=true;
  try{
    const params=generation.params;await selectSpeechModel(other.id);
    setHubView('editor');setInspectorTab('generate');$('#genType').value='speech';applyGenerationType();fillSpeechComposer(generation.prompt,params);
    if(params.voice!=='description'&&!speechVoice.id)toast('The original recording is no longer in Media. Choose another one.','warn');
    else toast(other.name+' is active with the same settings. Review and generate.','ok');
    $('#genBtn').focus();
  }finally{button.disabled=false;}
}
/* Avatar composer. A portrait and a voice are attached like references. */
let avatarBound=false,avatarPortrait={id:'',allowed:false},avatarVoice='';
function avatarModelCards(){const model=engine?.avatar;return model?[{id:model.id,name:model.name,type:'Avatar',detail:'A portrait speaks your audio with matching lips',available:model.ready}]:[];}
function avatarPortraits(){return (state?.media||[]).filter(m=>m.kind==='image'&&(!m.status||m.status==='ready'));}
function composerMediaChip(wrap,media,title,remove){
  wrap.innerHTML='';if(!media)return;
  const chip=document.createElement('button');chip.type='button';chip.className='referenceChip';chip.title=title;
  chip.innerHTML=(media.kind==='image'?'<img src="'+esc(mediaUrl(media))+'" alt="">':'<i class="audioReferenceIcon">♫</i>')+'<span>'+esc(media.name)+'</span><b>×</b>';
  chip.addEventListener('click',remove);wrap.appendChild(chip);
}
function syncAvatarComposer(){
  if(!avatarBound){avatarBound=true;
    $('#avatarPortraitBtn').addEventListener('click',()=>openAvatarSheet('portrait'));$('#avatarVoiceBtn').addEventListener('click',()=>openAvatarSheet('voice'));
    $('#avatarModelBtn').addEventListener('click',()=>openComposerPicker('models'));}
  const portrait=mediaById(avatarPortrait.id),voice=mediaById(avatarVoice);
  if(!portrait)avatarPortrait={id:'',allowed:false};if(!voice)avatarVoice='';
  composerMediaChip($('#avatarPortraitChip'),portrait,'Remove portrait',()=>{avatarPortrait={id:'',allowed:false};syncAvatarComposer();});
  composerMediaChip($('#avatarVoiceChip'),voice,'Remove speech',()=>{avatarVoice='';syncAvatarComposer();});
  $('#avatarPortraitBtn').textContent=portrait?'＋ Change portrait':'＋ Add portrait';$('#avatarVoiceBtn').textContent=voice?'＋ Change speech':'＋ Add speech';
}
function openAvatarSheet(kind){
  const portrait=kind==='portrait',items=portrait?avatarPortraits:speechRecordings,noun=portrait?'portrait':'speech';
  const st={selected:portrait?avatarPortrait.id:avatarVoice,allowed:avatarPortrait.allowed,q:'',browserFolder:''};
  composerSheetTemplate({id:'avatarSource',mode:'source',title:portrait?'Add portrait':'Add speech',state:()=>st,
    subtitle:portrait?'One person or character facing the camera, with the whole face visible.':'A take from Speech or any recording, up to 2 minutes. It is spoken word for word.',
    gallery:{folderAware:true,columns:3,heading:()=>portrait?'Images':'Speech and recordings',small:s=>s.selected?'1 selected':'Choose one',items,matches:(m,q)=>(m.name||'').toLowerCase().includes(q),searchPlaceholder:portrait?'Search images and folders':'Search recordings and folders',wrapId:'avatarSourceGridWrap',queryKey:'q',
      gridHtml:(m,s)=>mediaCardHtml(m,{picked:s.selected===m.id,tag:s.selected===m.id?'Selected':m.kind.charAt(0).toUpperCase()+m.kind.slice(1),sub:portrait?m.folder||'Media':fmtDur(m.duration)}),emptyText:(s,has)=>has?'Nothing matches your search.':portrait?'Generate or upload a portrait first.':'Generate speech or upload a recording first.',
      bindGrid:(box,s,ctl)=>$$('[data-media-card]',box).forEach(card=>card.addEventListener('click',()=>{if(s.selected!==card.dataset.mediaCard)s.allowed=false;s.selected=card.dataset.mediaCard;ctl.redraw();}))},
    middleHtml:s=>'<input id="avatarSourceFile" type="file" accept="'+(portrait?'image/*':'audio/*,video/*')+'" hidden><button class="btn ghost characterUpload" id="avatarSourceUpload">＋ Upload '+(portrait?'an image':'a recording')+'</button>'+(portrait?'<label class="continuityOption"><input id="avatarPermission" type="checkbox" '+(s.allowed?'checked':'')+'><span><b>This is me or an original character, or I have permission to use this likeness</b></span></label>':''),
    bindMiddle:(box,s,ctl)=>{const permission=$('#avatarPermission');if(permission)permission.addEventListener('change',event=>{s.allowed=event.target.checked;});$('#avatarSourceUpload').addEventListener('click',()=>$('#avatarSourceFile').click());
      $('#avatarSourceFile').addEventListener('change',async event=>{const file=event.target.files[0];if(!file)return;
        try{const m=await api('/api/upload',{method:'POST',raw:file,headers:{'X-File-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'}});await refresh();if(items().some(item=>item.id===m.id)){s.selected=m.id;s.allowed=false;}else toast(portrait?'Choose an image file':'Choose a file that has sound','err');ctl.redraw();}
        catch(error){toast(error.message,'err');}});},
    actionsHtml:()=>'<div class="sheetActions"><button class="btn ghost" id="avatarSourceCancel">Cancel</button><button class="btn primary" id="avatarSourceApply">Use this '+noun+'</button></div>',
    bindActions:(box,s,ctl)=>{$('#avatarSourceCancel').addEventListener('click',ctl.close);$('#avatarSourceApply').addEventListener('click',()=>{
      if(!s.selected){toast(portrait?'Choose a portrait first':'Choose the speech first','err');return;}
      if(portrait&&!s.allowed){toast('Confirm that you can use this likeness','err');$('#avatarPermission').focus();return;}
      if(portrait)avatarPortrait={id:s.selected,allowed:true};else avatarVoice=s.selected;syncAvatarComposer();ctl.close();});}
  });
}
async function generateAvatar(){
  if(generationSubmitting)return;
  if(!avatarPortrait.id){toast('Add a portrait first','err');return;}
  if(!avatarVoice){toast('Add the speech to say first','err');return;}
  generationSubmitting=true;const button=$('#genBtn');button.disabled=true;button.setAttribute('aria-busy','true');
  try{const scene=await api('/api/scenes',{method:'POST',body:{generation_type:'avatar',prompt:$('#avatarPrompt').value.trim(),character_ids:[],params:{image_media_id:avatarPortrait.id,audio_media_id:avatarVoice,resolution:$('#avatarResolution').value,seed:Number($('#avatarSeed').value)||0,likeness_permission:avatarPortrait.allowed}}});
    await api('/api/scenes/'+scene.id+'/generate',{method:'POST',body:{}});toast('Avatar queued · '+scene.name,'ok');await refresh(true);
  }catch(error){toast(error.message,'err');}
  finally{generationSubmitting=false;button.removeAttribute('aria-busy');applyGenerationType();}
}
async function generateSpeech(){
  if(generationSubmitting)return;
  const script=$('#speechScript').value.trim(),params=speechParams();
  if(!script){toast('Write the words to speak first','err');return;}
  if(params.voice==='description'&&!params.voice_description){toast('Describe the voice or add a recording first','err');return;}
  if(params.voice==='recording'&&!params.voice_permission){toast('Confirm that you can use this voice','err');openSpeechRecordingSheet();return;}
  generationSubmitting=true;const button=$('#genBtn');button.disabled=true;button.setAttribute('aria-busy','true');
  try{const scene=await api('/api/scenes',{method:'POST',body:{generation_type:'speech',prompt:script,character_ids:[],params}});
    await api('/api/scenes/'+scene.id+'/generate',{method:'POST',body:{}});
    // The composer keeps its settings: trying another delivery or seed is the usual next step.
    toast('Speech queued · '+scene.name,'ok');await refresh(true);
  }catch(error){toast(error.message,'err');}
  finally{generationSubmitting=false;button.removeAttribute('aria-busy');applyGenerationType();}
}

function canvasAspect(canvas){return canvas.width===canvas.height?'1:1':canvas.width<canvas.height?'9:16':'16:9';}
function aspectCanvas(aspect){return aspect==='9:16'?{width:720,height:1280}:aspect==='16:9'?{width:1280,height:720}:{width:768,height:768};}
async function setProjectAspect(aspect){const canvas=aspectCanvas(aspect);state.canvas=canvas;const select=$('#genAspect');if(select)select.value=aspect;renderHeader();renderGenerate();drawNow();try{await api('/api/project',{method:'POST',body:{canvas}});await refresh(true);}catch(error){toast(error.message,'err');}}

function inferPromptSeconds(value) {
  const text = String(value || '');
  const cuts = [...text.matchAll(/CUT\s+\d+\s*\|\s*\d+(?:\.\d+)?\s*-\s*(\d+(?:\.\d+)?)s/gi)];
  if (cuts.length) return +cuts[cuts.length - 1][1];
  const m = text.match(/(?:create\s+(?:a\s+)?)?(\d+(?:\.\d+)?)\s*(?:-?second|seconds|secs|s)\b/i);
  return m ? +m[1] : null;
}

function applyDurationSeconds(seconds) {
  if (!(seconds > 0)) return;
  const frames = clamp(Math.round(Math.min(15, seconds) * 24), 8, 360);
  $('#genFrames').value = frames;
  updateSecsHint(); renderGenerate();
}
function renderSourceContext() {
  renderModelCapability();
  const b = $('#sourcePickerBtn'); if (!b) return;
  if($('#genType').value==='image'&&currentImageModel()!=='h3'){
    $('#composerMode').textContent=selectedReferenceCount()?'Image edit':'Text to image';
    return;
  }
  if (!sourceSelection) { b.textContent = '＋ Continue frame from media'; b.classList.remove('on'); $('#sourceClearBtn').classList.remove('on'); b.title = 'Choose a frame from a scene, video, or image'; const refs = selectedReferenceCount(); $('#composerMode').textContent = refs && engine && engine.ref2va ? 'Ref2VA' : 'T2VA'; return; }
  b.textContent = sourceSelection.name + ' · ' + (sourceSelection.frame === 'first' ? 'First frame' : sourceSelection.frame === 'last' ? 'Last frame' : 'Image');
  b.classList.add('on'); $('#sourceClearBtn').classList.add('on'); b.title = 'Change opening reference';
  $('#composerMode').textContent = 'Ref2VA continuity';
  $('#composerRefs').textContent = selectedReferenceCount()+' / 9 references';
}

function extractSceneFrame(s, which) {
  const mid = s.mediaId;
  if (!mid) { toast('No video yet', 'err'); return; }
  api('/api/frame', { method: 'POST', body: { mediaId: mid, at: which } })
    .then(m => { toast('Extracted ' + which + ' frame', 'ok'); refresh(); })
    .catch(e => toast(e.message, 'err'));
}

function renameScene(s) {
  const name = prompt('Rename scene', s.name);
  if (name == null) return;
  const nm = name.trim();
  if (!nm || nm === s.name) return;
  api('/api/scenes/' + s.id, { method: 'PUT', body: { name: nm } }).then(refresh)
    .catch(e => toast(e.message, 'err'));
}

async function generate() {
  if ($('#genType') && $('#genType').value === 'music') return generateMusic();
  if ($('#genType') && $('#genType').value === 'speech') return generateSpeech();
  if ($('#genType') && $('#genType').value === 'avatar') return generateAvatar();
  if (motionSelected()) return generateMotion();
  if (generationSubmitting) return;
  const generationType=$('#genType').value==='image'?'image':'video';
  const prompt = $('#genPrompt').value.trim();
  if (!prompt) { toast('Write a prompt first', 'err'); return; }
  if(fastVideoConflict()){renderModelCapability();$('#modelCapabilityNotice').scrollIntoView({block:'nearest'});return;}
  recoverStructuredPromptCast(prompt);
  generationSubmitting = true;
  const genButton = $('#genBtn');
  genButton.disabled = true;
  genButton.setAttribute('aria-busy', 'true');
  const selectedAspect=$('#genAspect').value||canvasAspect(state.canvas);
  const landscape = selectedAspect==='16:9';
  const portrait = selectedAspect==='9:16';
  const native = $('#genResolution').value === 'native';
  const dimensions = native
    ? (landscape ? [1344, 768] : portrait ? [768, 1344] : [768, 768])
    : (landscape ? [896, 512] : portrait ? [512, 896] : [512, 512]);
  if(generationType==='image'&&currentImageModel()==='h3-image'){
    const edge=({preview:512,native:1024,'2k':2048,'4k':4096})[$('#genResolution').value]||1024;
    const short=Math.round(edge*9/16/32)*32;
    dimensions[0]=portrait?short:edge;
    dimensions[1]=landscape?short:edge;
  }
  if(generationType==='image'&&currentImageModel()==='qwen-image'){
    const side=native?1024:512;
    dimensions[0]=landscape?Math.round(side*16/9/32)*32:side;
    dimensions[1]=portrait?Math.round(side*16/9/32)*32:side;
  }
  const fastvideo=engine&&engine.h3_backend==='fastvideo',h3mlx=engine&&engine.h3_backend==='h3mlx';
  const quality = h3mlx?{
    balanced: { steps: 20, layers: 35, reuse: 2 },
    high: { steps: 30, layers: 35, reuse: 1 },
    reference: { steps: 30, layers: 35, reuse: 1 }
  }[$('#genQuality').value]:{
    balanced: { steps: 20, layers: 45, reuse: 2 },
    high: { steps: 30, layers: 50, reuse: 1 },
    reference: { steps: 50, layers: 50, reuse: 1 }
  }[$('#genQuality').value] || { steps: 30, layers: 50, reuse: 1 };
  const params = { width: dimensions[0], height: dimensions[1],
    frames: generationType==='image'?22:+$('#genFrames').value, steps: fastvideo&&generationType==='video'?8:clamp(+$('#genSteps').value || quality.steps, 1, h3mlx?30:60), layers: quality.layers,
    reuse: quality.reuse, seed: +$('#genSeed').value || 42,
    quality: $('#genQuality').value, audio_mode: $('#genAudioMode').value };
  // persist the style, then create + run the scene. character_ids is sent
  // explicitly (the chips) so what you see attached is what gets sent.
  const chain = false;
  const currentProfile = state.style_profile || {};
  const styleProfile = { name: currentProfile.name || 'Custom project style', prompt: $('#genStyle').value.trim(), skill_id: currentProfile.skill_id || null, source: currentProfile.source || 'custom' };
  const useProjectStyle=!!styleProfile.prompt&&state.style_enabled!==false;
  const activeStylePrompt=useProjectStyle?styleProfile.prompt:'';
  const audioNotes = $('#genAudioNotes').value.trim();
  const audioDirections = {
    effects: { sound: audioNotes || 'clean synchronized physical sound effects and natural ambience with clear dynamics; no distorted or garbled voices', music: 'no non-diegetic music' },
    full: { sound: audioNotes || 'clean synchronized physical sound effects and natural ambience with clear dynamics', music: 'a restrained coherent score mixed beneath the physical sound effects' },
    dialogue: { sound: audioNotes || 'clear intelligible foreground dialogue with natural synchronized ambience and no garbled speech', music: 'no music, or very low music beneath dialogue' },
    silent: { sound: 'silence', music: 'none' }
  };
  const audioGuide = audioDirections[$('#genAudioMode').value] || audioDirections.effects;
  const skillAnswers = { ...guideAnswers, ...audioGuide, prompt_skill_id:activePromptSkill&&activePromptSkill.id, skill_instruction: promptSkillInstruction(activePromptSkill) };
  let submissionAccepted = false;
  try {
    const referenceError=referenceSelectionError();
    if(referenceError)throw new Error(referenceError);
    if(generationType==='image'&&selectedReferenceKinds().audio.length)throw new Error('Audio references are supported for H3 video generation only. Remove the audio reference or switch to Video.');
    let generationPrompt = prompt;
    let refinementResult = null;
    if ((generationType!=='image' || currentImageModel()==='h3') && (generationType==='image' || sourceSelection || activePromptSkill)) {
      const formatContext=singleSceneFormatContext();
      toast(generationType==='image'?'Composing the still-image prompt locally…':sourceSelection ? 'Refining frame continuity locally…' : 'Adapting the OpenMagia skill for H3 locally…', 'ok');
      const refined = await api('/api/prompt/format', { method:'POST', body:{ idea:prompt, style:activeStylePrompt, frames:params.frames,
        character_ids:formatContext.character_ids, character_reference_ids:formatContext.character_reference_ids, reference_media_ids:formatContext.reference_media_ids,
        continuity_reference:formatContext.continuity_reference, mode:formatContext.mode, task:generationType==='image'?'image':'scene', use_ai:true,
        prompt_skill_id:activePromptSkill&&activePromptSkill.id, answers:{...skillAnswers, continuity:formatContext.continuity} } });
      generationPrompt = refined.prompt;
      refinementResult = refined;
    }
    await api('/api/project', { method: 'POST', body: { style_profile: styleProfile, canvas: { width: dimensions[0], height: dimensions[1] } } });
    const s = await api('/api/scenes', { method: 'POST', body: { prompt:generationPrompt, original_prompt:prompt, refined_prompt:refinementResult?refinementResult.expanded_idea:prompt, skill_compilation:refinementResult&&refinementResult.skill_compilation, generation_type:generationType, image_model:currentImageModel(), use_project_style:useProjectStyle, character_ids: Array.from(selChars), character_reference_ids:characterReferencePayload(), reference_media_ids:Array.from(selRefs), params, chain,
      template_id: selectedTemplate && selectedTemplate.id, prompt_skill_id: activePromptSkill && activePromptSkill.id, guide_answers: skillAnswers,
      source_media_id: sourceSelection && sourceSelection.mediaId, source_frame: sourceSelection && sourceSelection.frame } });
    await api('/api/scenes/' + s.id + '/generate', { method: 'POST' });
    submissionAccepted = true;
    toast(generationType==='image'?'Image queued':'Scene queued', 'ok');
    $('#genPrompt').value = '';
    // Cast remains attached for the next scene in the sequence. Remove or
    // edit it explicitly when the story changes characters.
    selRefs.clear();
    sourceSelection = null;
    activePromptSkill = null;
    guideAnswers = {};
    renderGenerate();
    await refresh();
  } catch(e) { toast(e.message, 'err'); }
  finally {
    // On success, release only after every per-generation field above has
    // been cleared and the refreshed UI reflects that reset. On failure the
    // user's inputs remain available for a deliberate retry.
    generationSubmitting = false;
    genButton.removeAttribute('aria-busy');
    applyGenerationType();
    if (submissionAccepted) genButton.focus({ preventScroll: true });
  }
}

/* ---------------- H3 prompt templates ---------------- */
function selectedReferenceCount() {
  if(!state)return 0;return Array.from(selRefs).filter(id=>mediaById(id)).length+(sourceSelection?1:0)+Array.from(allocatedCharacterReferenceCounts().values()).reduce((sum,count)=>sum+count,0);
}
function isStructuredH3Prompt(value) {
  const text=String(value||'').trim();
  const video=['detailed_description:','overall_soundscape:','non_diegetic_music:'].every(field=>text.includes(field));
  const image=text.includes('integrated_multimodal_description:');
  return (video||image)&&/^(subject_definitions:|integrated_multimodal_description:|For the target (video|image),|How the reference pictures align)/.test(text);
}
function sharedStylePreservesSource(source,candidate){
  const stop=new Set(['about','after','again','also','being','create','every','from','have','into','just','make','minimax','project','scene','should','style','that','their','there','these','they','this','through','video','visual','what','when','where','which','with','would']);
  const anchors=Array.from(new Set((String(source||'').match(/[A-Za-z][A-Za-z0-9'-]{3,}/g)||[]).map(word=>word.toLowerCase()).filter(word=>!stop.has(word)))).slice(0,8);
  const haystack=' '+String(candidate||'').toLowerCase().replace(/[^a-z0-9'-]+/g,' ')+' ';
  const retained=anchors.filter(word=>haystack.includes(' '+word+' ')).length;
  return !anchors.length||retained>=Math.max(1,Math.ceil(anchors.length/2));
}
function openPromptSheet(mode = 'scene') {
  refineMode = mode; const styleMode = mode === 'style', storyboardMode=mode==='storyboard', target=storyboardRefineTarget;
  if(storyboardMode&&!target)return;
  if(!styleMode&&!storyboardMode&&isStructuredH3Prompt($('#genPrompt').value)){
    toast('This prompt already has valid H3 structure, so Refine left it unchanged.','ok');
    return;
  }
  const imageMode=!styleMode&&!storyboardMode&&$('#genType').value==='image';
  const skill=storyboardMode?target.skill:activePromptSkill;
  const sourceIdea=storyboardMode?storyboardCreativeBody(target.card.prompt):$('#genPrompt').value;
  const hasProjectStyle=!!String((state.style_profile||{}).prompt||'').trim();
  $('#sheetTitle').textContent = styleMode ? 'Refine shared instructions' : storyboardMode?'Refine storyboard scene':imageMode?'Refine H3 image':'Refine for MiniMax H3';
  $('#promptSheet .sheetHead p').textContent = styleMode ? 'Build reusable visual rules shared by every scene.' : imageMode?'Improve this image prompt with the context already attached.':'Improve this video prompt with the context already attached.';
  $('#promptSheet').classList.toggle('imageRefine',imageMode);
  $('#refineQuestionIntro').hidden=false;
  $('#refineQuestionTitle').textContent = styleMode ? 'Define the shared visual rules' : imageMode ? 'Compose the image before refinement' : (skill ? 'Complete the '+skill.name+' brief' : 'Direct the scene before refinement');
  $('#refineQuestionCopy').textContent = styleMode ? 'Answer only what matters. The model will fill safe visual defaults without inventing story events.' : imageMode ? 'Add subject, setting, camera, and visible text details—or skip and let the model make the strongest still-image decisions.' : (skill ? 'Answer the useful fields below. The local model will combine them with the complete skill and preserve your facts.' : 'Add timing, transitions, camera, text, and audio details—or skip and let the model make the strongest H3-safe decisions.');
  $('#sceneGuideFields').hidden = styleMode; $('#styleGuideFields').hidden = !styleMode;
  $('#guideIdea').value = sourceIdea; $('#styleIdea').value = $('#genStyle').value;
  // Start from this idea only. Empty optional fields are meaningful input to
  // the refiner and must not retain canned or previous-session answers.
  clearRefineOptionalFields();
  const priorAnswers=storyboardMode?(target.card.guide_answers||{}):guideAnswers;
  for(const [key,id] of Object.entries({setting:'guideSetting',camera:'guideCamera',pacing:'guidePacing',cuts:'guideCuts',transitions:'guideTransitions',text:'guideText',sound:'guideSound',music:'guideMusic'}))$('#'+id).value=String(priorAnswers[key]||'');
  const authoredSeconds=storyboardMode?((+(target.card.params||{}).frames||56)/24):(!styleMode&&!imageMode?inferPromptSeconds(sourceIdea):null);
  if(authoredSeconds&&!storyboardMode)applyDurationSeconds(authoredSeconds);
  $('#guideDuration').value = (authoredSeconds || ((+$('#genFrames').value || 56) / 24)).toFixed(2);
  $('#guideDuration').readOnly=storyboardMode;
  $('#guideDuration').title=storyboardMode?'Storyboard timing is locked here. Change scene timing in the storyboard card.':'';
  $('#refineUpdateStyleOption').hidden=styleMode||storyboardMode||!hasProjectStyle;
  $('#refineUpdateStyle').checked=false;
  const context=storyboardMode?storyboardFormatContext(target.card,target.index):null;
  const storyboardRefs=context?((context.continuation?1:0)+context.reference_media_ids.length+Object.values(context.character_reference_ids||{}).reduce((sum,ids)=>sum+(ids||[]).length,0)):0;
  const mixedCount=storyboardMode?storyboardRefs:selectedReferenceCount();
  $('#refCount').textContent=mixedCount+' references · up to 9 images / 3 audio';
  $('#applyPrompt').textContent = styleMode?'Refine shared instructions':'Refine prompt';
  $('#promptSheet').classList.add('on'); $('#promptSheet').setAttribute('aria-hidden', 'false');
}
function clearRefineOptionalFields(){
  ['guideSetting','guideCamera','guidePacing','guideCuts','guideTransitions','guideText','guideSound','guideMusic',
   'styleMedium','stylePalette','styleCamera','styleGraphics','styleInvariants'].forEach(id=>{const field=$('#'+id);if(field)field.value='';});
}
function clearRefineSheet(){
  clearRefineOptionalFields();
  ['guideIdea','styleIdea','guideDuration'].forEach(id=>{const field=$('#'+id);if(field)field.value='';});
  $('#refineUpdateStyle').checked=false;
}
function closePromptSheet() { $('#promptSheet').classList.remove('on'); $('#promptSheet').setAttribute('aria-hidden', 'true'); clearRefineSheet(); if(refineMode==='storyboard')storyboardRefineTarget=null; }
function readGuideAnswers() {
  return { setting: $('#guideSetting').value.trim(), camera: $('#guideCamera').value.trim(), pacing: $('#guidePacing').value.trim(),
    cuts: $('#guideCuts').value.trim(), transitions: $('#guideTransitions').value.trim(),
    text: $('#guideText').value.trim(), sound: $('#guideSound').value.trim(), music: $('#guideMusic').value.trim() };
}
async function skipRefineQuestions() {
  const button=$('#skipQuestions');
  // Skip submits unanswered optional fields. The local model composes them
  // from the original vague prompt and attached context instead of exposing
  // generic answers in the form.
  clearRefineOptionalFields();
  button.disabled=true;
  button.textContent='Composing…';
  try { await applyPromptTemplate(); }
  finally { button.disabled=false; button.textContent='Skip · decide for me'; }
}
async function formatFromSheet(useAi) {
  const styleMode = refineMode === 'style', storyboardMode=refineMode==='storyboard', target=storyboardRefineTarget;
  if(storyboardMode&&!target)return null;
  const imageMode=!styleMode&&!storyboardMode&&$('#genType').value==='image';
  const idea = (styleMode ? $('#styleIdea') : $('#guideIdea')).value.trim();
  if (!idea) { toast('Describe what happens first', 'err'); return null; }
  const requestedSeconds=+$('#guideDuration').value;
  if(!styleMode&&!imageMode&&!storyboardMode&&requestedSeconds>0)applyDurationSeconds(requestedSeconds);
  const frames = imageMode ? 5 : storyboardMode?clamp(+(target.card.params||{}).frames||56,8,360):clamp(($('#genFrames').value | 0), 8, 360);
  const style = styleMode?$('#genStyle').value.trim():storyboardMode?((target.draft.use_project_style===false?'':(target.draft.style_profile||{}).prompt)||''):(state.style_enabled===false?'':$('#genStyle').value.trim());
  const skill=storyboardMode?target.skill:activePromptSkill;
  const context=storyboardMode?storyboardFormatContext(target.card,target.index):singleSceneFormatContext();
  const answers = styleMode ? { medium: $('#styleMedium').value.trim(), palette: $('#stylePalette').value.trim(), camera: $('#styleCamera').value.trim(), graphics: $('#styleGraphics').value.trim(), invariants: $('#styleInvariants').value.trim() }
    : { ...readGuideAnswers(), prompt_skill_id:skill&&skill.id, skill_instruction: promptSkillInstruction(skill), continuity:context.continuity,
        generation_safety:storyboardMode?'Preserve exactly '+frames+' frames ('+(frames/24).toFixed(2)+' seconds), one clear chronological beat, and the existing handoff. Do not repeat shared instructions or invent extra cuts.':'' };
  try {
    const out = await api('/api/prompt/format', { method: 'POST', body: { idea, style, frames, answers, task: styleMode ? 'style' : imageMode?'image':'scene',
      character_ids: context.character_ids, character_reference_ids:context.character_reference_ids, reference_media_ids:context.reference_media_ids,
      continuity_reference:context.continuity_reference, mode:context.mode, use_ai: useAi, prompt_skill_id:skill&&skill.id } });
    if(storyboardMode){$('#guideDuration').value=(frames/24).toFixed(2);}
    else if(!styleMode&&!imageMode&&out.frames){
      $('#genFrames').value=out.frames;
      $('#guideDuration').value=(out.duration_seconds||out.frames/24).toFixed(2);
      updateSecsHint();
    }
    return { out, style, answers, context, skill };
  } catch (e) { toast(e.message, 'err'); return null; }
}
async function applyPromptTemplate() {
  const result = await formatFromSheet(true); if (!result) return;
  const appliedMode=refineMode;let keptAuthoredStyle=false;
  if (refineMode === 'style') {
    const authored=$('#styleIdea').value.trim();let prompt=String(result.out.expanded_idea||'').trim();const current = state.style_profile || {};
    // Defense in depth for a stale server or weak local model: never replace
    // concrete authored identity/world terms with generic style boilerplate.
    if(!sharedStylePreservesSource(authored,prompt)){prompt=authored;keptAuthoredStyle=true;}
    const profile = { name: current.name && current.name !== 'No project style' ? current.name : 'Refined project style', prompt, skill_id: current.skill_id || null, source: keptAuthoredStyle?'authored':'locally refined' };
    await api('/api/project', { method: 'POST', body: { style_profile: profile } }); state.style_profile = profile; $('#genStyle').value = prompt; renderGenerate();
  } else if(refineMode==='storyboard'){
    const target=storyboardRefineTarget,card=target.card;
    card.original_prompt=card.original_prompt||$('#guideIdea').value.trim();card.refined_prompt=result.out.expanded_idea;card.prompt=result.out.prompt;
    card.skill_compilation=result.out.skill_compilation;card.prompt_skill_id=(result.skill&&result.skill.id)||card.prompt_skill_id||null;card.required_prompt_skill_id=card.required_prompt_skill_id||card.prompt_skill_id||null;
    card.guide_answers={...(card.guide_answers||{}),...result.answers,continuity:result.context.continuity};
    target.draft.continuity_review=null;target.draft.optimized_fingerprint=null;renderStoryboard();scheduleStoryboardSave();
  } else {
    // Keep the composer fields complementary: Shared style owns stable visual
    // rules; Prompt shows only the refined scene plan. The server compiles the
    // latest style and scene plan into official H3 fields at generation time.
    guideAnswers = result.answers; $('#genPrompt').value = result.out.expanded_idea; const seconds = inferPromptSeconds(result.out.expanded_idea); if (seconds) applyDurationSeconds(seconds);
    if($('#refineUpdateStyle').checked){
      const styleResult=await api('/api/continuity/style',{method:'POST',body:{media_id:sourceSelection&&sourceSelection.mediaId,new_prompt:result.out.expanded_idea,new_answers:result.answers,use_ai:true}});
      state.style_profile={name:styleResult.profile.name,prompt:styleResult.profile.prompt,skill_id:styleResult.profile.skill_id,source:styleResult.profile.source};state.base_prompt=styleResult.profile.prompt;state.project_style_skills=[...(state.project_style_skills||[]).filter(x=>x.id!==styleResult.profile.id),styleResult.profile];$('#genStyle').value=styleResult.profile.prompt;renderGenerate();
    }
  }
  closePromptSheet(); toast(keptAuthoredStyle?'The refiner lost your subject, so OpenMagia kept your original shared style.':((result.out.used_ai ? 'Locally refined ' : 'Structured ') + (appliedMode === 'style' ? 'shared instructions applied' : 'H3 prompt applied')),keptAuthoredStyle?'warn':'ok');
}
async function loadPromptTemplates() {
  try { const r = await api('/api/prompt/templates'); promptTemplates = r.templates || []; }
  catch (e) { console.warn('Prompt templates unavailable', e); }
}

/* ---------------- cast ---------------- */
function charImageIds(c) {
  return (c.images && c.images.length) ? c.images : (c.image ? [c.image] : []);
}
function renderCast() {
  const wrap = $('#castList'); wrap.innerHTML = '';
  $$('.castGuidance').forEach(line=>line.hidden=state.characters.length>0);
  if ($('#composeCharBtn')) $('#composeCharBtn').hidden = !(engine && engine.ref2va);
  // character-sheet drafts: progress, review, and save-to-cast live here
  for (const sh of (state.sheets || [])) wrap.appendChild(sheetDraftCard(sh));
  if (!state.characters.length && !(state.sheets || []).length) { const e = div('castEmpty'); e.innerHTML='<strong>No characters yet</strong><span>Create your first character to reuse it across scenes.</span>'; wrap.appendChild(e); return; }
  for (const c of state.characters) {
    // only show reference images that still exist (deleted media is skipped,
    // never a stale "?" placeholder)
    const ids = charImageIds(c).filter(id => mediaById(id));
    const row = div('castrow');
    const ths = div('castths');
    for (const id of ids) {
      const m = mediaById(id);
      const t = div('castth');
      const im = document.createElement('img'); im.src = mediaUrl(m); t.appendChild(im);
      ths.appendChild(t);
    }
    if (!ids.length) { const e = div('d'); e.style.cssText = 'font-size:11.5px;color:var(--muted)'; e.textContent = 'No reference images'; ths.appendChild(e); }
    const add = div('castth add'); add.textContent = '＋'; add.title = 'Add a reference image';
    add.addEventListener('click', e => { e.stopPropagation(); openCharacterSheet(c); });
    ths.appendChild(add);
    const meta=div('castmeta');
    const nm=div('castnm'),name=document.createElement('strong'),count=document.createElement('span');name.textContent=c.name;name.title=c.name;count.textContent=ids.length+' reference'+(ids.length===1?'':'s');nm.appendChild(name);nm.appendChild(count);meta.appendChild(nm);
    const edit=document.createElement('button');edit.className='castEdit';edit.textContent='Edit';edit.addEventListener('click',e=>{e.stopPropagation();openCharacterSheet(c);});
    const x = document.createElement('button'); x.className = 'castx'; x.textContent = '×'; x.title = 'Remove';
    x.addEventListener('click', e => { e.stopPropagation(); api('/api/characters/' + c.id, { method: 'DELETE' }).then(refresh).catch(error => toast(error.message, 'err')); });
    const actions=div('castrowActions');actions.appendChild(edit);actions.appendChild(x);meta.appendChild(actions);row.appendChild(meta);row.appendChild(ths);
    row.tabIndex=0;row.setAttribute('role','button');row.setAttribute('aria-label','Edit '+c.name);row.addEventListener('click',()=>openCharacterSheet(c));row.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openCharacterSheet(c);}});
    wrap.appendChild(row);
  }
}
function addCharImage(c) {
  // reuse the character modal pre-filled with this character's images
  charMediaIds = charImageIds(c).slice();
  $('#charName').value = c.name;
  charEditId = c.id;
  setCharModalMode(true);
  $('#charPreview').innerHTML = 'Add reference images';
  $('#charSave').disabled = false;
  const strip = $('#charStrip'); if (strip) strip.innerHTML = '';
  renderCharGrid();
  $('#modal').classList.add('on');
}

/* ---------------- character sheet composition ---------------- */
let sheetRecipes = null;   // {recipes, styles, max_references} from the server
let sheetSel = {};         // sheetId -> Set of selected frame media ids

/**
 * composerSheetTemplate — reusable side-sheet shell.
 *
 * Anatomy: title/subtitle/close header, optional fixed top form
 * (.sheetComposerTop), stretchy searchable gallery (.sheetGallery, with only
 * its tile grid scrolling), plus a lower zone with a scrollable form
 * (.sheetBottomScroll) and an always-visible action footer (.sheetActions).
 *
 * cfg = {
 *   id            unique prefix for the search input
 *   mode          composerPickerMode tag
 *   title         panel heading
 *   subtitle      '' hides the subtitle line entirely
 *   state()       mutable state object handed back to every hook
 *   topHtml(st) / bindTop(box, st, ctl)
 *   gallery?: { heading(st), small(st), items(st), matches(item, q),
 *               searchPlaceholder, wrapId,
 *               gridHtml(item, st), emptyText(st, hasItems),
 *               bindGrid(box, st, ctl), queryKey }
 *   middleHtml?(st) / bindMiddle?(box, st, ctl)
 *   bottomNote?(st)
 *   actionsHtml(st) / bindActions(box, st, ctl)
 *   syncActions?(box, st)   called after every grid re-render
 * }
 * ctl = { redraw(), close(), box }
 */
function composerSheetTemplate(cfg) {
  const picker = $('#composerPicker');
  const box = $('#composerPickerDetail');
  const wrapId = (cfg.gallery && cfg.gallery.wrapId) || 'sheetGridWrap';
  composerPickerMode = cfg.mode || 'sheet'; selectedPickerItem = null;
  $('#composerPickerTitle').textContent = cfg.title;
  const sub = $('#composerPickerSubtitle');
  if (cfg.subtitle) {
    sub.textContent = cfg.subtitle; sub.style.display = '';
    $('.sheetHead', picker).classList.remove('nosub');
  } else {
    sub.style.display = 'none';
    $('.sheetHead', picker).classList.add('nosub');
  }
  $('#composerPickerSearch').value = ''; $('#composerPickerList').innerHTML = ''; $('#composerPickerFilters').innerHTML = '';
  box.classList.add('sheetComposer');
  box.classList.remove('characterEditor', 'referenceDetail', 'sheetSimple');

  const ctl = { box, redraw: () => draw(), close: () => closeComposerPicker() };

  function renderGrid() {
    const st = cfg.state(), g = cfg.gallery;
    const q = (st[g.queryKey] || '').trim().toLowerCase();
    const all = g.items(st);
    const folderKey=g.folderKey||'browserFolder',folder=g.folderAware?(st[folderKey]||''):'';
    // Folder-aware sheets mirror the Media panel: root means unfiled media.
    const items = all.filter(m => (!g.folderAware || (m.folder||'')===folder) && (!q || g.matches(m, q)));
    const folderSource=g.folderItems?g.folderItems(st):all;
    const folders=g.folderAware&&!folder&&!q?(state.mediaFolders||[]).map(path=>({path,count:all.filter(m=>(m.folder||'')===path).length,total:folderSource.filter(m=>(m.folder||'')===path).length})).filter(x=>x.total):[];
    const folderTiles=folders.map(x=>'<button class="sheetFolderCard" '+(x.count?'data-sheet-folder="'+esc(x.path)+'"':'disabled')+'><span>📁</span><strong>'+esc(x.path)+'</strong><small>'+(x.count?x.count+' selectable item'+(x.count===1?'':'s'):'Current folder')+'</small></button>').join('');
    const nav=folder?'<button class="sheetFolderBack" data-sheet-folder-back>← All media</button><span class="sheetFolderCurrent">'+esc(folder)+'</span>':'';
    $('#' + wrapId).innerHTML = nav+(items.length||folders.length
      ? '<div class="sourcePickerGrid '+(g.columns===3?'sheetMediaThree':'')+'">' + folderTiles+items.map(m => g.gridHtml(m, st)).join('') + '</div>'
      : '<p class="pickerDetailNote">' + g.emptyText(st, all.length > 0) + '</p>');
    $$('[data-sheet-folder]', $('#' + wrapId)).forEach(button=>button.addEventListener('click',()=>{st[folderKey]=button.dataset.sheetFolder;renderGrid();}));
    const folderBack=$('[data-sheet-folder-back]', $('#' + wrapId));if(folderBack)folderBack.addEventListener('click',()=>{st[folderKey]='';renderGrid();});
    $$('img', $('#' + wrapId)).forEach(image => image.addEventListener('error', () => {
      const thumb=image.closest('.sourceThumb');if(thumb){const fallback=document.createElement('span');fallback.className='pickerMediaState';fallback.textContent='Preview unavailable';thumb.replaceChildren(fallback);}
    }, {once:true}));
    if (g.bindGrid) g.bindGrid(box, st, ctl);
    if (cfg.syncActions) cfg.syncActions(box, st);
  }

  function draw() {
    const st = cfg.state(), g = cfg.gallery;
    const prevScroll = g ? (($('#' + wrapId, box) || {}).scrollTop || 0) : 0;
    const q = g ? (st[g.queryKey] || '') : '';
    const topContent = cfg.topHtml ? cfg.topHtml(st) : '';
    const topZone = topContent ? '<div class="sheetComposerTop">' + topContent + '</div>' : '';
    box.classList.toggle('sheetSimple', !g && !topContent);
    box.innerHTML =
      topZone +
      (g
        ? '<div class="sheetGallery">' +
          '<div class="characterGalleryHead" style="margin-top:2px"><span>' + g.heading(st) + '</span><small>' + g.small(st) + '</small></div>' +
          '<input id="' + cfg.id + 'Search" class="txt sheetGallerySearch" value="' + esc(q) + '" placeholder="' + esc(g.searchPlaceholder || 'Search') + '">' +
          '<div id="' + wrapId + '" class="sheetGalleryGrid"></div>' +
          '</div>'
        : '') +
      '<div class="sheetBottom">' +
      '<div class="sheetBottomScroll">' +
      (cfg.middleHtml ? '<div class="sheetBottomForm">' + cfg.middleHtml(st) + '</div>' : '') +
      (cfg.bottomNote ? '<p class="sheetNote">' + cfg.bottomNote(st) + '</p>' : '') +
      '</div>' +
      cfg.actionsHtml(st) +
      '</div>';
    if (cfg.bindTop) cfg.bindTop(box, st, ctl);
    if (g) {
      const s = $('#' + cfg.id + 'Search');
      if (s) s.addEventListener('input', () => { st[g.queryKey] = s.value; renderGrid(); });
    }
    if (cfg.bindMiddle) cfg.bindMiddle(box, st, ctl);
    if (cfg.bindActions) cfg.bindActions(box, st, ctl);
    if (g) renderGrid();
    if (g) {
      const gw = $('#' + wrapId);
      if (gw && prevScroll) gw.scrollTop = prevScroll;
    }
  }

  draw();
  picker.classList.add('detail-open', 'template-sheet');
  revealSideSheet(picker,$('.pickerPanel',picker));
  return ctl;
}

async function openSheetComposer() {
  try { if (!sheetRecipes) sheetRecipes = await api('/api/sheets/recipes'); }
  catch (e) { toast(e.message, 'err'); return; }
  const maxRefs = sheetRecipes.max_references || 9;
  const st = {
    sel: [], keepNotes: {},
    draftName: '', draftIdentity: '',
    recipe: sheetRecipes.recipes[0].id, style: sheetRecipes.styles[0].id, quality: 'high', seed: 42, steps: 30,
    refQuery: '',refFolder:''
  };
  composerSheetTemplate({
    id: 'sheetC',
    mode: 'sheet',
    title: 'Compose character',
    subtitle: 'One frozen orbit generation becomes a consistent multi-view reference sheet.',
    state: () => st,
    topHtml: s =>
      '<label class="castIdentityLabel">Name</label>' +
      '<input id="sheetCName" class="txt" value="' + esc(s.draftName) + '" placeholder="Character name">' +
      '<label class="castIdentityLabel">Identity <small>Kept verbatim \u2014 wardrobe words are what hold across views.</small></label>' +
      '<textarea id="sheetCIdentity" class="txt" rows="2" placeholder="A weathered knight in blackened mail with a sky-blue cloak\u2026">' + esc(s.draftIdentity) + '</textarea>',
    bindTop: (box, s) => {
      $('#sheetCName').addEventListener('input', e => { s.draftName = e.target.value; });
      $('#sheetCIdentity').addEventListener('input', e => { s.draftIdentity = e.target.value; });
    },
    gallery: {folderAware:true,folderKey:'refFolder',columns:3,
      heading: () => 'Reference images',
      small: s => s.sel.length + ' / ' + maxRefs + ' · one keep-note each',
      items: () => state.media.filter(m => m.kind === 'image' && m.src),
      matches: (m, q) => (m.name || '').toLowerCase().includes(q),
      searchPlaceholder: 'Search images',
      wrapId: 'sheetGridWrap', queryKey: 'refQuery',
      gridHtml: (m, s) =>
        '<button class="sourcePickerCard ' + (s.sel.includes(m.id) ? 'on' : '') + '" data-sheet-media="' + esc(m.id) + '">' +
        '<span class="sourceThumb"><img src="' + esc(mediaUrl(m)) + '" alt="" loading="lazy" decoding="async"><em>' + (s.sel.includes(m.id) ? 'Ref ' + (s.sel.indexOf(m.id) + 1) : 'Image') + '</em></span>' +
        '<span class="sourceMeta"><strong>' + esc(m.name) + '</strong></span></button>',
      emptyText: (s, hasItems) => hasItems ? 'No images match your search.' :
        'Import images into the media bin first \u2014 sketches, photos, any rough visual of the character.',
      bindGrid: (box, s, ctl) => {
        $$('[data-sheet-media]', box).forEach(b => b.addEventListener('click', () => {
          s.draftName = $('#sheetCName').value; s.draftIdentity = $('#sheetCIdentity').value;
          const id = b.dataset.sheetMedia, i = s.sel.indexOf(id);
          if (i >= 0) s.sel.splice(i, 1);
          else if (s.sel.length < maxRefs) s.sel.push(id);
          else { toast('MiniMax H3 supports at most ' + maxRefs + ' reference images', 'err'); return; }
          ctl.redraw();
        }));
      }
    },
    middleHtml: s =>
      '<div class="sheetKeepRows">' + s.sel.map((id, i) => {
        const m = mediaById(id);
        return '<div class="sheetKeepRow"><img src="' + esc(mediaUrl(m)) + '" alt="" loading="lazy" decoding="async"><div class="sheetKeepBody">' +
          '<small>REF ' + (i + 1) + ' · keep / ignore note</small>' +
          '<input class="txt" data-sheet-keep="' + esc(id) + '" value="' + esc(s.keepNotes[id] || '') + '" placeholder="keep the coat, ignore the background"></div>' +
          '<button class="sheetKeepX" data-sheet-drop="' + esc(id) + '" title="Remove this reference">×</button></div>';
      }).join('') + '</div>' +
      '<div class="characterGalleryHead"><span>Generation settings</span></div>' +
      '<div class="recipeCards">' + sheetRecipes.recipes.map(r =>
        '<button class="recipeCard ' + (s.recipe === r.id ? 'on' : '') + '" data-sheet-recipe="' + esc(r.id) + '">' +
        '<strong>' + esc(r.name) + '</strong><small>' + esc(r.tagline) + '</small></button>').join('') + '</div>' +
      '<div class="sheetSettings">' +
      '<div class="field"><label>Style </label>' +
      '<select id="sheetCStyle" class="txt">' + sheetRecipes.styles.map(x =>
        '<option value="' + esc(x.id) + '"' + (s.style === x.id ? ' selected' : '') + '>' + esc(x.label || x.name) + '</option>').join('') + '</select></div>' +
      '<div class="field"><label>Quality </label>' +
      '<select id="sheetCQuality" class="txt"><option value="balanced"' + (s.quality === 'balanced' ? ' selected' : '') + '>Balanced</option><option value="high"' + (s.quality === 'high' ? ' selected' : '') + '>High</option><option value="reference"' + (s.quality === 'reference' ? ' selected' : '') + '>Reference</option></select></div>' +
      '</div>' +
      '<div class="sheetSettings">' +
      '<div class="field"><label>Seed </label>' +
      '<input class="txt" type="number" id="sheetCSeed" value="' + s.seed + '"></div>' +
      '<div class="field"><label title="Denoising passes selected by the quality preset.">Steps</label>' +
      '<input class="txt" type="number" id="sheetCSteps" value="' + s.steps + '" min="1" max="60" readonly></div>' +
      '</div>',
    bindMiddle: (box, s, ctl) => {
      $$('[data-sheet-keep]', box).forEach(inp => inp.addEventListener('input', () => { s.keepNotes[inp.dataset.sheetKeep] = inp.value; }));
      $$('[data-sheet-drop]', box).forEach(b => b.addEventListener('click', () => {
        const i = s.sel.indexOf(b.dataset.sheetDrop);
        if (i >= 0) s.sel.splice(i, 1);
        ctl.redraw();
      }));
      $$('[data-sheet-recipe]', box).forEach(b => b.addEventListener('click', () => { s.recipe = b.dataset.sheetRecipe; ctl.redraw(); }));
      $('#sheetCStyle').addEventListener('change', e => { s.style = e.target.value; });
      $('#sheetCQuality').addEventListener('change', e => {
        s.quality = e.target.value;
        s.steps = ({ balanced: 20, high: 30, reference: 50 })[e.target.value] || 30;
        $('#sheetCSteps').value = s.steps;
      });
      $('#sheetCSeed').addEventListener('input', e => { s.seed = parseInt(e.target.value, 10) || 42; });
    },
    actionsHtml: () =>
      '<div class="sheetActions"><button class="btn ghost" id="sheetCCancel">Cancel</button><button class="btn primary" id="sheetCGo">Compose character</button></div>',
    bindActions: (box, s, ctl) => {
      $('#sheetCCancel').addEventListener('click', ctl.close);
      $('#sheetCGo').addEventListener('click', async () => {
        if (!s.sel.length) { toast('Select at least one reference image before composing', 'err'); return; }
        if (s.sel.some(id => !mediaById(id))) { toast('A selected reference is no longer in the media bin', 'err'); return; }
        try {
          await api('/api/sheets', { method: 'POST', body: {
            name: s.draftName.trim() || 'Character', identity: s.draftIdentity.trim(),
            references: s.sel.map(id => ({ mediaId: id, keep: s.keepNotes[id] || '' })),
            recipe: s.recipe, style: s.style, steps: s.steps, seed: s.seed } });
          ctl.close();
          setInspectorTab('cast');
          toast('Composing ' + (s.draftName.trim() || 'character') + ' \u2014 the orbit lands in the media bin when ready', 'ok');
          refresh();
        } catch (e) { toast(e.message, 'err'); }
      });
    }
  });
}
function mediaCardHtml(m, o) {
  o = o || {};
  const unavailable = !m.src || m.status === 'queued' || m.status === 'running' || m.status === 'error';
  const inner = unavailable
    ? '<span class="pickerMediaState">' + (m.status === 'error' ? 'Unavailable' : 'Preparing media…') + '</span>'
    : m.kind === 'image' ? '<img src="' + esc(mediaUrl(m)) + '" alt="" loading="lazy" decoding="async">'
    : m.thumb ? '<img src="' + esc(mediaPathUrl(m.thumb)) + '" alt="" loading="lazy" decoding="async">'
    : '<video src="' + esc(mediaUrl(m)) + '" muted preload="metadata"></video>';
  const tag = o.interactive === false ? 'div' : 'button';
  const data = o.interactive === false ? '' : ' data-media-card="' + esc(m.id) + '"';
  const action=o.folderAction?'<button class="folderMediaAction" data-folder-media-action="'+esc(m.id)+'" type="button">'+esc(o.folderAction)+'</button>':'';
  return '<' + tag + ' class="sourcePickerCard ' + (o.picked ? 'on' : '') + '"' + data + '>' +
    '<span class="sourceThumb">' + inner + (o.tag ? '<em>' + esc(o.tag) + '</em>' : '') + action + '</span>' +
    '<span class="sourceMeta"><strong>' + esc(m.name) + '</strong>' +
    (o.sub ? '<small>' + esc(o.sub) + '</small>' : '') + '</span></' + tag + '>';
}

function openFolderComposer() {
  const st = { sel: [], draftName: '', draftDesc: '', q: '',browserFolder:'' };
  composerSheetTemplate({
    id: 'folderC', mode: 'folder',
    title: 'New folder', subtitle: '',
    state: () => st,
    topHtml: () =>
      '<label class="castIdentityLabel">Name</label>' +
      '<input id="folderCName" class="txt" value="" placeholder="Folder name">' +
      '<label class="castIdentityLabel">Description <small>Optional note shown on the folder tile.</small></label>' +
      '<textarea id="folderCDesc" class="txt" rows="2" placeholder="What belongs in here\u2026"></textarea>',
    bindTop: box => {
      $('#folderCName').addEventListener('input', e => { st.draftName = e.target.value; });
      $('#folderCDesc').addEventListener('input', e => { st.draftDesc = e.target.value; });
    },
    gallery: {folderAware:true,columns:3,folderItems:()=>state.media||[],
      heading: () => 'Move into this folder',
      small: s => s.sel.length + ' selected',
      items: () => state.media || [],
      matches: (m, q) => (m.name || '').toLowerCase().includes(q),
      searchPlaceholder: 'Search media',
      queryKey: 'q',
      gridHtml: (m, s) => mediaCardHtml(m, {
        picked: s.sel.includes(m.id), tag: m.kind === 'image' ? 'Img' : 'Vid',
        sub: (m.folder || '') !== '' ? m.folder : ''
      }),
      emptyText: (s, has) => has ? 'No media matches your search.' :
        'The media bin is empty \u2014 import something first.',
      bindGrid: (box, s, ctl) => {
        $$('[data-media-card]', box).forEach(b => b.addEventListener('click', () => {
          const id = b.dataset.mediaCard, i = st.sel.indexOf(id);
          if (i >= 0) st.sel.splice(i, 1); else st.sel.push(id);
          b.classList.toggle('on', st.sel.includes(id));
          $('.characterGalleryHead small', box).textContent = st.sel.length + ' selected';
        }));
      }
    },
    actionsHtml: () =>
      '<div class="sheetActions"><button class="btn ghost" id="folderCCancel">Cancel</button><button class="btn primary" id="folderCGo">Create folder</button></div>',
    bindActions: (box, s, ctl) => {
      $('#folderCCancel').addEventListener('click', ctl.close);
      $('#folderCGo').addEventListener('click', async () => {
        if (!st.draftName.trim()) { toast('Give the folder a name', 'err'); return; }
        try {
          const r = await api('/api/media/folders/create', { method: 'POST', body: {
            name: st.draftName.trim(), parent: '', description: st.draftDesc.trim(), ids: st.sel } });
          ctl.close();
          mediaFolder = r.path || ''; mediaQuery = '';
          const si = $('#mediaSearch'); if (si) si.value = '';
          toast(st.sel.length ? 'Folder created with ' + st.sel.length + ' item' + (st.sel.length > 1 ? 's' : '') : 'Folder created', 'ok');
          refresh();
        } catch (e) { toast(e.message, 'err'); }
      });
    }
  });
}

function openEditFolderSheet() {
  if (!mediaFolder) return;
  let armed = false, armTimer = null;
  const st = {
    path: mediaFolder,
    desc: ((state.mediaFolderMeta || {})[mediaFolder] || {}).description || '',
    q: ''
  };
  composerSheetTemplate({
    id: 'folderE', mode: 'editFolder',
    title: 'Edit folder',
    subtitle: 'Update this folder and review the media currently stored inside it.',
    state: () => st,
    topHtml: s =>
      '<label class="castIdentityLabel">Name</label>' +
      '<input id="folderEName" class="txt" value="' + esc(s.path) + '" placeholder="Folder name">' +
      '<label class="castIdentityLabel">Description <small>Optional note shown on the folder tile.</small></label>' +
      '<textarea id="folderEDesc" class="txt" rows="2" placeholder="What belongs in here\u2026">' + esc(s.desc) + '</textarea>',
    gallery: {
      heading: () => 'Contents',
      small: s => (state.media || []).filter(m => (m.folder || '') === s.path).length + ' items',
      items: s => (state.media || []).filter(m => (m.folder || '') === s.path),
      matches: (m, q) => (m.name || '').toLowerCase().includes(q),
      searchPlaceholder: 'Search contents',
      wrapId: 'folderEditGridWrap', queryKey: 'q',
      gridHtml: m => mediaCardHtml(m, {
        interactive: false, tag: m.kind==='image'?'Image':'Video', folderAction:'Delete media',
        sub: m.kind === 'video' && m.duration ? fmtDur(m.duration) : 'Stored in this folder'
      }),
      emptyText: (s, has) => has ? 'No items match your search.' : 'This folder is empty.',
      bindGrid: (box,s,ctl) => $$('[data-folder-media-action]',box).forEach(button=>button.addEventListener('click',async()=>{
        const m=mediaById(button.dataset.folderMediaAction);if(!m)return;
        try{
          if(!confirm('Delete "'+m.name+'" permanently?'))return;await api('/api/media/'+m.id,{method:'DELETE'});toast('Deleted '+m.name,'ok');
          await refresh();ctl.redraw();
        }catch(error){toast(error.message,'err');}
      }))
    },
    actionsHtml: () =>
      '<div class="sheetActions"><button class="btn ghost" id="folderEDelete">Delete folder</button><button class="btn primary" id="folderESave">Save changes</button></div>',
    bindActions: (box, s, ctl) => {
      $('#folderESave').addEventListener('click', async () => {
        const name = $('#folderEName').value.trim();
        if (!name) { toast('Give the folder a name', 'err'); return; }
        try {
          const r = await api('/api/media/folders/update', { method: 'POST', body: {
            path: s.path, name, description: $('#folderEDesc').value.trim() } });
          ctl.close();
          mediaFolder = r.path || '';
          toast('Folder updated', 'ok');
          refresh();
        } catch (e) { toast(e.message, 'err'); }
      });
      const del = $('#folderEDelete');
      del.addEventListener('click', async () => {
        if (!armed) {
          armed = true;
          del.textContent = 'Click again to confirm';
          del.classList.add('dangerArmed');
          armTimer = setTimeout(() => { armed = false; del.textContent = 'Delete folder'; del.classList.remove('dangerArmed'); }, 4000);
          return;
        }
        clearTimeout(armTimer);
        try {
          await api('/api/media/folders/delete', { method: 'POST', body: { path: s.path } });
          ctl.close();
          mediaFolder = ''; mediaQuery = '';
          const si = $('#mediaSearch'); if (si) si.value = '';
          toast('Folder deleted \u2014 its items are back in All media', 'ok');
          refresh();
        } catch (e) { toast(e.message, 'err'); }
      });
    }
  });
}

async function openAddToFolderSheet() {
  if (!mediaFolder) return;
  const st = { sel: [], q: '',browserFolder:'' };
  composerSheetTemplate({
    id: 'addC', mode: 'addToFolder',
    title: 'Add media to "' + mediaFolder + '"',
    subtitle: 'Choose existing media. Folder membership changes without creating another media item.',
    state: () => st,
    topHtml: () => '',
    gallery: {folderAware:true,columns:3,folderItems:()=>state.media||[],
      heading: () => 'Available media',
      small: s => s.sel.length + ' selected',
      items: () => (state.media || []).filter(m => (m.folder || '') !== mediaFolder),
      matches: (m, q) => (m.name || '').toLowerCase().includes(q),
      searchPlaceholder: 'Search media',
      wrapId: 'folderAddGridWrap', queryKey: 'q',
      gridHtml: (m, s) => mediaCardHtml(m, { picked: s.sel.includes(m.id), tag: m.kind === 'image' ? 'Img' : 'Vid', sub:(m.folder||'All media') }),
      emptyText: (s, has) => has ? 'No media matches your search.' : 'Every media item is already in this folder.',
      bindGrid: (box, s, ctl) => {
        $$('[data-media-card]', box).forEach(b => b.addEventListener('click', () => {
          const id = b.dataset.mediaCard, i = st.sel.indexOf(id);
          if (i >= 0) st.sel.splice(i, 1); else st.sel.push(id);
          b.classList.toggle('on', st.sel.includes(id));
          $('.characterGalleryHead small', box).textContent = st.sel.length + ' selected';
        }));
      }
    },
    actionsHtml: () =>
      '<div class="sheetActions"><button class="btn ghost" id="addCCancel">Cancel</button><button class="btn primary" id="addCGo">Add to folder</button></div>',
    bindActions: (box, s, ctl) => {
      $('#addCCancel').addEventListener('click', ctl.close);
      $('#addCGo').addEventListener('click', async () => {
        if (!st.sel.length) { toast('Select at least one file to add to this folder', 'err'); return; }
        try {
          const moved=await mediaMoveTo(st.sel,mediaFolder);if(!moved)return;
          ctl.close();
          toast('Added ' + st.sel.length + ' item' + (st.sel.length > 1 ? 's' : '') + ' to "' + mediaFolder + '"', 'ok');
          refresh();
        } catch (e) { toast(e.message, 'err'); }
      });
    }
  });
}
function sheetDraftCard(sh) {
  const card = div('sheetDraft');
  const head = div('sheetDraftHead');
  const nm = div('sheetDraftName'); nm.textContent = '✦ ' + (sh.name || 'Character');
  head.appendChild(nm);
  const x = document.createElement('button'); x.className = 'castx'; x.textContent = '×'; x.title = 'Stop and discard this sheet';
  x.addEventListener('click', async e => {
    e.stopPropagation();
    try { await api('/api/sheets/' + sh.id, { method: 'DELETE' }); delete sheetSel[sh.id]; refresh(); }
    catch (err) { toast(err.message, 'err'); }
  });
  head.appendChild(x);
  card.appendChild(head);

  if (sh.status === 'ready') {
    if (!sheetSel[sh.id]) sheetSel[sh.id] = new Set((sh.frames || []).map(f => f.mediaId));
    const strip = div('frameStrip');
    for (const f of (sh.frames || [])) {
      const m = mediaById(f.mediaId); if (!m) continue;
      const chip = document.createElement('button');
      chip.className = 'frameChip' + (sheetSel[sh.id].has(f.mediaId) ? ' on' : '');
      chip.title = f.label;
      const im = document.createElement('img'); im.src = mediaUrl(m); im.alt = f.label;
      const lab = document.createElement('span'); lab.textContent = f.label;
      chip.appendChild(im); chip.appendChild(lab);
      chip.addEventListener('click', () => {
        const s = sheetSel[sh.id];
        if (s.has(f.mediaId)) s.delete(f.mediaId); else s.add(f.mediaId);
        chip.classList.toggle('on');
        updateFoot();
      });
      strip.appendChild(chip);
    }
    card.appendChild(strip);
    const foot = div('sheetDraftFoot');
    const count = div('d'); count.style.cssText = 'font-size:11.5px;color:var(--muted)';
    const updateFoot = () => { count.textContent = sheetSel[sh.id].size + ' of ' + Math.min(sh.frames.length, 9) + ' views selected'; saveBtn.disabled = !sheetSel[sh.id].size; };
    const redo = document.createElement('button'); redo.className = 'btn ghost'; redo.textContent = 'Redo spin';
    redo.addEventListener('click', async () => {
      try { await api('/api/sheets/' + sh.id + '/generate', { method: 'POST' }); toast('Recomposing ' + (sh.name || 'character'), 'ok'); refresh(); }
      catch (err) { toast(err.message, 'err'); }
    });
    const saveBtn = document.createElement('button'); saveBtn.className = 'btn primary'; saveBtn.textContent = 'Save to cast';
    saveBtn.addEventListener('click', async () => {
      if(saveBtn.disabled||saveBtn.getAttribute('aria-busy')==='true')return;
      saveBtn.setAttribute('aria-busy','true');saveBtn.disabled=true;saveBtn.textContent='Saving…';
      try {
        const c = await api('/api/sheets/' + sh.id + '/save', { method: 'POST', body: {
          name: sh.name, description: sh.identity,
          images: (sh.frames || []).filter(f => sheetSel[sh.id].has(f.mediaId)).map(f => f.mediaId) } });
        selChars.add(c.id);
        delete sheetSel[sh.id];
        // Remove the completed draft immediately. The server has already
        // converted it into Cast; waiting for the next poll can briefly render
        // both structures and makes the Cast panel jump or overlap.
        state.sheets = (state.sheets || []).filter(sheet => sheet.id !== sh.id);
        state.characters = [...(state.characters || []).filter(character => character.id !== c.id), c];
        renderCast();
        toast(c.name + ' joined the cast (' + c.images.length + ' refs)', 'ok');
        await refresh();
      } catch (err) { toast(err.message, 'err');saveBtn.removeAttribute('aria-busy');saveBtn.disabled=false;saveBtn.textContent='Save to cast'; }
    });
    foot.appendChild(count); foot.appendChild(redo); foot.appendChild(saveBtn);
    card.appendChild(foot);
    updateFoot();
  } else if (sh.status === 'error') {
    const err = div('sheetDraftErr'); err.textContent = sh.error || 'Generation failed.';
    card.appendChild(err);
    const foot = div('sheetDraftFoot');
    const retry = document.createElement('button'); retry.className = 'btn ghost'; retry.textContent = 'Retry';
    retry.addEventListener('click', async () => {
      try { await api('/api/sheets/' + sh.id + '/generate', { method: 'POST' }); refresh(); }
      catch (err2) { toast(err2.message, 'err'); }
    });
    foot.appendChild(retry);
    card.appendChild(foot);
  } else {
    const p = sh.progress || {};
    const line = div('sheetDraftProg');
    const pct = p.total > 1 ? Math.round(100 * (p.completed || 0) / p.total) : 0;
    line.innerHTML = '<span>' + esc(p.phase || (sh.status === 'queued' ? 'queued' : 'preparing')) + '</span>' +
      '<i><b style="width:' + pct + '%"></b></i>';
    card.appendChild(line);
  }
  return card;
}


/* ---------------- header ---------------- */
function renderHeader() {
  // canvas picker
  const cp = $('#canvasPick'); cp.innerHTML = '';
  const opts = [[768, 768, '1:1'], [768, 1344, '9:16'], [1344, 768, '16:9']];
  for (const [w, h, lab] of opts) {
    const b = document.createElement('button'); b.textContent = lab;
    if ((state.canvas.width === state.canvas.height && w === h) ||
        (state.canvas.width < state.canvas.height && w < h) ||
        (state.canvas.width > state.canvas.height && w > h)) b.classList.add('on');
    b.addEventListener('click', () => setProjectAspect(lab));
    cp.appendChild(b);
  }
  // export enabled
  $('#exportBtn').disabled = timelineEnd() <= 0;
  // project name
  if (document.activeElement !== $('#projectName')) $('#projectName').value = state.name;
}

/* ---------------- projects gallery ---------------- */
function coverUrl(slug) { return '/api/projects/' + encodeURIComponent(slug) + '/cover'; }

function renderGallery() {
  const grid = $('#galleryGrid');
  if (!grid) return;
  const query = ($('#projectSearch') && $('#projectSearch').value || '').toLowerCase();
  const projects = ((state && state.projects) || []).filter(p => (p.name || '').toLowerCase().includes(query)).slice();
  projects.sort(projectSort === 'name'
    ? (a,b)=>(a.name||'').localeCompare(b.name||'',undefined,{sensitivity:'base'})
    : projectSort === 'created'
      ? (a,b)=>(b.created||0)-(a.created||0)||(b.updated||0)-(a.updated||0)
      : (a,b)=>(b.updated||0)-(a.updated||0));
  // The poll re-renders every 1.5s; rebuilding identical cards would refetch
  // the cover images and make the whole library tab blink. Skip when nothing
  // visible changed.
  const sig = JSON.stringify(projects.map(p => [p.slug, p.name, p.created, p.updated, p.active])) + '|' + query + '|' + projectSort;
  if (grid.dataset.sig === sig) return;
  grid.dataset.sig = sig;
  grid.innerHTML = '';
  if (!projects.length) {
    const e = div('gempty');
    e.innerHTML = '<div class="glyph">▦</div><h2>No projects yet</h2><p>Create your first project to start editing.</p>';
    grid.appendChild(e);
    return;
  }
  for (const p of projects) {
    const card = div('hubCard gcard' + (p.active ? ' current' : ''));
    // cover
    const cover = div('hubThumb gcover');
    const img = document.createElement('img');
    img.loading = 'lazy';
    img.alt = '';
    img.src = coverUrl(p.slug);
    img.onerror = () => { img.style.display = 'none'; cover.classList.add('placeholder'); };
    cover.appendChild(img);
    if (p.active) { const b = div('gbadge'); b.textContent = 'Active'; cover.appendChild(b); }
    card.appendChild(cover);
    // meta
    const meta = div('hubMeta gmeta');
    const name = document.createElement('h3'); name.className = 'gname'; name.textContent = p.name || 'Untitled';
    const date = div('gdate'); date.textContent = (projectSort === 'created' ? 'Created ' : 'Modified ') + fmtDate(projectSort === 'created' ? p.created : p.updated);
    meta.appendChild(name); meta.appendChild(date);
    card.appendChild(meta);
    // single, quiet destructive affordance; project name is editable inside the project
    const del = document.createElement('button'); del.className = 'projectDelete'; del.innerHTML = '<span aria-hidden="true">×</span>'; del.title = 'Delete project'; del.setAttribute('aria-label', 'Delete ' + (p.name || 'project'));
    del.addEventListener('click', (e) => { e.stopPropagation(); deleteProject(p); });
    card.appendChild(del);
    card.addEventListener('click', () => openProject(p));
    grid.appendChild(card);
  }
}

function openGallery() { setHubView('projects'); }
function closeGallery() { setHubView('editor'); }

function openProject(p) {
  if (p.active) { closeGallery(); return; }
  api('/api/projects/switch', { method: 'POST', body: { slug: p.slug } })
    .then(() => {
      sel = null; playTime = 0; selChars = new Set(); selRefs = new Set(); selectedCharRefs = new Map(); selCharsInitialized = false;
      Object.keys(videoEls).forEach(k => { videoEls[k].remove(); delete videoEls[k]; });
      Object.keys(audioEls).forEach(k => { if(audioGains[k])audioGains[k].disconnect();delete audioGains[k];audioEls[k].remove(); delete audioEls[k]; });
      closeGallery();
      refresh();
    })
    .catch(e => toast(e.message, 'err'));
}

function newProject() {
  if ($('#newProjectDialog')) return;
  const dialog = document.createElement('dialog');
  dialog.id = 'newProjectDialog';
  dialog.setAttribute('aria-labelledby', 'newProjectTitle');
  dialog.innerHTML = '<form><h2 id="newProjectTitle">New project</h2><label for="newProjectName">Project name</label><input class="txt" id="newProjectName" name="name" value="Untitled" maxlength="160" autocomplete="off"><p class="newProjectError" role="alert"></p><div class="newProjectActions"><button class="btn" type="button">Cancel</button><button class="btn primary" type="submit">Create project</button></div></form>';
  document.body.appendChild(dialog);
  const form = dialog.querySelector('form'), input = dialog.querySelector('input');
  const cancel = dialog.querySelector('[type="button"]'), submit = dialog.querySelector('[type="submit"]');
  let saving = false;
  dialog.addEventListener('close', () => { dialog.remove(); $('#galleryNew').focus(); });
  dialog.addEventListener('cancel', e => { if (saving) e.preventDefault(); });
  dialog.addEventListener('keydown', e => e.stopPropagation());
  cancel.addEventListener('click', () => dialog.close());
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (saving) return;
    saving = true; submit.disabled = cancel.disabled = input.disabled = true;
    submit.textContent = 'Creating…';
    try {
      await api('/api/projects', { method: 'POST', body: { name: input.value.trim() || 'Untitled' } });
      sel = null; playTime = 0; selChars = new Set(); selRefs = new Set(); selectedCharRefs = new Map(); selCharsInitialized = false;
      Object.keys(videoEls).forEach(k => { videoEls[k].remove(); delete videoEls[k]; });
      Object.keys(audioEls).forEach(k => { if(audioGains[k])audioGains[k].disconnect();delete audioGains[k];audioEls[k].remove(); delete audioEls[k]; });
      dialog.close(); closeGallery();
      await refresh();
    } catch (error) {
      dialog.querySelector('.newProjectError').textContent = error.message || 'Could not create the project. Please try again.';
      saving = false; submit.disabled = cancel.disabled = input.disabled = false;
      submit.textContent = 'Create project'; input.focus();
    }
  });
  dialog.showModal(); input.focus(); input.select();
}

function renameProject(p) {
  const name = prompt('Rename project', p.name);
  if (name === null || !name.trim()) return;
  api('/api/projects/' + encodeURIComponent(p.slug), { method: 'PUT', body: { name: name.trim() } })
    .then(() => { renderGallery(); refresh(); })
    .catch(e => toast(e.message, 'err'));
}

function deleteProject(p) {
  if (!confirm('Delete "' + (p.name || 'Untitled') + '"? This removes its media and cannot be undone.')) return;
  api('/api/projects/' + encodeURIComponent(p.slug), { method: 'DELETE' })
    .then(() => { renderGallery(); refresh(); })
    .catch(e => toast(e.message, 'err'));
}

/* ---------------- split / freeze / zoom ---------------- */
function splitAtPlayhead() {
  // Split the selected clip when it intersects the playhead. With overlapping
  // video and detached-audio lanes, choosing the first clip would silently
  // split a different lane and make the waveform appear out of sync.
  const clips = [];
  for (const t of state.tracks) for (const c of t.clips) clips.push(c);
  let target = sel&&sel.type==='clip'?findClip(sel.id):null;
  if(target){const d=clipDuration(target);if(playTime<target.start||playTime>=target.start+d)target=null;}
  for (const c of clips) {
    if(target)break;
    const d = clipDuration(c);
    if (playTime >= c.start && playTime < c.start + d) { target = c; break; }
  }
  if (!target) { toast('No clip under the playhead', 'err'); return; }
  const tr = trackOfClip(target);
  const localIn = playTime - target.start;
  const newIn = clipSourceTime(target,localIn);
  // left keeps [in, newIn], right is a new clip [newIn, out]
  const leftOut = target.out,originalDuration=Math.max(.05,clipDuration(target)),splitRatio=clamp(localIn/originalDuration,.0001,.9999),[leftKeyframes,rightKeyframes]=splitTransformKeyframes(target,splitRatio),clone=value=>value==null?value:JSON.parse(JSON.stringify(value));
  const leftLayers=[],rightLayers=[];
  for(const layer of target.transformLayers||[]){const [left,right]=splitTransformKeyframes(transformLayerClip(target,layer),splitRatio);leftLayers.push({...clone(layer),keyframes:left});rightLayers.push({...clone(layer),keyframes:right});}
  target.out = newIn;target.keyframes=leftKeyframes;target.transformLayers=leftLayers;
  const right = { id: null, mediaId: target.mediaId, start: playTime, in: newIn, out: leftOut,
    captionSourceId:target.captionSourceId||target.id,subtitles:!!target.subtitles,speed:clone(target.speed),zoom: target.zoom,position:clone(target.position),motion:clone(target.motion),keyframes:rightKeyframes,transformLayers:rightLayers,blur:clone(target.blur),mask:clone(target.mask),color:clone(target.color),audioFade:clone(target.audioFade),audioProcessing:clone(target.audioProcessing),volume:target.volume,transition:clone(target.transition)||{type:'cut',dur:0},muted:target.muted,detached:target.detached };
  const {id:unusedId,mediaId,...rightFields}=right;
  editorTool('inspect').then(snapshot=>editorTool('apply',{revision:snapshot.revision,request_id:crypto.randomUUID(),operations:[
    {op:'update',clip_id:target.id,fields:{out:target.out,keyframes:leftKeyframes,transformLayers:leftLayers}},
    {op:'add',track_id:tr.id,media_id:mediaId,fields:rightFields}
  ]}))
    .then(() => { toast('Split clip', 'ok'); refresh(); })
    .catch(e => toast(e.message, 'err'));
}

function freezeAtPlayhead() {
  // find base-track clip under playhead
  const vtracks = state.tracks.filter(t => t.kind === 'video');
  const base = vtracks.slice().reverse().find(t => t.clips.length);
  if (!base) { toast('No video clip to freeze', 'err'); return; }
  let target = null;
  for (const c of base.clips) { const d = clipDuration(c); if (playTime >= c.start && playTime < c.start + d) { target = c; break; } }
  if (!target) { toast('No clip under the playhead', 'err'); return; }
  const at = clipSourceTime(target,playTime-target.start);
  api('/api/freeze', { method: 'POST', body: { mediaId: target.mediaId, at, dur: 1.5 } })
    .then(m => api('/api/clips', { method: 'POST', body: { trackId: base.id, mediaId: m.id, start: playTime, in: 0, out: 1.5, zoom: 1, transition: { type: 'cut', dur: 0 }, muted: false, detached: false } }))
    .then(() => { toast('Frame frozen', 'ok'); refresh(); })
    .catch(e => toast(e.message, 'err'));
}

function extractFrameAtPlayhead() {
  // Extraction is a snapshot operation. Stop the transport first so repeated
  // clicks use the frame currently visible under the playhead instead of
  // sampling slightly later playback positions while the request is sent.
  if (playing) pause();
  const captureTime = playTime;
  drawNow();
  // find the base-track clip under the playhead and pull that exact frame
  const vtracks = state.tracks.filter(t => t.kind === 'video');
  const base = vtracks.slice().reverse().find(t => t.clips.length);
  if (!base) { toast('No video clip on the timeline', 'err'); return; }
  let target = null;
  for (const c of base.clips) { const d = clipDuration(c); if (captureTime >= c.start && captureTime < c.start + d) { target = c; break; } }
  if (!target) { toast('No clip under the playhead', 'err'); return; }
  const at = clipSourceTime(target,captureTime-target.start);
  api('/api/frame', { method: 'POST', body: { mediaId: target.mediaId, at } })
    .then(m => { toast('Extracted frame at ' + at.toFixed(2) + 's', 'ok'); refresh(); })
    .catch(e => toast(e.message, 'err'));
}

function syncZoomUi() {
  const s = $('#zoomSlider'); if (s) { s.value = pxPerSec; s.style.setProperty('--zoom-fill', (((pxPerSec - 5) / (400 - 5)) * 100).toFixed(1) + '%'); }
  const v = $('#zoomVal'); if (v) { const zoom=pxPerSec/100; v.textContent=(zoom<0.1?zoom.toFixed(2):zoom.toFixed(1))+'×'; }
}
function setZoom(px) {
  const scroll=$('#tlScroll'),oldPx=pxPerSec;
  // Preserve the playhead's viewport position while the timeline scale
  // changes. This makes zoom expand/contract around the frame being edited
  // instead of around the timeline's left edge.
  const playheadScreenX=scroll?LANE_OFFSET+playTime*oldPx-scroll.scrollLeft:null;
  pxPerSec = clamp(+px || 100, 5, 400);
  syncZoomUi();
  renderTimeline();
  if(scroll&&Number.isFinite(playheadScreenX)){
    const desired=LANE_OFFSET+playTime*pxPerSec-playheadScreenX;
    scroll.scrollLeft=clamp(desired,0,Math.max(0,scroll.scrollWidth-scroll.clientWidth));
  }
  saveProjectLayout();
}
function zoomTimeline(dir) {
  setZoom(pxPerSec * (dir > 0 ? 1.25 : 0.8));
}

/* ---------------- export ---------------- */
/* Subtitle choices belong to the export, and appear only when there is something to choose. */
function exportHasWords(){return state.tracks.some(t=>!(t.muted&&t.kind==='video')&&t.clips.some(c=>c.subtitles&&mediaById(c.mediaId)?.transcript?.words?.length));}
function exportHasText(){return exportHasWords()||captionView.cues.some(cue=>!cue.hidden&&cue.text);}
function closeExportMenu(){const menu=$('#exportMenu');if(!menu||menu.hidden)return;menu.hidden=true;$('#exportBtn').setAttribute('aria-expanded','false');}
async function saveSubtitleFile(format){
  const result=await editorTool('subtitles',{format}),url=URL.createObjectURL(new Blob([result.text],{type:'text/plain;charset=utf-8'})),link=document.createElement('a');
  link.href=url;link.download=(state.name||'subtitles')+'.'+format;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function openExportMenu(){
  if(!exportHasText()){doExport();return;}
  const menu=$('#exportMenu'),button=$('#exportBtn');
  if(!menu.hidden){closeExportMenu();return;}
  menu.replaceChildren();
  if(exportHasWords()){
    let burn=!!state.subtitle_burn_in;
    const row=toggleRow('Burn subtitles into the video',burn,async enabled=>{burn=enabled;help.textContent=text();try{await editorTool('burn-in',{enabled});state.subtitle_burn_in=enabled;}catch(error){toast(error.message,'err');}});
    const help=document.createElement('p'),text=()=>burn?'Everyone sees them, and they cannot be turned off.':'Viewers can turn them on in their player.';help.textContent=text();
    menu.append(row,help);
  }
  const files=div('exportFiles'),label=document.createElement('span');label.textContent='Subtitle file';
  files.append(label,...['srt','vtt'].map(format=>toolButton(format.toUpperCase(),()=>saveSubtitleFile(format))));menu.appendChild(files);
  const go=document.createElement('button');go.type='button';go.className='btn primary';go.id='exportNow';go.textContent='Export video';go.addEventListener('click',()=>{closeExportMenu();doExport();});menu.appendChild(go);
  menu.hidden=false;button.setAttribute('aria-expanded','true');go.focus();
}
function doExport() {
  const btn = $('#exportBtn'); btn.disabled = true; btn.textContent = 'Exporting…';
  const startedAt = Date.now();
  postPluginEvent({ name: 'export.started', project: state ? { slug: state.slug, name: state.name } : null });
  api('/api/export', { method: 'POST' })
    .then(r => { btn.textContent = 'Export'; btn.disabled = timelineEnd() <= 0; toast('Export ready', 'ok'); postPluginEvent({ name: 'export.completed', elapsedSeconds: Math.round((Date.now() - startedAt) / 1000), url: r.url, project: state ? { slug: state.slug, name: state.name } : null }); const a = document.createElement('a'); a.href = r.url; a.download = decodeURIComponent((r.url||'').split('/').pop()||'OpenMagia-export.mp4'); document.body.appendChild(a); a.click(); a.remove(); })
    .catch(e => { toast('Export failed: ' + e.message, 'err'); postPluginEvent({ name: 'export.failed', error: e.message || String(e), elapsedSeconds: Math.round((Date.now() - startedAt) / 1000), project: state ? { slug: state.slug, name: state.name } : null }); btn.textContent = 'Export'; btn.disabled = timelineEnd() <= 0; });
}

/* ---------------- guided Magia chat ---------------- */
const magiaChatSessions=new Map();
let storyboardCharacterForm=null;
const MAGIA_CHAT_IDEAS=[
 {title:'What can you do?',detail:'Explore the editing tools, in plain language.',message:'What can you do?'},
 {title:'Suggest an edit',detail:'Find a simple starting point for this timeline.',message:'What would you suggest for this edit?'},
 {title:'Add captions',detail:'Use dialogue or aligned song lyrics, then style them.',message:'Add editable captions to this video.'},
 {title:'Smooth the cuts',detail:'Help one shot flow into the next.',message:'Make the cuts smoother, without changing the color or pacing.'},
 {title:'Suggest a soundtrack',detail:'Use the saved scene direction to draft music.',message:'Suggest music for this video.'}
];
function magiaContextIdeas(){
 if(magiaWorkspace==='storyboard')return [{title:'Plan a social story',detail:'Short scenes with editable captions.',message:'Plan a 20-second social story with short captions.'},{title:'Music-led film',detail:'A scene plan and soundtrack direction.',message:'Plan a 30-second film with ambient music.'},{title:'Sketch storyboard',detail:'Review sketched frames before video generation.',message:'Create a 20-second sketch storyboard.'},{title:'What can you do?',detail:'Explore planning and production.',message:'What can you do in storyboard mode?'}];
 const ideas=MAGIA_CHAT_IDEAS.map(idea=>({...idea})),selected=timelineMagiaSelectedClip(),clips=selected?[selected]:state.tracks.filter(t=>t.kind==='video').flatMap(t=>t.clips);
 if(!state.tracks.some(t=>t.kind==='video'&&!t.muted&&t.clips.some(c=>!c.muted))&&state.tracks.some(t=>t.kind==='audio'&&t.clips.length))return [{title:'Plan visuals for this music',detail:'Create a storyboard while keeping your song.',message:'Create a new storyboard for a 30-second video for my existing music. Keep the current song.',workspace:'storyboard'},{title:'What can you do with audio?',detail:'Explore sound tools for this edit.',message:'What audio editing tools can you use?'},{title:'Even out the levels',detail:'Balance the sound in this edit.',message:'Even out audio levels.'}];
 if(clips.some(c=>(c.zoom??1)<.999||Math.abs(c.position?.x||0)>.01||Math.abs(c.position?.y||0)>.01))ideas[1]={title:'Match the framing',detail:'Center resized shots and fill the canvas.',message:'Harmonize the framing to fill the canvas.'};
 if(!clips.some(c=>mediaById(c.mediaId)?.generation?.prompt)&&!clips.length)ideas[ideas.length-1]={title:'Shape the picture',detail:'Explore color, framing and animation.',message:'What picture and animation tools can you use?'};
 return ideas;
}
function timelineMagiaSelectedClip(){const c=sel&&sel.type==='clip'?findClip(sel.id):null;return c&&trackOfClip(c)?c:null;}
function magiaChatSession(){
 if(!state)return null;const workspace=magiaWorkspace,key=state.slug+':'+workspace;
 if(!magiaChatSessions.has(key)){
  let saved={};try{saved=JSON.parse(sessionStorage.getItem('omMagiaChat:'+key)||(workspace==='timeline'?sessionStorage.getItem('omMagiaChat:'+state.slug):null)||'{}');}catch(_){}
  magiaChatSessions.set(key,{project:state.slug,workspace,characterContext:saved.characterContext||null,messages:saved.messages||[],pending:saved.pending||null,draft:saved.draft||'',edits:[],busy:false,mode:'guided',scope:workspace==='timeline'&&timelineMagiaSelectedClip()?'selected':'timeline'});
 }return magiaChatSessions.get(key);
}
function activeMagiaSession(session){return state?.slug===session.project&&magiaWorkspace===session.workspace;}
function saveMagiaChat(session){try{sessionStorage.setItem('omMagiaChat:'+session.project+':'+session.workspace,JSON.stringify({characterContext:session.characterContext||null,messages:session.messages.slice(-60),pending:session.pending,draft:session.draft||''}));}catch(_){} }
function magiaChatAdd(session,role,content,extra={}){session.messages.push({role,content,...extra});saveMagiaChat(session);if(activeMagiaSession(session))renderMagiaChat();}
function sendMagiaSuggestion(suggestion){if(suggestion.workspace&&suggestion.workspace!==magiaWorkspace){if(suggestion.workspace==='storyboard')openStoryboard();openTimelineMagia(suggestion.workspace);}return sendMagiaChat(suggestion.message);}

function magiaChatAction(label,action,className=''){const button=document.createElement('button');button.type='button';button.className=className;button.textContent=label;button.addEventListener('click',()=>Promise.resolve().then(()=>action()).catch(error=>toast(error.message,'err')));return button;}
function magiaChangeText(change){
 return String(change).replace(/^reframe .*/, 'Add gentle pan and zoom').replace(/^trim (.*)$/, 'Trim $1 from the end').replace(/−16 LUFS, −1.5 dBTP/,'Even audio levels (included in export)').replace(/^voice cleanup.*$/,'Reduce voice noise (included in export)').replace(/^audio edge fades$/,'Fade audio in and out').replace(/^warm color$/,'Warm the picture').replace(/^balanced color$/,'Balance the picture');
}
function renderMagiaChat(){
 const session=magiaChatSession(),host=$('#magiaChatBody');if(!session||!host)return;
 if(storyboardCharacterForm?.project===state?.slug&&storyboardCharacterForm.node.contains(document.activeElement))return;
 host.replaceChildren();host.classList.toggle('empty',!session.messages.length);
 if(!session.messages.length){
  const welcome=div('magiaChatWelcome');welcome.innerHTML='<span class="magiaChatSpark" aria-hidden="true"></span><h3>What would you like to change?</h3><p>Describe an idea, ask a question,<br>or let’s find a starting point together.</p>';
  if(session.workspace==='storyboard'){welcome.querySelector('h3').textContent='What would you like to make?';welcome.querySelector('p').textContent='Describe your video, or choose a starting point.';}
  welcome.querySelector('.magiaChatSpark').appendChild($('#timelineMagiaBtn svg').cloneNode(true));
  const ideas=div('magiaChatIdeas');for(const idea of magiaContextIdeas()){const button=magiaChatAction('',()=>sendMagiaSuggestion(idea),'magiaChatIdea');const title=document.createElement('strong'),detail=document.createElement('span');title.textContent=idea.title;detail.textContent=idea.detail;button.append(title,detail);ideas.appendChild(button);}welcome.appendChild(ideas);host.appendChild(welcome);
 }else{
  session.messages.forEach((message,index)=>{
   const row=div('magiaChatMessage '+message.role),bubble=div('magiaChatBubble');bubble.textContent=String(message.content).replace("Applied. You can keep editing, or reset these changes below.","Applied. Added to Magia edits.");row.appendChild(bubble);
   if(message.music_brief){const card=div('magiaMusicBrief'),copy=document.createElement('p');copy.textContent=message.music_brief.prompt;card.append(copy,magiaChatAction('Use this music draft',()=>useMagiaMusicBrief(message.music_brief),'btn primary'));row.appendChild(card);}
   if(message.proposal){
    const proposal=message.proposal,card=div('magiaChatProposal');const title=document.createElement('strong');title.textContent=proposal.label==='Add on-screen text'?'Add on-screen text':proposal.target;card.appendChild(title);
    const list=document.createElement('ul');for(const item of proposal.summary){const entry=document.createElement('li'),name=document.createElement('b'),description=document.createElement('span');name.textContent=item.clip;description.textContent=item.changes.map(magiaChangeText).join(' · ');entry.append(name,description);list.appendChild(entry);}card.appendChild(list);
    const isPending=session.pending?.id===proposal.id,record=session.edits.find(edit=>edit.id===proposal.id),actions=div('magiaChatProposalActions');
    if(isPending){const apply=magiaChatAction(proposal.label==='Add on-screen text'?'Add on-screen text':'Apply changes',()=>applyMagiaChat(proposal),'btn primary');apply.disabled=session.busy;const cancel=magiaChatAction('Not now',()=>{editorTool('chat-dismiss',{project:session.project,id:proposal.id}).catch(()=>{});session.pending=null;magiaChatAdd(session,'assistant','No changes applied. What would you like to try instead?',{suggestions:magiaContextIdeas().map(x=>({label:x.title,message:x.message,workspace:x.workspace}))});},'btn ghost');cancel.disabled=session.busy;actions.append(apply,cancel);}
    else{const status=document.createElement('span');status.textContent=record?'Applied · Added to Magia edits':'Earlier suggestion';actions.appendChild(status);if(record)actions.appendChild(magiaChatAction('Magia edits',openMagiaEdits,'btn ghost'));}card.appendChild(actions);row.appendChild(card);
   }
   if(index===session.messages.length-1&&message.suggestions?.length){const replies=div('magiaChatReplies');for(const suggestion of message.suggestions){const button=magiaChatAction(suggestion.label,()=>sendMagiaSuggestion(suggestion));button.disabled=session.busy;replies.appendChild(button);}row.appendChild(replies);}host.appendChild(row);
  });
 }
 renderProductionChatJobs(host);
 if(session.busy){const status=div('magiaChatThinking');status.setAttribute('role','status');const spinner=div('productionSpinner');spinner.setAttribute('aria-hidden','true');status.append(spinner,document.createTextNode(session.busyLabel||'Responding…'));host.appendChild(status);}
 $('#magiaChatSend').disabled=!!session.busy;$('#magiaChatInput').disabled=!!session.busy;$('#magiaChatScope').disabled=!!session.busy;
 renderMagiaChatEdits();if(session.messages.length)requestAnimationFrame(()=>host.scrollTop=host.scrollHeight);
}
let magiaEditsOpener=null,magiaEditsReturnToChat=false;
function closeMagiaEdits(){const sheet=$('#magiaEditsSheet');if(!sheet)return;sheet.classList.remove('on');sheet.setAttribute('aria-hidden','true');if(magiaEditsReturnToChat){const chat=$('#timelineMagiaSheet');chat.classList.add('on');chat.setAttribute('aria-hidden','false');}magiaEditsOpener?.focus({preventScroll:true});}
function openMagiaEdits(){
 magiaEditsOpener=document.activeElement;magiaEditsReturnToChat=$('#timelineMagiaSheet').classList.contains('on');
 $('#timelineMagiaSheet').classList.remove('on');$('#timelineMagiaSheet').setAttribute('aria-hidden','true');
 let sheet=$('#magiaEditsSheet');
 if(!sheet){
  sheet=div('');sheet.id='magiaEditsSheet';sheet.setAttribute('aria-hidden','true');
  sheet.innerHTML='<button class="sheetScrim" aria-label="Close Magia edits"></button><aside class="sheetPanel timelineMagiaPanel magiaChatPanel" role="dialog" aria-modal="true" aria-labelledby="magiaEditsTitle"><div class="sheetHead"><div><h2 id="magiaEditsTitle">Magia edits</h2><p>Review or reset applied changes.</p></div><button class="sheetClose" aria-label="Close Magia edits">×</button></div><div id="magiaEditsBody"></div></aside>';
  document.body.appendChild(sheet);
  sheet.querySelectorAll('.sheetScrim,.sheetClose').forEach(button=>button.addEventListener('click',closeMagiaEdits));
  sheet.addEventListener('keydown',event=>{
   if(event.key==='Escape'){event.stopPropagation();closeMagiaEdits();}
   if(event.key==='Tab'){const controls=[...sheet.querySelectorAll('button:not(:disabled)')].filter(node=>node.getClientRects().length),first=controls[0],last=controls.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}}
  });
 }
 sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');renderMagiaEditsSheet();sheet.querySelector('.sheetClose').focus();
}
function renderMagiaEditsSheet(){
 const host=$('#magiaEditsBody'),session=magiaChatSession();if(!host||!session)return;host.replaceChildren();
 if(!session.edits.length){const empty=document.createElement('p');empty.textContent='No applied Magia edits.';host.appendChild(empty);return;}
 const all=magiaChatAction('Reset all',()=>resetMagiaChat(null,true),'btn ghost');all.disabled=session.busy;host.appendChild(all);
 for(const edit of [...session.edits].reverse()){
  const row=div('magiaChatProposal'),label=document.createElement('strong');label.textContent=edit.label;row.appendChild(label);
  const details=div('magiaEditDetails');details.tabIndex=0;details.setAttribute('aria-label',edit.label+' details');
  for(const item of edit.summary||[]){const description=document.createElement('p');description.textContent=item.clip+': '+item.changes.join(', ');details.appendChild(description);}
  row.appendChild(details);
  const reset=magiaChatAction('Reset',()=>resetMagiaChat(edit.id),'btn ghost');reset.disabled=session.busy;reset.setAttribute('aria-label','Reset '+edit.label);row.appendChild(reset);host.appendChild(row);
 }
}
function renderMagiaChatEdits(){
 const session=magiaChatSession(),host=$('#magiaChatApplied');if(!session||!host)return;host.replaceChildren();host.hidden=!session.edits.length;
 if(session.edits.length)host.appendChild(magiaChatAction('Magia edits ('+session.edits.length+')',openMagiaEdits,'btn ghost'));
 renderMagiaEditsSheet();
}
async function loadMagiaChatEdits(session){const result=await editorTool('chat-edits',{project:session.project,workspace:session.workspace});session.edits=result.edits;if(result.local_available)session.mode='local';if(activeMagiaSession(session))renderMagiaChat();}
function openTimelineMagia(workspace){
 const previous=magiaChatSession();if(previous&&$('#timelineMagiaSheet').classList.contains('on')){previous.draft=$('#magiaChatInput').value;saveMagiaChat(previous);}
 magiaWorkspace=workspace==='storyboard'?'storyboard':'timeline';
 const session=magiaChatSession(),selected=timelineMagiaSelectedClip(),scope=$('#magiaChatScope');scope.options[0].disabled=!selected;scope.options[0].textContent=selected?((mediaById(selected.mediaId)||{}).name||'Selected clip'):'Selected clip';if(!selected)session.scope='timeline';if(sel?.type==='caption'){scope.options[0].disabled=false;scope.options[0].textContent='Selected caption';session.scope='selected';}scope.value=session.scope;
 if(magiaWorkspace==='storyboard'){scope.options[0].disabled=true;session.scope='timeline';scope.value='timeline';scope.options[1].textContent='Storyboard';}else scope.options[1].textContent='Whole edit';
 $('#magiaChatInput').value=session.draft||'';$('#magiaChatInput').placeholder=session.workspace==='storyboard'?'Describe the video you want to make…':'Ask anything about your edit…';$('#timelineMagiaTitle').nextElementSibling.textContent=session.workspace==='storyboard'?'Let’s plan your video.':'Let’s shape your edit.';
 const sheet=$('#timelineMagiaSheet');sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');renderMagiaChat();loadMagiaChatEdits(session).catch(error=>toast(error.message,'err'));
 // A suggestion dismissed elsewhere (or expired) no longer offers Apply here.
 if(session.pending)editorTool('chat-pending',{project:session.project}).then(result=>{if(session.pending&&!result.suggestions.some(item=>item.id===session.pending.id)){session.pending=null;saveMagiaChat(session);if(activeMagiaSession(session))renderMagiaChat();}}).catch(()=>{});
 requestAnimationFrame(()=>$('#magiaChatInput').focus({preventScroll:true}));
}
function closeTimelineMagia(){const sheet=$('#timelineMagiaSheet');sheet.classList.remove('on');sheet.setAttribute('aria-hidden','true');$('#timelineMagiaBtn').focus({preventScroll:true});}
async function sendMagiaChat(text){
 const session=magiaChatSession();if(!session||session.busy)return;const input=$('#magiaChatInput'),message=String(text??input.value).trim();if(!message)return;
 const prior=session.pending,selected=timelineMagiaSelectedClip(),history=session.messages.filter(m=>['user','assistant'].includes(m.role)).map(m=>({role:m.role,content:m.content})).slice(-10);
 session.pending=null;session.busy=true;session.busyLabel=/^(what|why|how|can|does|is|are)\b/i.test(message)?'Answering…':'Preparing a suggestion…';input.value='';session.draft='';magiaChatAdd(session,'user',message);
 try{const result=await editorTool('chat',{project:session.project,workspace:session.workspace,message,messages:history,character_context:session.characterContext||null,playhead:playTime,scope:session.scope,selected_caption_id:sel?.type==='caption'?sel.id:'',selected_clip_id:selected?.id||'',prior:prior?{options:prior.options,direction:prior.direction,adjustments:prior.adjustments}:null});session.pending=result.proposal||null;if(result.proposal){session.scope=result.proposal.scope;if(activeMagiaSession(session))$('#magiaChatScope').value=session.scope;}session.mode=result.mode;magiaChatAdd(session,'assistant',result.reply,{proposal:result.proposal,suggestions:result.suggestions,music_brief:result.music_brief});}
 catch(error){magiaChatAdd(session,'assistant',error.message+' Your timeline hasn’t been changed.',{suggestions:[{label:'Try again',message}]});}
 finally{session.busy=false;saveMagiaChat(session);if(activeMagiaSession(session)){renderMagiaChat();if($('#timelineMagiaSheet').classList.contains('on'))input.focus({preventScroll:true});}}
}
async function applyMagiaChat(proposal){
 const session=magiaChatSession();if(session.busy||session.pending?.id!==proposal.id)return;session.busy=true;session.busyLabel='Applying your changes…';renderMagiaChat();
 try{const previousCast=new Set((state.productionBoard?.cast||[]).map(person=>person.id));const applied=await editorTool('chat-apply',{project:session.project,id:proposal.id});session.pending=null;await refresh(true);await loadMagiaChatEdits(session);if(session.workspace==='storyboard'){
 const data=await editorTool('production-state');
 const character=data.board?.cast?.find(person=>!previousCast.has(person.id)&&!person.character_id);
 if(character){
  castReview={project:state.slug,boardId:data.board.id,ids:character.shot_ids,selected:new Set(character.shot_ids),includeMusic:false,sceneContent:new Map(data.board.scenes.map(shot=>[shot.id,castReviewSceneContent(shot)]))};
  productionView.data=data;
  magiaChatAdd(session,'assistant',character.name+' is assigned to scenes '+data.board.scenes.map((shot,index)=>character.shot_ids.includes(shot.id)?index+1:null).filter(Boolean).join(', ')+'. Next, generate the character reference image below, then approve it before regenerating scene previews.');
  return;
 }
}
if(proposal.production&&session.workspace==='storyboard'){session.busy=false;saveMagiaChat(session);closeTimelineMagia();openStoryboard();return;}if(applied.edit.jobs?.length){session.busyLabel='Processing media…';renderMagiaChat();const results=await Promise.all(applied.edit.jobs.map(job=>watchEditorJob(job,$('#magiaChatBody'))));for(const result of results)if(result?.url&&result.clip_id){const clip=findClip(result.clip_id);if(clip)colorPreviews.set(clip.id,{project:session.project,color:JSON.stringify(result.color||{}),url:result.url});}await refresh(true);}magiaChatAdd(session,'assistant',proposal.production?'Generation queued. You can follow it in Media, the timeline and storyboard. Your original takes stay available.':'Applied. Added to Magia edits.',{suggestions:[...(proposal.tasks?.some(t=>['transcribe','align-lyrics'].includes(t.action))?[{label:'Create editable captions',message:'Add editable captions to this video.'}]:[]),...(session.workspace==='storyboard'?[{label:'Suggest captions',message:'Suggest captions for this storyboard.'},{label:'What’s next?',message:'What can I do next with this storyboard?'}]:[{label:'What else would help?',message:'What else would you suggest?'},{label:'Work on the sound',message:'Help me improve the sound.'}])]});}
 catch(error){session.pending=null;magiaChatAdd(session,'assistant',error.message,{suggestions:[{label:'Refresh suggestion',message:proposal.direction}]});}
 finally{session.busy=false;saveMagiaChat(session);if(activeMagiaSession(session))renderMagiaChat();}
}
async function resetMagiaChat(id,all=false){
 const session=magiaChatSession();if(session.busy)return;session.busy=true;session.busyLabel='Restoring your settings…';renderMagiaChat();
 try{await editorTool('chat-reset',{project:session.project,id,all,workspace:session.workspace});session.pending=null;await refresh(true);await loadMagiaChatEdits(session);magiaChatAdd(session,'assistant',all?'Reset the applied Magia edits. Your original media is unchanged.':'Reset that Magia edit. Other edits have been kept.');}
 catch(error){magiaChatAdd(session,'assistant',error.message);}
 finally{session.busy=false;saveMagiaChat(session);if(activeMagiaSession(session))renderMagiaChat();}
}
function bindMagiaChat(){
 $('#magiaChatInput').addEventListener('input',()=>{const session=magiaChatSession();if(session){session.draft=$('#magiaChatInput').value;saveMagiaChat(session);}});
 $('#magiaChatNew').addEventListener('click',()=>{const session=magiaChatSession();if(session.busy)return;session.messages=[];session.pending=null;session.draft='';$('#magiaChatInput').value='';saveMagiaChat(session);$('.magiaChatMenu').open=false;renderMagiaChat();$('#magiaChatInput').focus();});
 $('#magiaChatConnect').addEventListener('click',()=>{closeTimelineMagia();setHubView('settings');requestAnimationFrame(()=>document.querySelector('.magiaAgentSettings')?.scrollIntoView({behavior:'smooth',block:'start'}));});
 $('#timelineMagiaClose').addEventListener('click',closeTimelineMagia);$('#timelineMagiaScrim').addEventListener('click',closeTimelineMagia);
 $('#magiaChatForm').addEventListener('submit',event=>{event.preventDefault();sendMagiaChat();});
 $('#magiaChatInput').addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();sendMagiaChat();}});
 $('#magiaChatScope').addEventListener('change',event=>{const session=magiaChatSession();session.scope=event.target.value;if(session.pending){session.pending=null;magiaChatAdd(session,'assistant','Changed the selection. Ask me for a new suggestion for this scope.');}else saveMagiaChat(session);});
 $('#timelineMagiaSheet').addEventListener('keydown',event=>{if(event.key!=='Tab')return;const controls=[...$('#timelineMagiaSheet').querySelectorAll('button:not(:disabled),textarea:not(:disabled),select:not(:disabled),summary')].filter(el=>el.getClientRects().length),first=controls[0],last=controls.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}});
}

/* ---------------- toast ---------------- */
let toastTimer = 0;
function toast(msg, type, duration) {
  const t = $('#toast'); t.setAttribute('role',type==='err'?'alert':'status');t.setAttribute('aria-live',type==='err'?'assertive':'polite');t.className = 'on ' + (type || '');
  t.innerHTML = '<span class="ticon">' + (type === 'err' ? '!' : '✓') + '</span>' + esc(msg);
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = '', duration ?? (type==='err'?10000:2600));
}

/* ---------------- character modal ---------------- */
function charGridSelected() {
  return charMediaIds;
}
function renderCharGrid() {
  const grid = $('#charMediaGrid'); grid.innerHTML = '';
  const imgs = state.media.filter(m => m.kind === 'image');
  if (!imgs.length) { const e = div('d'); e.style.cssText = 'font-size:12px;color:var(--muted)'; e.textContent = 'No images in your media yet — upload one below.'; grid.appendChild(e); }
  for (const m of imgs) {
    const isSel = charMediaIds.includes(m.id);
    const t = div('charpick' + (isSel ? ' sel' : ''));
    t.dataset.id = m.id;
    const im = document.createElement('img'); im.src = mediaUrl(m); t.appendChild(im);
    if (isSel) {
      const badge = div('charpickbadge'); badge.textContent = String(charMediaIds.indexOf(m.id) + 1); t.appendChild(badge);
    }
    const nm = div('charpicknm'); nm.textContent = m.name; t.appendChild(nm);
    t.addEventListener('click', () => toggleCharMedia(m.id));
    grid.appendChild(t);
  }
  // selection strip
  const stripWrap = $('#charStrip'); stripWrap.innerHTML = '';
  const strip = div('charstrip');
  if (!charMediaIds.length) { const e = div('d'); e.style.cssText = 'font-size:11.5px;color:var(--muted)'; e.textContent = 'Select one or more photos of the same person.'; strip.appendChild(e); }
  else {
    const lab = div('d'); lab.style.cssText = 'font-size:11px;color:var(--muted);font-weight:600'; lab.textContent = charMediaIds.length + ' reference' + (charMediaIds.length>1?'s':'') + ' (in order)'; strip.appendChild(lab);
  }
  stripWrap.appendChild(strip);
}
function toggleCharMedia(id) {
  const i = charMediaIds.indexOf(id);
  if (i >= 0) charMediaIds.splice(i, 1);
  else charMediaIds.push(id);
  renderCharGrid();
  updateCharPreview();
}
function updateCharPreview() {
  const pv = $('#charPreview');
  if (!charMediaIds.length) { pv.innerHTML = 'No portrait selected'; }
  else {
    const m = mediaById(charMediaIds[0]);
    pv.innerHTML = '<img src="' + mediaUrl(m) + '">' + (charMediaIds.length>1 ? '<span class="more">+' + (charMediaIds.length-1) + '</span>' : '');
  }
  $('#charSave').disabled = !charMediaIds.length;
}
function setCharModalMode(editing) {
  $('#charModalTitle').textContent = editing ? 'Edit character' : 'New character';
  $('#charModalSub').textContent = editing
    ? 'Add or remove reference photos. More views of the same person improve consistency.'
    : 'Add a face once — attach it to generated scenes to keep that person consistent.';
  $('#charSave').textContent = editing ? 'Save changes' : 'Add character';
}
function openCharModal() {
  charEditId = null; charMediaIds = []; $('#charName').value = '';
  setCharModalMode(false);
  $('#charPreview').innerHTML = 'No portrait selected';
  $('#charSave').disabled = true;
  const strip = $('#charStrip'); if (strip) strip.innerHTML = '';
  renderCharGrid();
  $('#modal').classList.add('on');
}
function closeCharModal() { $('#modal').classList.remove('on'); }
function pickCharImage(file) {
  api('/api/upload', { method: 'POST', raw: file, headers: { 'X-File-Name': encodeURIComponent(file.name), 'Content-Type': 'application/octet-stream' } })
    .then(m => { refresh().then(() => { if (!charMediaIds.includes(m.id)) charMediaIds.push(m.id); renderCharGrid(); updateCharPreview(); }); })
    .catch(e => toast(e.message, 'err'));
}
function saveChar() {
  const name = $('#charName').value.trim() || 'Character';
  if (!charMediaIds.length) { toast('Choose a portrait first', 'err'); return; }
  if (charMediaIds.length > 9) { toast('MiniMax H3 supports up to 9 ordered references per scene', 'err'); return; }
  const n = charMediaIds.length;
  const done = () => { closeCharModal(); toast((charEditId ? 'Updated ' : 'Added ') + name + ' (' + n + ' reference' + (n>1?'s':'') + ')', 'ok'); refresh(); };
  if (charEditId) {
    api('/api/characters/' + charEditId, { method: 'PUT', body: { name, images: charMediaIds } }).then(done)
      .catch(e => toast(e.message, 'err'));
  } else {
    // Adding a character means "use this person", so attach it to upcoming
    // scenes automatically — no extra chip click required.
    api('/api/characters', { method: 'POST', body: { name, images: charMediaIds } })
      .then(c => { selChars.add(c.id); done(); })
      .catch(e => toast(e.message, 'err'));
  }
}

/* ---------------- universal workspace views ---------------- */
function setInspectorTab(tab) {
  inspectorTab = tab;
  const col = $('#rightCol'); if (!col) return;
  col.dataset.tab = tab;
  $$('[data-inspector-tab]').forEach(b => b.classList.toggle('on', b.dataset.inspectorTab === tab));
}

function bindPanelResize(handle, cssVar, min, max, invert) {
  handle.addEventListener('pointerdown', e => {
    e.preventDefault(); handle.classList.add('dragging');
    const startX = e.clientX;
    const current = parseFloat(getComputedStyle(document.body).getPropertyValue(cssVar)) || min;
    const move = ev => {
      const delta = (ev.clientX - startX) * (invert ? -1 : 1);
      const value = clamp(current + delta, min, Math.min(max, window.innerWidth * .42));
      document.body.style.setProperty(cssVar, value + 'px');
      localStorage.setItem('openmagia' + cssVar, String(value));
    };
    const up = () => { handle.classList.remove('dragging');saveProjectLayout();window.removeEventListener('pointermove', move);window.removeEventListener('pointerup', up); };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
  });
}

function setHubView(view) {
  if(view !== 'assets') $$('#assetCenterGrid audio, #assetCenterGrid video').forEach(media => media.pause());
  hubView = view;
  document.body.classList.toggle('project-open', view === 'editor');
  $('#gallery').classList.toggle('on', view === 'projects');
  $('#assetCenter').classList.toggle('on', view === 'assets');
  $('#assetCenter').setAttribute('aria-hidden', view === 'assets' ? 'false' : 'true');
  $('#skillsCenter').classList.toggle('on', view === 'skills');
  $('#skillsCenter').setAttribute('aria-hidden', view === 'skills' ? 'false' : 'true');
  $('#settingsCenter').classList.toggle('on', view === 'settings');
  $('#settingsCenter').setAttribute('aria-hidden', view === 'settings' ? 'false' : 'true');
  $$('.sideNavItem').forEach(b => b.classList.toggle('active', b.dataset.view === view || (view === 'editor' && b.dataset.view === 'projects')));
  if (view === 'projects') renderGallery();
  if (view === 'assets') renderAssetCenter({force:true});
  if (view === 'skills') { renderSkillsCenter(); api('/api/skills/engines').then(result=>{const fresh=result.engines||[];ENGINE_SKILLS=ENGINE_SKILLS.map(card=>{const now=fresh.find(x=>x.id===card.id);return now?{...card,installed:now.installed,ready:now.ready,version:now.version}:card;});if(hubView==='skills')renderSkillsCenter();}).catch(()=>{}); }
  if (view === 'settings') renderSettings();
}

function modelSettingsFingerprint(value){const installs=value.model_installs||{};return JSON.stringify([(value.fastvideo||{}).ready,value.h3_backend,value.image_model,value.speech,value.avatar?.ready,value.ace_music?.ready,value.ace_music?.version,value.ace_music?.encoder,value.h3_image?.ready,(value.qwen_image||{}).ready,value.h3_bin_ok,value.fl2va,value.ref2va,value.formatter,value.ffmpeg,Object.entries(installs).sort(([a],[b])=>a.localeCompare(b)).map(([id,job])=>[id,job?.status||''])]);}
function updateModelInstallProgress(){
  const installs=engine.model_installs||{};
  for(const [component,verb] of [['h3','Downloading'],['h3mlx','Installing'],['fastvideo','Installing'],['formatter','Installing'],['runtime','Installing'],['yue','Installing'],['qwen-image','Installing'],['h3-image','Installing'],['ace-music','Installing'],['ace-music-encoder','Installing'],['voxcpm2','Installing'],['qwen3-tts','Installing'],['longcat-avatar','Installing'],['huashu-motion','Installing']]){
    const job=installs[component]||{};
    if(job.status!=='running')continue;
    const label=verb+'…'+(Number.isFinite(job.progress)?' '+job.progress+'%':'');
    $$('[data-install-model="'+component+'"],[data-install-component="'+component+'"]').forEach(button=>{button.textContent=label;button.disabled=true;});
  }
  for(const component of Array.from(pendingModelUpdateNotices)){
    const job=installs[component]||{};if(!job.status||job.status==='running')continue;
    pendingModelUpdateNotices.delete(component);
    if(job.status==='updated')toast('Update installed successfully.','ok');
    else if(job.status==='current')toast(job.message||'The configured version is installed.','ok');
    else if(job.status==='error')toast(job.message||'The update check failed.','err');
  }
}

function closeModelUninstall(){modelUninstallState=null;const sheet=$('#modelUninstallSheet');sheet.classList.remove('on');sheet.setAttribute('aria-hidden','true');}
function closeModelLicense(){modelLicenseState=null;const sheet=$('#modelLicenseSheet');sheet.classList.remove('on');sheet.setAttribute('aria-hidden','true');}
function openModelLicense(item){
  modelLicenseState={component:item.install_component||item.id,name:item.name};
  $('#modelLicenseTitle').textContent='Install '+item.name;
  const music=item.media==='music',image=item.media==='image';
  $('#modelLicenseSubtitle').textContent=image?'Review Qwen Image terms before downloading.':music?'Review YuE 2 model terms before downloading.':item.id==='h3mlx'?'Review the experimental engine terms before installation.':'Review and accept the MiniMax H3 terms before the download begins.';
  $('#modelLicenseBody').innerHTML=image?'<div class="licenseReview"><p>Qwen Image uses the Qwen Research License for noncommercial evaluation. Commercial use requires a separate license. The model and isolated runtime stay in OpenMagia’s managed folder on this disk.</p><a class="btn ghost" href="https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo/blob/main/LICENSE" target="_blank" rel="noopener">Read the complete license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the Qwen Image license.</span></label></div>':music?'<div class="licenseReview"><p>YuE 2 code is Apache-2.0. Its model weights are CC BY-NC 4.0 and download to this user’s Hugging Face cache; the runtime stays in the ignored <code>addons/yue</code> folder.</p><a class="btn ghost" href="https://github.com/multimodal-art-projection/YuE/blob/main/MODEL_LICENSE" target="_blank" rel="noopener">Read the model license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the YuE 2 model license.</span></label></div>':'<div class="licenseReview"><p>'+(item.id==='h3mlx'?'H3MLX is an experimental MIT-licensed engine and reuses your existing MiniMax H3 weights. Its complete managed engine is stored in <code>addons/h3mlx</code>.':'This backend uses MiniMax H3 weights and is governed by the MiniMax H3 Community License. OpenMagia will download the backend into this computer’s managed models folder.')+'</p><a class="btn ghost" href="'+(item.id==='h3mlx'?'https://github.com/robzombai/h3mlx/blob/master/LICENSE':'https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE')+'" target="_blank" rel="noopener">Read the complete license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the applicable license.</span></label></div>';
  if(item.id==='ace-music'){
    $('#modelLicenseSubtitle').textContent='Review the ACE Music community license.';
    $('#modelLicenseBody').innerHTML='<div class="licenseReview"><p>ACE Music code is Apache-2.0. Model weights use the ACE Music V1 Flash Community License.</p><a class="btn ghost" href="https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE" target="_blank" rel="noopener">Read the model license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the model license.</span></label></div>';
  }
  if(item.id==='ace-music-encoder'){
    $('#modelLicenseSubtitle').textContent='Review the ACE Music community license.';
    $('#modelLicenseBody').innerHTML='<div class="licenseReview"><p>Downloads about 450 MB: the audio encoder and tokenizer that let ACE Music edit songs it did not make, and the Hissyfilter. The files use the ACE Music V1 Flash Community License, and their authors offer them for research, learning and personal use only.</p><a class="btn ghost" href="https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE" target="_blank" rel="noopener">Read the model license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the model license.</span></label></div>';
  }
  if(item.id==='h3-image'){
    $('#modelLicenseSubtitle').textContent='Review the MiniMax H3 Image Community License.';
    $('#modelLicenseBody').innerHTML='<div class="licenseReview"><p>Downloads about 50 GB of INT8 weights and a separate MLX runtime for Apple Silicon.</p><a class="btn ghost" href="https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/main/LICENSE" target="_blank" rel="noopener">Read the model license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the model license.</span></label></div>';
  }
  if(item.id==='fastvideo'){
    $('#modelLicenseSubtitle').textContent='Review FastVideo and the distilled MiniMax H3 model terms.';
    $('#modelLicenseBody').innerHTML='<div class="licenseReview"><p>FastVideo code is Apache-2.0. FastH3 weights retain the MiniMax H3 Community License. This optional module installs separate Trim and Omni checkpoints and an isolated MLX runtime (about 170 GB including conversion sources). It supports text and image references; exact opening-frame anchors are unavailable. Generation stays local.</p><a class="btn ghost" href="https://github.com/hao-ai-lab/FastVideo/blob/main/LICENSE" target="_blank" rel="noopener">FastVideo license ↗</a><a class="btn ghost" href="https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE" target="_blank" rel="noopener">MiniMax H3 model license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the applicable licenses.</span></label></div>';
  }
  if(item.media==='speech'){
    $('#modelLicenseSubtitle').textContent='Review the '+item.name+' terms before downloading.';
    $('#modelLicenseBody').innerHTML='<div class="licenseReview"><p>'+esc(item.name)+' code and weights are Apache-2.0, which allows commercial use. The model and its isolated MLX runtime stay in OpenMagia’s managed folder on this disk. Clone only your own voice, or a voice you have permission to use.</p><a class="btn ghost" href="'+esc(item.source)+'" target="_blank" rel="noopener">Read the model license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the model license.</span></label></div>';
  }
  if(item.media==='avatar'){
    $('#modelLicenseSubtitle').textContent='Review the '+item.name+' terms before downloading.';
    $('#modelLicenseBody').innerHTML='<div class="licenseReview"><p>'+esc(item.name)+' code and weights use the MIT license. This downloads about 52 GB and needs about 47 GB of free memory while it runs. Animate only yourself, original characters, or people who gave you permission.</p><a class="btn ghost" href="'+esc(item.source)+'" target="_blank" rel="noopener">Read the model license ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the model license.</span></label></div>';
  }
  const confirm=$('#modelLicenseConfirm');confirm.disabled=true;confirm.textContent='Accept and download';
  $('#modelLicenseAccept').addEventListener('change',event=>{confirm.disabled=!event.target.checked;});
  const sheet=$('#modelLicenseSheet');sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');$('#modelLicenseClose').focus({preventScroll:true});
}
async function openModelUninstall(installationId,knownManagement=null){
  let management=knownManagement;
  try{if(!management)management=await api('/api/models/manage');}catch(error){toast(error.message,'err');return;}
  const installation=(management.installations||[]).find(item=>item.id===installationId);if(!installation){toast('That model is no longer installed','err');return;}
  modelUninstallState={installationId,management};
  $('#modelUninstallTitle').textContent='Uninstall '+(installation.name||'model');
  $('#modelUninstallSubtitle').textContent='Remove this model and its managed files from this computer.';
  const roleOf=item=>['speech','avatar'].includes(item.media)?item.media:['qwen-image','h3-image'].includes(item.backend_id)?'image':['yue2','ace-music'].includes(item.backend_id)?'music':item.backend_id==='qwen2.5-7b'?'refinement':'video';
  const alternatives=(management.installations||[]).filter(item=>item.id!==installationId&&item.available&&roleOf(item)===roleOf(installation));
  const imageFallback=roleOf(installation)==='image'&&imageModelCards()[0].available;
  const installedChoices=alternatives.map(item=>'<div class="replacementRow"><span><b>'+esc(item.name)+'</b><small>'+esc(item.path)+'</small></span><button class="btn ghost" data-use-replacement="'+esc(item.id)+'">Use instead</button></div>').join('');
  const medium=roleOf(installation)==='speech'?'Speech':roleOf(installation)==='avatar'?'Avatar':roleOf(installation)==='image'?'Image':installation.backend_id==='yue2'?'Music':installation.backend_id==='qwen2.5-7b'?'Prompt refinement':'Video';
  $('#modelUninstallBody').innerHTML='<div class="uninstallModelSummary"><b>'+esc(installation.name)+'</b><span>'+esc(installation.path)+'</span></div>'+(installation.active?'<div class="uninstallNotice"><strong>'+(installedChoices?'Choose another '+medium.toLowerCase()+' model first':imageFallback?'Switches to '+H3_STILL_NAME:medium+' generation will be unavailable')+'</strong><p>'+(installedChoices?'Switch below, then remove this installation.':imageFallback?'Your existing images stay in the project.':'You can still edit projects and use existing media. Reinstall the model whenever you want to generate again.')+'</p></div>':'')+(installedChoices?'<section class="replacementSection"><h3>Other installed models</h3>'+installedChoices+'</section>':'');
  const confirm=$('#modelUninstallConfirm');confirm.disabled=false;confirm.textContent='Uninstall and remove files';
  $$('[data-use-replacement]',$('#modelUninstallBody')).forEach(button=>button.addEventListener('click',async()=>{const replacement=alternatives.find(item=>item.id===button.dataset.useReplacement);if(!replacement)return;button.disabled=true;try{await api('/api/models/select',{method:'POST',body:roleOf(replacement)==='speech'?{kind:'speech_backend',model_id:replacement.backend_id,role:'speech_generation'}:{kind:roleOf(replacement)==='image'?'image_backend':'h3_backend',model_id:replacement.backend_id,role:roleOf(replacement)==='image'?'image_generation':'video_generation'}});toast('Using '+replacement.name,'ok');await refresh();await openModelUninstall(installationId);renderSettings();}catch(error){button.disabled=false;toast(error.message,'err');}}));
  const sheet=$('#modelUninstallSheet');sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');$('#modelUninstallClose').focus({preventScroll:true});
}

function modelGroup(item){
  return ({'h3-image':'image','qwen-image':'image',yue2:'music','ace-music':'music','qwen2.5-7b':'refinement'})[item.backend_id]||item.media||'video';
}
function modelDisplayName(item){
  return ({'h3-metal':'Default',h3mlx:'H3MLX',fastvideo:'FastVideo'})[item.backend_id||item.id]||item.name||'Model';
}
function groupModels(items, groupOf, render, listClass){
  return Object.entries({video:'Video',image:'Image',music:'Music',speech:'Speech',avatar:'Avatar',refinement:'Prompt refinement'}).map(([group,title])=>{
    const models=items.filter(item=>groupOf(item)===group).sort((a,b)=>Number(['h3','h3-metal'].includes(b.backend_id))-Number(['h3','h3-metal'].includes(a.backend_id)));
    return models.length?'<section class="modelGroup"><h3>'+title+'</h3><div class="'+listClass+'">'+models.map(render).join('')+'</div></section>':'';
  }).join('');
}

let settingsModelTab='installed';
function engineSkillRows(result,installs){
  if(result.error)return '<p class="modelEmpty">'+esc(result.error)+'</p>';
  return (result.engines||[]).map(item=>{
    const job=installs[item.id]||{},running=job.status==='running',failed=job.status==='error';
    const progress=Number.isFinite(job.progress)?' '+job.progress+'%':'';
    if(item.installed){
      return '<div class="managedModelList"><div class="managedModelRow"><span><b>'+esc(item.name)+'</b><small>Motion films · '+esc(item.version)+'</small></span><em>'+(running?'Checking…':'Installed')+'</em><div class="managedModelActions"><button class="btn ghost" data-engine-update="'+esc(item.id)+'" '+(running?'disabled':'')+'>'+(running?'Checking…':'Check for updates')+'</button><button class="btn ghost danger" data-engine-uninstall="'+esc(item.id)+'" '+(running?'disabled':'')+'>Uninstall</button></div></div></div>'+(failed?'<small class="modelInstallError">'+esc(job.message||'Update check failed')+'</small>':'');
    }
    const needs=item.requirements||{};
    const missing=!(needs.chrome||{}).ok?'Requires Google Chrome, Chromium or Edge.':!(needs.ffmpeg||{}).path?'Requires Generation tools from Add-ons.':'';
    const action=item.requirements_met
      ?'<button class="btn ghost" data-engine-install="'+esc(item.id)+'" data-install-component="'+esc(item.id)+'" '+(running?'disabled':'')+'>'+(running?'Installing…'+progress:'Install')+'</button>'
      :'<span>Unavailable on this computer</span>';
    return '<div class="backendGrid"><div class="backendCard"><div class="backendTitle"><b>'+esc(item.name)+'</b></div><p>Motion graphics, launch films and explainers written as code by an AI model and drawn in your own Chrome. Works on any computer.</p><small>'+esc(item.disk_gb+' GB disk')+(missing?' · '+esc(missing):'')+'</small>'+(failed?'<small class="modelInstallError">'+esc(job.message||'Installation failed')+'</small>':'')+'<div class="backendActions">'+action+'</div></div></div>';
  }).join('')||'<p class="modelEmpty">No skills available.</p>';
}
function bindEngineSkillRows(body,result){
  $$('[data-engine-install]',body).forEach(button=>button.addEventListener('click',()=>{const item=(result.engines||[]).find(x=>x.id===button.dataset.engineInstall);if(item)openEngineSkillLicense(item);}));
  $$('[data-engine-update]',body).forEach(button=>button.addEventListener('click',async()=>{button.disabled=true;try{pendingModelUpdateNotices.add(button.dataset.engineUpdate);await api('/api/skills/engines/'+button.dataset.engineUpdate+'/install',{method:'POST',body:{update:true}});toast('Checking for updates…','ok');await refresh(true);renderSettings();}catch(error){pendingModelUpdateNotices.delete(button.dataset.engineUpdate);button.disabled=false;toast(error.message,'err');}}));
  $$('[data-engine-uninstall]',body).forEach(button=>button.addEventListener('click',()=>{const item=(result.engines||[]).find(x=>x.id===button.dataset.engineUninstall);if(item)openEngineSkillUninstall(item);}));
}
function openEngineSkillLicense(item){
  modelLicenseState={engine:item.id,name:item.name};
  $('#modelLicenseTitle').textContent='Install '+item.name;
  $('#modelLicenseSubtitle').textContent='Review the Huashu Motion terms before downloading.';
  $('#modelLicenseBody').innerHTML='<div class="licenseReview"><p>Huashu Motion code is MIT. The motion films it writes use GSAP, which downloads with it under the GSAP Standard License. Everything, including Node.js and ffprobe if this computer needs them, stays in OpenMagia’s managed <code>addons/huashu-motion</code> folder.</p><a class="btn ghost" href="https://github.com/alchaincyf/huashu-motion/blob/main/THIRD_PARTY.md" target="_blank" rel="noopener">Huashu Motion licenses ↗</a><a class="btn ghost" href="https://gsap.com/community/standard-license/" target="_blank" rel="noopener">GSAP Standard License ↗</a><label><input id="modelLicenseAccept" type="checkbox"><span>I have read and accept the applicable licenses.</span></label></div>';
  const confirm=$('#modelLicenseConfirm');confirm.disabled=true;confirm.textContent='Accept and download';
  $('#modelLicenseAccept').addEventListener('change',event=>{confirm.disabled=!event.target.checked;});
  const sheet=$('#modelLicenseSheet');sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');$('#modelLicenseClose').focus({preventScroll:true});
}
function openEngineSkillUninstall(item){
  modelUninstallState={engine:item.id};
  $('#modelUninstallTitle').textContent='Uninstall '+item.name;
  $('#modelUninstallSubtitle').textContent='Remove this skill and its managed files from this computer.';
  $('#modelUninstallBody').innerHTML='<div class="uninstallModelSummary"><b>'+esc(item.name)+'</b><span>'+esc(item.path)+'</span></div>';
  const confirm=$('#modelUninstallConfirm');confirm.disabled=false;confirm.textContent='Uninstall and remove files';
  const sheet=$('#modelUninstallSheet');sheet.classList.add('on');sheet.setAttribute('aria-hidden','false');$('#modelUninstallClose').focus({preventScroll:true});
}
function openModelsSkillsTab(){pendingModelTab='skills';closeSkillDetail();setHubView('settings');}
async function renderSettings() {
  const e = engine || {}; const body = $('#settingsBody'); if (!body) return;
  const versionLabel=e.app_version?(e.app_version+(e.app_build?' · '+e.app_build:'')):'Unavailable · restart OpenMagia';
  let management={hardware:{},catalog:[],installations:[],loras:[]};
  try{management=await api('/api/models/manage');}catch(error){management.error=error.message;}
  const speechStatus=await editorTool('speech-status').catch(()=>({installed:false}));
  let engineSkills={engines:[],notices:[]};
  try{engineSkills=await api('/api/skills/engines');}catch(error){engineSkills.error=error.message;}
  settingsModelFingerprint=modelSettingsFingerprint(e);
  const hi=(e.model_installs||{}).h3||{},fi=(e.model_installs||{}).formatter||{},ri=(e.model_installs||{}).runtime||{};
  const installState=(job,ready,verb)=>job.status==='running'?{label:'',button:verb+'…',disabled:true,kind:'running'}:ready?{label:'',button:'Installed',disabled:true,kind:'ready'}:job.status==='error'?{label:'Failed',button:'Try again',disabled:false,kind:'error'}:{label:'',button:'Download',disabled:false,kind:'idle'};
  const hs=installState(hi,!!(e.h3_bin_ok&&e.fl2va&&e.ref2va),'Downloading'),fs=installState(fi,!!e.formatter,'Installing'),rs=installState(ri,!!e.ffmpeg,'Installing');
  const installError=job=>job.status==='error'&&job.message?'<small class="modelInstallError" title="'+esc(job.message)+'">'+esc(job.message.trim().split(/\n/).pop())+'</small>':'';
  const encoderJob=(e.model_installs||{})['ace-music-encoder']||{},ace=e.ace_music||{};
  const encoderInstall=!ace.ready?'':'<div class="modelInstallRow'+(ace.encoder?' ready':'')+'"><span><b>ACE Music audio encoder</b><small>'+(ace.outdated&&!ace.encoder?'Check for updates on ACE Music first':'Edits imported songs and adds the Hissyfilter · 450 MB')+'</small>'+installError(encoderJob)+'</span>'+(ace.encoder?'<strong>Installed</strong>':'<button class="btn ghost modelInstall" data-install-component="ace-music-encoder" '+(ace.outdated||encoderJob.status==='running'?'disabled':'')+'>'+(encoderJob.status==='running'?'Installing…':'Install')+'</button>')+'</div>';
  const formatterInstall=fs.kind==='ready'?'':'<div class="modelInstallRow '+fs.kind+'"><span><b>Prompt refinement</b><small>Qwen2.5 7B · 4.7 GB</small>'+installError(fi)+'</span><strong>'+fs.label+'</strong><button class="btn ghost modelInstall" data-install-model="formatter" '+(fs.disabled?'disabled':'')+'>'+fs.button+'</button></div>';
  const runtimeInstall=rs.kind==='ready'?'':'<div class="modelInstallRow '+rs.kind+'"><span><b>Generation tools</b><small>FFmpeg</small>'+installError(ri)+'</span><strong>'+rs.label+'</strong><button class="btn ghost modelInstall" data-install-model="runtime" '+(rs.disabled?'disabled':'')+'>'+rs.button+'</button></div>';
  const music=management.music||{},musicSelection=music.selection||{},musicJob=(e.model_installs||{}).yue||{};
  const items=(management.installations||[]).filter(item=>item.available||((['fastvideo','h3-image'].includes(item.backend_id)||['speech','avatar'].includes(item.media))&&item.present));
  if(imageModelCards()[0].available)items.push({backend_id:'h3',name:H3_STILL_NAME,media:'image',available:true,active:currentImageModel()==='h3'});
  const installed=groupModels(items, modelGroup, item=>{
    const group=modelGroup(item),id=item.backend_id;
    const component=({yue2:'yue','qwen2.5-7b':'formatter','h3-metal':'h3'})[id]||id;
    const working=(e.model_installs||{})[component]?.status==='running';
    const use=item.available&&!item.active&&(['video','image','music','speech'].includes(group))
      ?'<button class="btn primary" data-use-'+group+'-backend="'+esc(id)+'">Use</button>':'';
    const manage=item.managed?'<button class="btn ghost" data-update-model="'+esc(component)+'" '+(working?'disabled':'')+'>'+(working?'Checking…':'Check for updates')+'</button><button class="btn ghost danger" data-uninstall-model="'+esc(item.id)+'">Uninstall</button>':'';
    return '<div class="managedModelRow"><span><b>'+esc(modelDisplayName(item))+'</b>'+(id==='h3'?'<small>Uses the H3 video installation</small>':'')+'</span><em>'+(working?'Downloading…':item.available?(item.active?'Active':'Installed'):'Download incomplete')+'</em><div class="managedModelActions">'+use+manage+'</div></div>';
  },'managedModelList')||'<p class="modelEmpty">No models installed.</p>';
  const availableItems=(management.catalog||[]).filter(item=>item.compatible);
  const available=groupModels(availableItems, item=>item.media, item=>{const job=(e.model_installs||{})[item.install_component]||{},running=job.status==='running',failed=job.status==='error',progress=Number.isFinite(job.progress)?' '+job.progress+'%':'';return '<div class="backendCard"><div class="backendTitle"><b>'+esc(modelDisplayName(item))+'</b></div><p>'+esc(item.summary)+'</p><small>'+esc(item.disk_gb+' GB disk')+'</small>'+(failed?'<small class="modelInstallError">'+esc(job.message||'Installation failed')+'</small>':'')+'<div class="backendActions">'+(item.installed?'<span>Installed</span>':item.requirements_met?'<button class="btn ghost" data-install-backend="'+esc(item.id)+'" data-install-component="'+esc(item.install_component)+'" '+(running?'disabled':'')+'>'+(running?'Downloading…'+progress:'Install')+'</button>':'<span>Unavailable on this computer</span>')+'</div></div>';},'backendGrid')||'<div class="modelUnavailable"><b>No local generation models are available for this computer.</b></div>';
  const legacyLoras=(management.loras||[]).map(item=>'<div class="loraRow" data-lora="'+esc(item.id)+'"><span><b>'+esc(item.name)+'</b><small>YuE 2 adapter · available in the music composer</small></span><button class="btn ghost danger" data-remove-lora>Remove file</button></div>').join('');
    body.innerHTML = magiaAgentSettingsHtml() + '<article class="settingsCard modelSettings"><div class="settingsCardHead"><div><h2>Models</h2><small>Manage generation and refinement models.</small></div></div><div class="modelManagerTabs" role="tablist"><button class="on" data-model-tab="installed">Installed</button><button data-model-tab="available">Available</button><button data-model-tab="addons">Add-ons</button><button data-model-tab="skills">Skills</button></div><section class="modelManagerPane on" data-model-pane="installed">'+installed+'<details class="modelConnect"><summary>Connect an existing model</summary><section class="modelSelection"><div class="modelSelectionHead"><span>Models already downloaded outside OpenMagia</span><button class="btn ghost" id="detectModels">Scan</button></div><div class="modelSelectionFields"><label><select id="detectedModelSelect" class="txt" aria-label="Installed model" disabled><option>Scanning…</option></select></label><label><select id="detectedModelRole" class="txt" aria-label="Model role" disabled><option>Role</option></select></label><button class="btn primary" id="useSelectedModel" disabled>Use</button></div><div id="detectedModelMeta" class="modelSelectionMeta"></div></section></details></section><section class="modelManagerPane" data-model-pane="available">'+available+'</section><section class="modelManagerPane" data-model-pane="addons"><div class="modelInstallOptions">'+formatterInstall+runtimeInstall+encoderInstall+'<div class="modelInstallRow"><span><b>Local speech recognition</b><small>Whisper base · '+(speechStatus.installed?'Runtime installed; model downloads on first transcription':'Install from a clip’s Subtitles panel')+'</small></span></div>'+ '</div><div class="loraHead"><div><b>YuE 2 adapters</b><small>Add and select an adapter directly from the music composer. H3 adapters remain unavailable.</small></div></div>'+(legacyLoras?'<div class="loraList">'+legacyLoras+'</div>':'')+'</section><section class="modelManagerPane" data-model-pane="skills">'+engineSkillRows(engineSkills,e.model_installs||{})+'</section></article>' +
    '<article class="settingsCard aboutCard"><h2>About OpenMagia</h2><p>OpenMagia is a local-first visual workspace for composing, generating, and editing AI video.</p><div class="appVersionRow"><b>Version</b><span>'+esc(versionLabel)+'</span></div><div><b>Source code</b><a href="https://github.com/davidaircloud/OpenMagia" target="_blank" rel="noopener">GitHub repository ↗</a></div><div><b>License</b><span>AGPL-3.0-only</span></div><small>OpenMagia is free software under the GNU Affero General Public License v3.0 only and comes without warranty.</small></article>'+
    '<article class="settingsCard noticesCard"><h2>Models and open-source notices</h2><div><b>MiniMax H3</b><span>© 2026 MiniMax · Community License</span></div><div><b>Qwen2.5 7B Instruct</b><span>Apache License 2.0</span></div><div><b>YuE 2 runtime</b><span>m-a-p · Apache License 2.0</span></div><div><b>YuE 2 model weights</b><span>m-a-p · CC BY-NC 4.0</span></div><div><b>VoxCPM2</b><span>OpenBMB · Apache License 2.0 · optional speech model</span></div><div><b>Qwen3-TTS</b><span>Qwen · Apache License 2.0 · optional speech model</span></div><div><b>mlx-audio</b><span>MIT · speech runtime</span></div><div><b>LongCat-Video-Avatar</b><span>Meituan · MIT · optional avatar model</span></div><div><b>longcat-avatar-mlx</b><span>© 2026 xocialize / MVS Collective · MIT · avatar runtime</span></div><div><b>h3.c</b><span>© 2026 Salvatore Sanfilippo · MIT</span></div><div><b>Qwen Image</b><span>Qwen Research License · noncommercial evaluation</span></div><div><b>FastVideo / FastH3</b><span>Apache-2.0 code · MiniMax H3 Community License weights · optional MLX backend</span></div><div><b>H3MLX</b><span>RobZombAI · MIT · experimental optional backend</span></div><div><b>ffmpeg-skill</b><span><a href="https://github.com/kajisho5/ffmpeg-skill/tree/v0.12.0" target="_blank" rel="noopener">v0.12.0</a> · © 2026 kajisho5 · MIT · workflow inspiration</span></div><div><b>ccv Metal kernels</b><span>© 2010 Liu Liu · BSD-3-Clause</span></div><div><b>llama.cpp / ggml</b><span>© 2023–2026 ggml authors · MIT</span></div><div><b>FFmpeg</b><span>LGPL 2.1+ / optional GPL components</span></div>'+(engineSkills.notices||[]).map(row=>'<div><b>'+esc(row.name)+'</b><span>'+esc(row.text)+'</span></div>').join('')+'<small>OpenMagia adapts ffmpeg-skill’s typed plan-before-render and verification ideas to its own non-destructive timeline model; no ffmpeg-skill source is bundled. Huashu Motion and the parts it carries (GSAP, three.js, fonts, music) are downloaded only when you install that engine skill; OpenMagia does not ship them. Full terms remain with the linked projects and model sources.</small></article>';
  const appearance=document.createElement('article');appearance.className='settingsCard appearanceSettings';appearance.innerHTML='<h2>Appearance</h2><label for=appearanceTheme>Theme</label><select id=appearanceTheme class=txt><option value=dark>Dark</option><option value=light>Light</option><option value=studio>Studio</option></select>';body.prepend(appearance);const theme=appearance.querySelector('select');theme.value=document.documentElement.dataset.theme;theme.addEventListener('change',()=>{document.documentElement.dataset.theme=theme.value;localStorage.setItem('openmagiaTheme',theme.value);});
  bindMagiaAgentSettings(body).catch(error=>{const status=$('#magiaConnectionStatus');if(status)status.textContent=error.message;});
  $$('[data-model-tab]',body).forEach(tab=>tab.addEventListener('click',()=>{settingsModelTab=tab.dataset.modelTab;$$('[data-model-tab]',body).forEach(x=>x.classList.toggle('on',x===tab));$$('[data-model-pane]',body).forEach(x=>x.classList.toggle('on',x.dataset.modelPane===tab.dataset.modelTab));}));
  const fromLink=!!pendingModelTab,wantedTab=pendingModelTab||settingsModelTab;pendingModelTab='';const wanted=wantedTab&&$('[data-model-tab="'+wantedTab+'"]',body);if(wanted&&wantedTab!=='installed'){wanted.click();if(fromLink)wanted.closest('.modelSettings')?.scrollIntoView({block:'start'});}
  bindEngineSkillRows(body,engineSkills);
  $$('[data-install-backend]',body).forEach(button=>button.addEventListener('click',()=>{const item=(management.catalog||[]).find(entry=>entry.id===button.dataset.installBackend);if(item)openModelLicense(item);}));
  $$('[data-uninstall-model]',body).forEach(button=>button.addEventListener('click',()=>openModelUninstall(button.dataset.uninstallModel,management)));
  $$('[data-use-image-backend]',body).forEach(button=>button.addEventListener('click',async()=>{
    button.disabled=true;
    try{await selectImageBackend(button.dataset.useImageBackend);renderSettings();}
    catch(error){button.disabled=false;toast(error.message,'err');}
  }));
  $$('[data-use-music-backend]',body).forEach(button=>button.addEventListener('click',async()=>{
    try{await api('/api/models/select',{method:'POST',body:{kind:'music_backend',model_id:button.dataset.useMusicBackend,role:'music_generation'}});await refresh(true);renderSettings();}
    catch(error){toast(error.message,'err');}
  }));
  $$('[data-use-speech-backend]',body).forEach(button=>button.addEventListener('click',async()=>{button.disabled=true;try{await selectSpeechModel(button.dataset.useSpeechBackend);renderSettings();}catch(error){button.disabled=false;toast(error.message,'err');}}));
  $$('[data-use-video-backend]',body).forEach(button=>button.addEventListener('click',async()=>{button.disabled=true;try{await api('/api/models/select',{method:'POST',body:{kind:'h3_backend',model_id:button.dataset.useVideoBackend,role:'video_generation'}});toast('Video backend activated','ok');await refresh(true);renderSettings();}catch(error){button.disabled=false;toast(error.message,'err');}}));
  $$('[data-update-model]',body).forEach(button=>button.addEventListener('click',async()=>{const component=button.dataset.updateModel;button.disabled=true;try{pendingModelUpdateNotices.add(component);await api('/api/models/install',{method:'POST',body:{component,accepted_license:true,update:true}});toast('Checking for updates…','ok');await refresh(true);renderSettings();}catch(error){pendingModelUpdateNotices.delete(component);button.disabled=false;toast(error.message,'err');}}));
  $$('.loraRow',body).forEach(row=>{const id=row.dataset.lora;$('[data-remove-lora]',row).addEventListener('click',async()=>{if(!confirm('Remove this inactive LoRA file from OpenMagia?'))return;try{await api('/api/models/loras/'+id,{method:'DELETE'});toast('LoRA file removed','ok');renderSettings();}catch(error){toast(error.message,'err');}});});
  $$('[data-install-model]',body).forEach(button=>button.addEventListener('click',async()=>{const component=button.dataset.installModel;button.disabled=true;try{await api('/api/models/install',{method:'POST',body:{component,accepted_license:true}});toast('Installation started. Keep Settings open to monitor it.','ok');await refresh();renderSettings();}catch(err){button.disabled=false;toast(err.message,'err');}}));
  const scan=async()=>{const modelSelect=$('#detectedModelSelect'),roleSelect=$('#detectedModelRole'),useButton=$('#useSelectedModel'),meta=$('#detectedModelMeta');if(!modelSelect||!roleSelect||!useButton||!meta)return;modelSelect.disabled=true;roleSelect.disabled=true;useButton.disabled=true;modelSelect.innerHTML='<option>Scanning local models…</option>';meta.textContent='Looking through OpenMagia, LM Studio, MLX-LM, and known local caches…';try{const result=await api('/api/models/discover'),sources=result.sources||[];if(!sources.length){modelSelect.innerHTML='<option>No compatible models found</option>';meta.textContent='Start LM Studio or MLX-LM, or install an OpenMagia default below.';return;}const initial=Math.max(0,sources.findIndex(source=>source.active));modelSelect.innerHTML=sources.map((source,index)=>'<option value="'+index+'" '+(index===initial?'selected':'')+'>'+esc(source.name)+' · '+esc(source.provider)+'</option>').join('');modelSelect.disabled=false;const syncSelection=()=>{const source=sources[+modelSelect.value]||sources[0],roles=source.roles||[];roleSelect.innerHTML=roles.map(role=>'<option value="'+esc(role.id)+'" '+((source.active_role||roles[0]?.id)===role.id?'selected':'')+'>'+esc(role.label)+'</option>').join('')||'<option value="">Compatible role</option>';roleSelect.disabled=!roles.length;const location=source.path||source.endpoint||'';meta.innerHTML='<b>'+esc(source.kind==='h3'?'H3 video engine':source.kind==='formatter_file'?'GGUF refinement model':'Local model server')+'</b><span title="'+esc(location)+'">'+esc(location)+'</span>';const active=!!source.active&&(!source.active_role||source.active_role===roleSelect.value);useButton.disabled=active||!roles.length;useButton.textContent=active?'In use':'Use model';};modelSelect.addEventListener('change',syncSelection);roleSelect.addEventListener('change',syncSelection);useButton.addEventListener('click',async()=>{const source=sources[+modelSelect.value]||sources[0],role=roleSelect.value||'';useButton.disabled=true;try{await api('/api/models/select',{method:'POST',body:{kind:source.kind,path:source.path,endpoint:source.endpoint,model_id:source.id,role}});toast('Using '+source.name+' for '+((source.roles||[]).find(item=>item.id===role)?.label||'OpenMagia'),'ok');await refresh();renderSettings();}catch(error){useButton.disabled=false;toast(error.message,'err');}});syncSelection();}catch(error){modelSelect.innerHTML='<option>Scan unavailable</option>';meta.textContent=error.message;}};
  $('[data-install-component="ace-music-encoder"]',body)?.addEventListener('click',()=>openModelLicense({id:'ace-music-encoder',name:'ACE Music audio encoder',media:'music'}));
  const musicInstallButton=$('#musicInstallBtn',body);
  if(musicInstallButton)musicInstallButton.addEventListener('click',async()=>{try{await api('/api/models/install',{method:'POST',body:{component:'yue',accepted_license:true}});toast('YuE 2 installation started. Keep Settings open to monitor it.','ok');await refresh();renderSettings();}catch(error){toast(error.message,'err');}});
  const musicCheckButton=$('#musicCheck',body);
  if(musicCheckButton)musicCheckButton.addEventListener('click',async()=>{musicCheckButton.disabled=true;try{await api('/api/music/state');management=await api('/api/models/manage');await refresh();renderSettings();}catch(error){musicCheckButton.disabled=false;toast(error.message,'err');}});
  const musicSave=$('#musicEndpointSave',body),musicLocal=$('#musicUseLocal',body),musicEndpointIn=$('#musicEndpoint',body),musicTokenIn=$('#musicToken',body);
  if(musicEndpointIn)musicEndpointIn.value=musicSelection.mode==='endpoint'?(musicSelection.endpoint||''):'';
  if(musicSave)musicSave.addEventListener('click',async()=>{try{await api('/api/models/select',{method:'POST',body:{kind:'yue_worker',endpoint:musicEndpointIn.value.trim(),token:musicTokenIn.value.trim(),role:'music_generation'}});toast('YuE 2 worker connected','ok');await refresh();renderSettings();}catch(error){toast(error.message,'err');}});
  if(musicLocal)musicLocal.addEventListener('click',async()=>{try{await api('/api/models/select',{method:'POST',body:{kind:'yue_local',role:'music_generation'}});toast('Using the local YuE 2 runtime','ok');await refresh();renderSettings();}catch(error){toast(error.message,'err');}});
  updateModelInstallProgress();
}
function renderSideProjects() {
  const wrap = $('#sideProjectList'); if (!wrap || !state) return; wrap.innerHTML = '';
  for (const p of state.projects || []) {
    const b = document.createElement('button'); b.className = 'sideProject' + (p.active ? ' on' : ''); b.textContent = p.name || 'Untitled';
    b.addEventListener('click', () => openProject(p)); wrap.appendChild(b);
  }
}
function assetPlaybackControls(media,item,grid) {
      media.addEventListener('play', () => grid.querySelectorAll('audio,video').forEach(other => { if (other !== media) other.pause(); }));
      const controls = div('assetAudioControls');
      controls.addEventListener('keydown', event => event.stopPropagation());
      const play = document.createElement('button'); play.type = 'button'; play.className = 'assetAudioPlay';
      const seek = document.createElement('input'); seek.type = 'range'; seek.min = '0'; seek.max = String(item.duration || 1); seek.step = '.1'; seek.value = '0';
      seek.setAttribute('aria-label', 'Seek ' + (item.name || 'media'));
      const time = document.createElement('span'); time.className = 'assetAudioTime';
      const sync = () => {
        play.textContent = media.paused ? '▶' : 'Ⅱ';
        play.setAttribute('aria-label', (media.paused ? 'Play ' : 'Pause ') + (item.name || 'media'));
        play.setAttribute('aria-pressed', String(!media.paused));
        seek.max = String(Number.isFinite(media.duration) ? media.duration : item.duration || 1);
        seek.value = String(media.currentTime || 0);
        time.textContent = fmtDur(media.currentTime || item.duration || 0);
      };
      play.addEventListener('click', () => {
        if (!media.paused) media.pause();
        else media.play().catch(() => toast('This media could not be played', 'err'));
      });
      seek.addEventListener('input', () => { if (media.readyState >= 1) media.currentTime = +seek.value; });
      ['play','pause','timeupdate','loadedmetadata','ended'].forEach(event => media.addEventListener(event, sync));
      sync(); controls.append(play, seek, time); return controls;
}
async function renderAssetCenter(options={}) {
  const grid = $('#assetCenterGrid'); if (!grid || !state) return;
  const request=++assetLibraryRequest,scroller=$('#assetCenter'),scrollTop=scroller?scroller.scrollTop:0;
  if(options.force||!assetLibraryLoaded){if(!assetLibraryLoaded)grid.innerHTML = '<div class="gempty"><p>Loading assets…</p></div>';
  try { assetLibraryState = await api('/api/assets/library'); assetLibraryLoaded=true; }
  catch (e) { grid.innerHTML = '<div class="gempty"><h2>Could not load assets</h2><p>' + esc(e.message) + '</p></div>'; return; }
  if(request!==assetLibraryRequest)return;}
  const projects = assetLibraryState.projects || [];
  const filters = $('#assetProjectFilters'); filters.innerHTML = '';
  for (const option of [{slug:'all',name:'All projects'}, ...projects]) {
    const b = document.createElement('button'); b.textContent = option.name; b.classList.toggle('on', assetProjectFilter === option.slug);
    b.addEventListener('click', () => { assetProjectFilter = option.slug; renderAssetCenter(); }); filters.appendChild(b);
  }
  const q = ($('#assetSearch').value || '').toLowerCase();
  const items = (assetLibraryState.assets || []).filter(a =>
    (assetFilter === 'all' || a.kind === assetFilter) &&
    (assetProjectFilter === 'all' || a.assignments.some(x => x.slug === assetProjectFilter)) &&
    (a.name || '').toLowerCase().includes(q));
  grid.innerHTML = '';
  if (!items.length) { grid.innerHTML = '<div class="gempty"><div class="glyph">◈</div><h2>No matching assets</h2><p>Change the project filter or import media.</p></div>'; if(scroller)requestAnimationFrame(()=>{scroller.scrollTop=scrollTop;}); return; }
  for (const item of items) {
    const card = div('hubCard assetLibraryCard'); const thumb = div('hubThumb');
    if (item.status === 'queued' || item.status === 'running') {
      const pending = div('generationPending'); pending.innerHTML = '<span></span><b>' + (item.status === 'running' ? 'Generating' : 'Queued') + '</b>'; thumb.appendChild(pending);
    } else if (item.status === 'error') {
      const pending = div('generationPending error'); pending.innerHTML = '<b>Generation failed</b>'; thumb.appendChild(pending);
    } else if (item.kind === 'audio') {
      thumb.classList.add('assetAudioPreview');
      const art = div('assetAudioArt');
      art.innerHTML = skillPreviewMarkup({type:'music',icon:'♫'});
      art.setAttribute('aria-hidden', 'true');
      const audio = document.createElement('audio');
      audio.preload = 'none'; audio.src = item.preview; audio.hidden = true;
      audio.setAttribute('aria-label', 'Preview ' + (item.name || 'audio'));
      thumb.append(art, audio, assetPlaybackControls(audio,item,grid));
    } else if (item.kind === 'video') {
      thumb.classList.add('assetVideoPreview');
      const video = document.createElement('video'); video.src = item.playback || item.preview.replace(/\/preview$/, '/source'); video.poster = item.preview; video.preload = 'none'; video.playsInline = true;
      video.setAttribute('aria-label', 'Preview ' + item.name);
      thumb.append(video, assetPlaybackControls(video,item,grid));
    } else {
      const el = document.createElement('img'); el.src = item.preview; el.alt = '';
      thumb.appendChild(el);
    }
    const meta = div('hubMeta'); const names = item.assignments.map(x => x.name);
    meta.innerHTML = '<h3></h3><p></p><div class="assetAssignmentsLabel">Used in projects</div><div class="assetAssignments"></div><button class="assetAssignBtn">Manage projects</button>';
    meta.querySelector('h3').textContent = item.name; meta.querySelector('p').textContent = item.status && item.status !== 'ready' ? item.status : item.kind + (item.duration ? ' · ' + item.duration.toFixed(1) + 's' : '');
    const chips = meta.querySelector('.assetAssignments'); names.forEach(name => { const s = document.createElement('span'); s.textContent = name; chips.appendChild(s); });
    meta.querySelector('.assetAssignBtn').addEventListener('click', e => { e.stopPropagation(); openAssetAssignments(item); });
    card.appendChild(thumb); card.appendChild(meta); grid.appendChild(card);
  }
  if(scroller)requestAnimationFrame(()=>{scroller.scrollTop=scrollTop;});
}

function openAssetAssignments(asset) {
  const body = $('#assetAssignBody'); body.innerHTML = '<h2></h2><p class="assignIntro">Choose every project that should contain this asset. Assignments used by a timeline, scene, or character are protected.</p><div class="assignmentChecks"></div><div class="assignActions"><button class="btn ghost assignCancel">Cancel</button><button class="btn primary assignSave">Save assignments</button></div>';
  body.querySelector('h2').textContent = asset.name; const assigned = new Set(asset.assignments.map(x => x.slug));
  const checks = body.querySelector('.assignmentChecks');
  for (const project of assetLibraryState.projects || []) {
    const label = document.createElement('label'); label.className = 'assignmentCheck';
    const input = document.createElement('input'); input.type = 'checkbox'; input.value = project.slug; input.checked = assigned.has(project.slug);
    const text = document.createElement('span'); text.innerHTML = '<b></b><small></small>'; text.querySelector('b').textContent = project.name; text.querySelector('small').textContent = project.active ? 'Current project' : 'Project';
    label.appendChild(input); label.appendChild(text); checks.appendChild(label);
  }
  const close = () => { $('#assetAssignPanel').classList.remove('on'); $('#assetAssignPanel').setAttribute('aria-hidden','true'); };
  body.querySelector('.assignCancel').addEventListener('click', close);
  body.querySelector('.assignSave').addEventListener('click', async () => {
    const projects = [...checks.querySelectorAll('input:checked')].map(x => x.value);
    try { const out = await api('/api/assets/assign', {method:'POST',body:{asset_uid:asset.asset_uid,projects}}); close(); if (out.protected && out.protected.length) toast('Kept in use by ' + out.protected.join(', '), 'ok'); else toast('Project assignments updated', 'ok'); await refresh(); renderAssetCenter({force:true}); }
    catch (e) { toast(e.message,'err'); }
  });
  $('#assetAssignPanel').classList.add('on'); $('#assetAssignPanel').setAttribute('aria-hidden','false');
}
function kickAutoplay(root){
  $$('video[autoplay]', root).forEach(v => {
    v.muted = true; v.defaultMuted = true; v.playsInline = true;
    const p = v.play();
    if (p && p.catch) p.catch(() => {});
  });
}
function skillPreviewMarkup(skill,variant='card'){
  if(skill.custom)return variant==='detail'?'<div class="skillStylePreview customSkillArt">✦</div>':'✦';
  if(skill.type==='music')return variant==='detail'?'<div class="skillStylePreview musicSkillArt"><span>'+esc(skill.icon||'♫')+'</span><small>Music direction for YuE 2</small></div>':'<span class="musicSkillGlyph">'+esc(skill.icon||'♫')+'</span>';
  const id=esc(skill.id);
  if(variant!=='detail')return '<span class="skillPreviewPair '+esc(variant)+'">'+
    (variant==='card'
      ? '<video src="/assets/skill-previews/'+id+'.mp4" poster="/assets/skill-previews/'+id+'.jpg" muted loop autoplay playsinline preload="metadata"></video><video src="/assets/skill-previews/'+id+'-reels-2.mp4" poster="/assets/skill-previews/'+id+'-reels-2.jpg" muted loop autoplay playsinline preload="metadata"></video>'
      : '<img src="/assets/skill-previews/'+id+'.jpg" alt="" loading="lazy"><img src="/assets/skill-previews/'+id+'-reels-2.jpg" alt="" loading="lazy">')+
  '</span>';
  const controls=' controls';
  return '<span class="skillPreviewPair '+esc(variant)+'">'+
    '<video src="/assets/skill-previews/'+id+'.mp4" poster="/assets/skill-previews/'+id+'.jpg" muted loop autoplay playsinline'+controls+' preload="metadata"></video>'+
    '<video src="/assets/skill-previews/'+id+'-reels-2.mp4" poster="/assets/skill-previews/'+id+'-reels-2.jpg" muted loop autoplay playsinline'+controls+' preload="metadata"></video>'+
  '</span>';
}
function bindSkillPreviewFallback(root){
  $$('video[src*="/assets/skill-previews/"]',root).forEach(video=>video.addEventListener('error',()=>{
    // Built-in previews always have a deterministic poster. A transient
    // range-request failure must not delete that useful thumbnail and turn
    // the whole skill into a placeholder.
    if(video.getAttribute('poster')){video.removeAttribute('autoplay');video.preload='none';return;}
    const pair=video.closest('.skillPreviewPair');
    const host=pair||video.parentElement;
    video.remove();
    if(pair&&pair.querySelector('video')){pair.classList.add('single');return;}
    if(!host)return;host.classList.add('customSkillArt');host.textContent='✦';
  },{once:true}));
}
function renderSkillsCenter() {
  const grid = $('#skillsGrid'); if (!grid) return; grid.innerHTML = '';
  const notice=$('#skillCatalogNotice');
  if(notice){notice.hidden=!SKILL_CATALOG_ERRORS.length;notice.replaceChildren();if(SKILL_CATALOG_ERRORS.length){const message=document.createElement('span');message.textContent=SKILL_CATALOG_ERRORS.join(' ');const retry=document.createElement('button');retry.className='btn';retry.textContent='Retry';retry.addEventListener('click',async()=>{retry.disabled=true;await loadSkillCatalog(true);renderSkillsCenter();});notice.append(message,retry);}}
  const q = ($('#skillSearch').value || '').toLowerCase();
  const projectStyles=(state.project_style_skills||[]).map(s=>{const owner=s.project_name||state.name,scenes=s.scene_count??state.scenes.length,characters=s.character_count??state.characters.length,anchor=s.anchor_media_name||(s.anchor_media_id&&mediaById(s.anchor_media_id)||{}).name;return {...s,projectStyle:true,custom:true,project_name:owner,description:'Created for '+owner+' from '+scenes+' generated scene'+(scenes===1?'':'s')+', '+characters+' character lock'+(characters===1?'':'s')+(anchor?', anchored to '+anchor:'')+'.'};});
  const catalog = [...ENGINE_SKILLS,...projectStyles,...customSkills(), ...SKILL_CATALOG];
  const skills = catalog.filter(s => {
    const group = s.kind==='engine' ? 'engine' : s.projectStyle ? 'project-style' : (s.custom ? 'custom' : ((s.source || '').includes('community') ? 'community' : 'prompt'));
    const type = s.type || 'video';
    return (skillTypeFilter === 'all' || type === skillTypeFilter) && (skillFilter === 'all' || group === skillFilter) && (s.name + ' ' + s.description).toLowerCase().includes(q);
  });
  if (!skills.length) {
    grid.innerHTML = '<div class="gempty"><div class="glyph">' + (skillTypeFilter === 'music' ? '♫' : '✣') + '</div><h2>No matching skills</h2><p>' + (skillTypeFilter === 'music' ? 'Music skills write the lyric and the style contract, never the audio. Try another scope or search.' : 'Try another type, scope, or search.') + '</p></div>';
    return;
  }
  for (const s of skills) {
    const card = document.createElement('button'); card.className = 'hubCard'; card.innerHTML = '<div class="skillArt'+(s.custom?' customSkillArt':'')+'">'+skillPreviewMarkup(s,'card')+'</div><div class="hubMeta"><h3></h3><p></p><span class="hubBadge"></span></div>';
    bindSkillPreviewFallback(card); card.querySelector('h3').textContent = s.name; card.querySelector('p').textContent = s.description; card.querySelector('.hubBadge').textContent = s.kind==='engine'?(s.installed?'Installed':'Install in Settings'):s.projectStyle?'Custom · project style':(s.custom ? 'Your prompt skill' : (s.source_label||'OpenMagia workflow'));
    card.addEventListener('click', () => s.kind==='engine'?openEngineSkillDetail(s):openSkillDetail(s)); grid.appendChild(card);
  }
  kickAutoplay(grid);
}
let skillDetailRequest=0;
async function openSkillDetail(s, origin='skills-menu') {
  const request=++skillDetailRequest,body=$('#skillDetailBody'),sheet=$('#skillDetail');
  const owner=s.project_name||state.name||'Untitled',anchor=s.anchor_media_name||(s.anchor_media_id&&mediaById(s.anchor_media_id)||{}).name||'Not recorded';
  const updated=s.updated?new Date(s.updated*1000).toLocaleString():'Not recorded';
  const context=s.projectStyle?'<div class="projectStyleContext"><div><span>Created for</span><strong>'+esc(owner)+'</strong></div><div><span>Continuity anchor</span><strong>'+esc(anchor)+'</strong></div><div><span>Evidence</span><strong>'+esc(String(s.scene_count??state.scenes.length))+' generated scenes · '+esc(String(s.character_count??state.characters.length))+' character locks</strong></div><div><span>Last updated</span><strong>'+esc(updated)+'</strong></div></div>':'';
  $('#skillDetailTitle').textContent=s.name;
  $('#skillDetailSubtitle').textContent=s.projectStyle?'Project-specific continuity created for '+owner:(s.custom?'Your custom skill':(s.source_label||'OpenMagia workflow'));
  const detailPreview=skillPreviewMarkup(s,'detail');
  body.innerHTML='<div class="skillDetailScroll">'+detailPreview+(s.projectStyle?'<span class="scopeLabel">PROJECT STYLE · '+esc(owner)+'</span>':'')+'<p class="skillDetailDescription"></p>'+context+'<p class="pickerDetailNote">'+(s.projectStyle?'Loading continuity profile…':'Loading complete skill specification…')+'</p></div>';
  body.querySelector('.skillDetailDescription').textContent=s.description;bindSkillPreviewFallback(body);kickAutoplay(body);
  revealSideSheet(sheet,$('.skillSheetPanel',sheet));
  let specification='';
  if(s.projectStyle)specification=s.prompt||'';
  else if(s.custom) specification=s.specification||('# '+s.name+'\n\n'+s.description);
  else try{if(s.type==='workflow'){const response=await fetch('/skills/openmagia/'+encodeURIComponent(s.id)+'/SKILL.md',{cache:'no-store'});if(!response.ok)throw new Error('Skill specification unavailable');specification=await response.text();}else {const contractName=s.type==='music'?'music-production-contract.md':'h3-production-contract.md',contractTitle=s.type==='music'?'Linked music production contract':'Linked H3 production contract';const [response,contract]=await Promise.all([fetch('/skills/openmagia/'+encodeURIComponent(s.id)+'/SKILL.md',{cache:'no-store'}),fetch('/skills/openmagia/references/'+contractName,{cache:'no-store'})]);if(!response.ok||!contract.ok)throw new Error('Skill specification unavailable');specification=(await response.text())+'\n\n---\n\n## '+contractTitle+'\n\n'+(await contract.text());}}catch(error){specification='This skill specification could not be loaded. OpenMagia will not substitute a different workflow.\n\n'+error.message;}
  if(request!==skillDetailRequest)return;
  body.innerHTML = '<div class="skillDetailScroll">'+detailPreview+(s.projectStyle?'<span class="scopeLabel">PROJECT STYLE · '+esc(owner)+'</span>':'')+'<p class="skillDetailDescription"></p>'+context+(s.user_prompt?'<div class="skillUseWhen"><span>Use this when</span><p>'+esc(s.user_prompt)+'</p></div>':'')+'<h3>'+(s.projectStyle?'Continuity specification':'Complete skill specification')+'</h3><pre class="skillSpec"></pre></div><div class="skillSheetFoot">'+(s.projectStyle?'<button class="btn ghost danger" id="deleteProjectStyle">Delete</button>':'')+'<button class="btn primary" id="useSkillBtn">'+(s.projectStyle?'Use project style':'Use Skill')+'</button></div>';
  body.querySelector('.skillDetailDescription').textContent=s.description;body.querySelector('.skillSpec').textContent=specification;bindSkillPreviewFallback(body);kickAutoplay(body);
  body.querySelector('#useSkillBtn').addEventListener('click', async() => {
    if(s.projectStyle){const profile={name:s.name,prompt:s.prompt,skill_id:s.id,source:'continuity'};await api('/api/project',{method:'POST',body:{style_profile:profile,style_enabled:true}});state.style_profile=profile;state.style_enabled=true;state.base_prompt=s.prompt;closeSkillDetail();setHubView('editor');setInspectorTab('generate');renderGenerate();toast(s.name+' applied to new generations','ok');return;}
    if(s.type==='workflow'){closeSkillDetail();openStoryboard();openTimelineMagia('storyboard');$('#magiaChatInput').value='Make a 30-second explainer with a presenter about ';$('#magiaChatInput').focus();return;}
    if(s.type==='music'){if(musicSkillId!==s.id)musicSkillCustomization='';musicSkillId=s.id;closeSkillDetail();setHubView('editor');setInspectorTab('generate');$('#genType').value='music';applyGenerationType();renderMusicSkills();$('#musicPrompt').focus();toast(s.name+' added to the music prompt','ok');return;}
    s.specification=specification;activePromptSkill=s;closeSkillDetail();setHubView('editor');setInspectorTab('generate');renderActivePromptSkill();$('#genPrompt').focus();toast(s.name+' attached to the prompt','ok');
  });
  const del=body.querySelector('#deleteProjectStyle');if(del)del.addEventListener('click',async()=>{if(!confirm('Delete this project style? New generations will stop using it if it is active.'))return;await api('/api/project/styles/'+encodeURIComponent(s.id),{method:'DELETE'});state.project_style_skills=(state.project_style_skills||[]).filter(x=>x.id!==s.id);if((state.style_profile||{}).skill_id===s.id){state.style_profile={name:'No project style',prompt:'',skill_id:null,source:'custom'};state.base_prompt='';}closeSkillDetail();renderSkillsCenter();toast('Project style deleted','ok');});
}
const HUASHU_MOTION_CREDITS='<h3>License and credits</h3>'+
  '<p class="skillDetailDescription">Huashu Motion is made by Huashu (花叔). Its code and docs are MIT licensed, © 2026 Huashu. The preview clips above come from its README and were made with it.</p>'+
  '<p class="skillDetailDescription">Bundled parts keep their own licenses. GSAP 3.14.2 uses the GSAP Standard License from Webflow, three.js is MIT, and the fonts are SIL Open Font License 1.1. The default music library is AI-made by the author, free for any use, with no warranty. Instrument samples and voice models download from their own sources when first used.</p>'+
  '<p class="skillDetailDescription">The “bean Huashu” cartoon character is the author’s likeness. It is not MIT and is licensed only to demonstrate Huashu Motion, so OpenMagia does not use it.</p>'+
  '<p class="skillDetailDescription">Films of 4 seconds or longer end with a small “Made with huashu-motion” signature, which can be turned off.</p>'+
  '<h3>Limits</h3>'+
  '<p class="skillDetailDescription">It cannot hear: the last listen to the music is yours. It does not generate people or live footage, since everything is drawn in code. Results depend on the AI model that writes the film.</p>'+
  '<div class="skillCredits"><a class="btn ghost" href="https://github.com/alchaincyf/huashu-motion" target="_blank" rel="noopener">Huashu Motion on GitHub ↗</a><a class="btn ghost" href="https://github.com/alchaincyf/huashu-motion/blob/main/THIRD_PARTY.md" target="_blank" rel="noopener">Third-party licenses ↗</a></div>';
async function openEngineSkillDetail(s){
  const request=++skillDetailRequest,body=$('#skillDetailBody'),sheet=$('#skillDetail');
  $('#skillDetailTitle').textContent=s.name;
  $('#skillDetailSubtitle').textContent='Huashu Motion · MIT'+(s.installed?'':' · not installed');
  const foot='<div class="skillSheetFoot"><button class="btn primary" id="engineSkillManage">'+(s.installed?'Manage in Settings':'Install in Settings')+'</button></div>';
  body.innerHTML='<div class="skillDetailScroll">'+skillPreviewMarkup(s,'detail')+'<p class="skillDetailDescription"></p>'+HUASHU_MOTION_CREDITS+(s.installed?'<h3>Complete skill specification</h3><pre class="skillSpec">Loading…</pre>':'')+'</div>'+foot;
  body.querySelector('.skillDetailDescription').textContent=s.description;
  bindSkillPreviewFallback(body);kickAutoplay(body);
  body.querySelector('#engineSkillManage').addEventListener('click',openModelsSkillsTab);
  revealSideSheet(sheet,$('.skillSheetPanel',sheet));
  if(!s.installed)return;
  let text='';
  try{const response=await fetch('/api/skills/engines/'+encodeURIComponent(s.id)+'/SKILL.md',{cache:'no-store'});if(!response.ok)throw new Error('This skill specification could not be loaded.');text=await response.text();}catch(error){text=error.message;}
  if(request!==skillDetailRequest)return;
  const spec=body.querySelector('.skillSpec');if(spec)spec.textContent=text;
}
function closeSkillDetail(){ skillDetailRequest++;sideSheetOpenToken++;$('#skillDetail').classList.remove('on'); $('#skillDetail').setAttribute('aria-hidden','true'); }

/* ---------------- render all ---------------- */
function renderAll() {
  const generateScroller=$('.generateScroll'),generateScrollTop=generateScroller?generateScroller.scrollTop:0;
  renderHeader();
  renderGallery();
  renderTimeline();
  renderMedia();
  const active = document.activeElement;
  const editingInspector = active && $('#inspector').contains(active) && (['INPUT','TEXTAREA','SELECT'].includes(active.tagName) || active.isContentEditable);
  if (!editingInspector) renderInspector({preserveScroll:true});
  renderGenerate();
  if(generateScroller&&inspectorTab==='generate')requestAnimationFrame(()=>{generateScroller.scrollTop=generateScrollTop;});
  renderCast();
  renderSideProjects();
  updateModelInstallProgress();
  const modelFingerprint=modelSettingsFingerprint(engine);
  if(hubView==='settings'&&modelFingerprint!==settingsModelFingerprint)renderSettings();
  updateDetachAudioTool();
  // Hub grids own their DOM lifecycle. The generation poll must not rebuild
  // Assets or it resets scroll anchoring and flashes every thumbnail.
  // Do not rebuild the Skills grid during the 1.5s generation poll: replacing
  // its video nodes makes autoplay previews flash and restart.
  // preview empty state
  const hasPreview = hasVisualTimelineContent();
  const empty = $('#previewEmpty');
  empty.style.display = hasPreview ? 'none' : 'flex';
  $('#preview').style.visibility = hasPreview ? 'visible' : 'hidden';
}
/* ---------------- events ---------------- */
/* ---------------- OpenMagia plugin host ---------------- */
const PLUGIN_PERMISSION_COPY={'output.open':['Open program output','Open a clean live picture window for OBS capture. Audio stays in the editor browser.'],'project.read':['Read project','Read active project metadata.'],'project.write':['Change project','Update project settings through reviewed actions.'],'media.read':['Read media','Read media metadata, folders, and status.'],'media.write':['Change media','Create, rename, move, or remove media.'],'timeline.read':['Read timeline','Read tracks, clips, selection, and playhead.'],'timeline.write':['Change timeline','Add and edit tracks and clips.'],'generation.read':['Read generations','Read queued, running, completed, and failed scenes.'],'generation.create':['Create generations','Submit or cancel generation jobs.'],'generation.events':['Generation events','Receive queued, progress, completed, failed, and cancelled updates.'],'notifications.email':['Send email','Send through the configured SMTP account.'],'notifications.imessage':['Send iMessage','Ask macOS Messages to send to the configured recipient.'],'storage':['Plugin storage','Save this plugin’s settings locally.']};
function pluginAssetUrl(p,f){return p&&p[f]?'/api/plugins/'+encodeURIComponent(p.id)+'/assets/'+String(p[f]).split('/').map(encodeURIComponent).join('/'):'';}
async function loadPluginCatalog(){const r=await api('/api/plugins');pluginCatalog=r.plugins||[];bundledPlugins=r.bundled||[];return pluginCatalog;}
function closePluginManager(){const s=$('#pluginSheet');s.classList.remove('on');s.setAttribute('aria-hidden','true');}
async function openPluginManager(){const s=$('#pluginSheet');s.classList.add('on');s.setAttribute('aria-hidden','false');$('#pluginSheetBody').innerHTML='<div class="pluginEmpty"><h3>Loading plugins…</h3></div>';try{await loadPluginCatalog();renderPluginManager();}catch(e){toast(e.message,'err');}}
function pluginCardHtml(p){const cover=pluginAssetUrl(p,'cover');return '<article class="pluginCard" data-plugin="'+esc(p.id||'')+'">'+(cover?'<img class="pluginCover" src="'+esc(cover)+'" alt="">':'<div class="pluginCover"></div>')+'<div class="pluginCardBody"><div><h3>'+esc(p.name||p.id||'Missing plugin')+'</h3><p>'+esc(p.error||p.description||'')+'</p><div class="pluginMeta"><span>v'+esc(p.version||'—')+'</span><span>'+(p.enabled?'Enabled':'Disabled')+'</span>'+(p.missing?'<span>Missing files</span>':'')+'</div></div><div class="pluginCardActions">'+(!p.missing?'<button class="btn ghost" data-plugin-configure>Manage</button>'+(p.enabled?'<button class="btn primary" data-plugin-run>Open</button>':''):'')+'</div></div></article>';}
function renderPluginManager(){const body=$('#pluginSheetBody'),foot=$('#pluginSheetFoot');foot.innerHTML='';if(pluginTab==='store'){body.innerHTML='<div class="pluginEmpty"><div><h3>Plugin Store · Coming soon</h3><p>Browse reviewed community plugins in a future release. Developers can load unpacked plugins today.</p></div></div>';return;}if(pluginTab==='develop'){body.innerHTML='<div class="pluginLoadForm"><div><h3>Load unpacked plugin</h3><button class="btn ghost" id="loadObsPlugin">Load bundled OBS Output</button><p>Enter a plugin folder or its <code>openmagia-plugin.json</code> path. Source stays in its independent repository.</p></div><label>Plugin path<input id="pluginPath" class="txt" placeholder="/absolute/path/to/plugin"></label><div class="pluginDevActions"><button id="pluginLogsBtn" class="btn ghost">View logs</button><button id="pluginLoadBtn" class="btn primary">Load plugin</button></div></div>';$('#loadObsPlugin').addEventListener('click',()=>{const plugin=bundledPlugins.find(p=>p.name==='OBS Output');if(!plugin)return toast('Restart OpenMagia to load the bundled OBS plugin.','warn');$('#pluginPath').value=plugin.path;$('#pluginLoadBtn').click();});$('#pluginLoadBtn').addEventListener('click',async()=>{const path=$('#pluginPath').value.trim();if(!path)return toast('Enter a plugin folder or manifest path.','err');try{const loaded=await api('/api/plugins/load',{method:'POST',body:{path}});await loadPluginCatalog();pluginTab='installed';$$('[data-plugin-tab]').forEach(x=>x.classList.toggle('on',x.dataset.pluginTab==='installed'));renderPluginPermissionReview(loaded.id);}catch(e){toast(e.message,'err');}});$('#pluginLogsBtn').addEventListener('click',renderPluginLogs);return;}body.innerHTML=pluginCatalog.length?'<div class="pluginGrid">'+pluginCatalog.map(pluginCardHtml).join('')+'</div>':'<div class="pluginEmpty"><div><h3>No plugins loaded</h3><p>Open Development and load an unpacked plugin from its repository.</p></div></div>';$$('[data-plugin-configure]',body).forEach(b=>b.addEventListener('click',()=>renderPluginPermissionReview(b.closest('[data-plugin]').dataset.plugin)));$$('[data-plugin-run]',body).forEach(b=>b.addEventListener('click',()=>runPlugin(b.closest('[data-plugin]').dataset.plugin)));}
function renderPluginPermissionReview(id){const p=pluginCatalog.find(x=>x.id===id);if(!p)return renderPluginManager();const permissions=p.permissions||[],grants=new Set(p.grants||[]),body=$('#pluginSheetBody');body.innerHTML='<div class="pluginLoadForm"><div><button id="pluginReviewBack" class="sheetFolderBack">← Installed</button><h3>'+esc(p.name)+'</h3><p>'+esc(p.description)+'</p></div><div><h3>Permissions</h3><p>Approve only what this plugin needs. Disabled capabilities remain outside its sandbox.</p></div><div class="pluginPermissionList">'+permissions.map(permission=>{const copy=PLUGIN_PERMISSION_COPY[permission]||[permission,''];return '<label class="pluginPermission"><input type="checkbox" value="'+esc(permission)+'" '+(grants.has(permission)?'checked':'')+'><span><strong>'+esc(copy[0])+'</strong><small>'+esc(copy[1])+'</small></span></label>';}).join('')+'</div><div class="pluginDevActions"><button id="pluginRemove" class="btn danger">Remove</button><button id="pluginSavePermissions" class="btn primary">'+(p.enabled?'Save permissions':'Approve and enable')+'</button></div></div>';$('#pluginReviewBack').addEventListener('click',renderPluginManager);$('#pluginRemove').addEventListener('click',async()=>{if(!confirm('Remove this plugin from OpenMagia? Its source folder will not be deleted.'))return;await api('/api/plugins/'+encodeURIComponent(id),{method:'DELETE'});await loadPluginCatalog();renderPluginManager();syncPluginBackgrounds();});$('#pluginSavePermissions').addEventListener('click',async()=>{const selected=$$('.pluginPermission input:checked',body).map(i=>i.value);if(selected.length!==permissions.length)return toast('Approve every requested permission to enable this plugin.','err');try{await api('/api/plugins/'+encodeURIComponent(id),{method:'POST',body:{enabled:true,grants:selected}});await loadPluginCatalog();renderPluginManager();syncPluginBackgrounds();toast(p.name+' enabled','ok');}catch(e){toast(e.message,'err');}});}
async function renderPluginLogs(){const body=$('#pluginSheetBody');body.innerHTML='<div class="pluginLoadForm"><button id="pluginLogsBack" class="sheetFolderBack">← Development</button><h3>Plugin log</h3><pre class="pluginLogs">Loading…</pre></div>';$('#pluginLogsBack').addEventListener('click',renderPluginManager);try{const r=await api('/api/plugins/logs');$('.pluginLogs',body).textContent=(r.logs||[]).map(x=>new Date(x.time*1000).toLocaleString()+'  '+String(x.level||'info').toUpperCase()+'  '+x.pluginId+'\n'+x.message).join('\n\n')||'No plugin events yet.';}catch(e){$('.pluginLogs',body).textContent=e.message;}}
function closePluginRunner(){const r=$('#pluginRunner');r.classList.remove('on');r.setAttribute('aria-hidden','true');$('#pluginFrame').src='about:blank';activePlugin=null;}
function runPlugin(id){const p=pluginCatalog.find(x=>x.id===id&&x.enabled);if(!p)return;activePlugin=p;closePluginManager();$('#pluginRunnerTitle').textContent=p.name;$('#pluginRunnerSubtitle').textContent=p.description;$('#pluginFrame').src=pluginAssetUrl(p,'ui');const r=$('#pluginRunner');r.classList.add('on');r.setAttribute('aria-hidden','false');}
function bindPluginWindowDrag(){const handle=$('#pluginRunnerDrag'),win=$('.pluginWindow');let origin=null;handle.addEventListener('pointerdown',event=>{if(event.target.closest('button'))return;const box=win.getBoundingClientRect();origin={x:event.clientX,y:event.clientY,left:box.left,top:box.top};handle.setPointerCapture(event.pointerId);});handle.addEventListener('pointermove',event=>{if(!origin)return;const left=Math.max(0,Math.min(innerWidth-win.offsetWidth,origin.left+event.clientX-origin.x));const top=Math.max(0,Math.min(innerHeight-48,origin.top+event.clientY-origin.y));win.style.left=left+'px';win.style.top=top+'px';win.style.right='auto';});const stop=()=>{origin=null;};handle.addEventListener('pointerup',stop);handle.addEventListener('pointercancel',stop);}
function pluginWorkItems(){
  const scenes=(state&&state.scenes||[]).map(s=>({kind:'scene',id:s.id,name:s.name,status:s.status,error:s.error||null,progress:s.progress||null,generationType:s.generation_type||'video'}));
  const sheets=(state&&state.sheets||[]).map(s=>({kind:'sheet',id:s.id,name:s.name||'Character sheet',status:s.status,error:s.error||null,progress:s.progress||null,generationType:'sheet'}));
  return scenes.concat(sheets);
}
function pluginContext(){const items=pluginWorkItems();return {project:state?{slug:state.slug,name:state.name,aspect:state.aspect}:null,generations:items.filter(i=>i.kind==='scene'),sheets:items.filter(i=>i.kind==='sheet'),pending:items.filter(i=>i.status==='queued'||i.status==='running').length,selection:sel,playhead:playTime};}
// Each plugin must receive an event exactly once. A plugin that has a background
// frame also receives it when its window is open, so delivering to both sent
// every notification twice while the window was in front of the editor.
function postPluginEvent(event){
  const frames=[...pluginBackgroundFrames.values()];
  const covered=new Set(frames.map(f=>f.dataset.pluginId));
  if(activePlugin&&!covered.has(activePlugin.id)&&$('#pluginFrame').contentWindow)frames.push($('#pluginFrame'));
  for(const f of frames)f.contentWindow&&f.contentWindow.postMessage({source:'openmagia-host',type:'event',event},'*');
}
function postPluginInit(frame,p,mode){frame.contentWindow&&frame.contentWindow.postMessage({source:'openmagia-host',type:'init',mode,plugin:{id:p.id,name:p.name,version:p.version,permissions:p.grants||[],settings:p.settings||{}},context:pluginContext()},'*');}
function syncPluginBackgrounds(){const wanted=new Map(pluginCatalog.filter(p=>p.enabled&&(p.grants||[]).includes('generation.events')&&!p.missing).map(p=>[p.id,p]));for(const [id,f] of pluginBackgroundFrames)if(!wanted.has(id)){f.remove();pluginBackgroundFrames.delete(id);}for(const [id,p] of wanted)if(!pluginBackgroundFrames.has(id)){const f=document.createElement('iframe');f.hidden=true;f.sandbox='allow-scripts allow-forms';f.dataset.pluginId=id;f.src=pluginAssetUrl(p,'ui');f.addEventListener('load',()=>postPluginInit(f,p,'background'));document.body.appendChild(f);pluginBackgroundFrames.set(id,f);}}
// Accumulates outcomes between drains so "all done" can report a real tally,
// which is the one message a multi-scene storyboard actually wants.
let pluginRunTally={ready:0,error:0,cancelled:0,startedAt:null};
function publishPluginGenerationEvents(){
  if(!state)return;
  const current=new Map(pluginWorkItems().map(item=>[item.kind+':'+item.id,item]));
  if(!pluginGenerationSnapshot.size){
    pluginGenerationSnapshot=current;
    pluginRunTally.startedAt=current.size?[...current.values()].some(i=>i.status==='queued'||i.status==='running')?Date.now():null:null;
    return;
  }
  const busy=s=>s==='queued'||s==='running';
  for(const [key,item] of current){
    const before=pluginGenerationSnapshot.get(key);
    if(before&&before.status===item.status&&JSON.stringify(before.progress)===JSON.stringify(item.progress))continue;
    const name=before?before.status===item.status?'generation.updated':(before.status==='queued'&&item.status==='running')?'generation.started':(item.status==='ready'?'generation.completed':(item.status==='error'?'generation.failed':'generation.updated')):'generation.queued';
    if(item.status==='ready')pluginRunTally.ready++;else if(item.status==='error')pluginRunTally.error++;
    postPluginEvent({name,generation:item,previousStatus:before?before.status:null,project:{slug:state.slug,name:state.name}});
  }
  // Cancelling deletes the scene record on the server, so a job that vanishes
  // while pending is the only observable signal that it was cancelled.
  for(const [key,before] of pluginGenerationSnapshot){
    if(current.has(key)||!busy(before.status))continue;
    pluginRunTally.cancelled++;
    postPluginEvent({name:'generation.cancelled',generation:before,previousStatus:before.status,project:{slug:state.slug,name:state.name}});
  }
  const stillPending=[...current.values()].some(i=>busy(i.status));
  const hadWork=pluginRunTally.startedAt!==null||[...pluginGenerationSnapshot.values()].some(i=>busy(i.status));
  if(!stillPending&&hadWork&&(pluginRunTally.ready||pluginRunTally.error||pluginRunTally.cancelled)){
    postPluginEvent({name:'queue.drained',tally:{...pluginRunTally},elapsedSeconds:pluginRunTally.startedAt?Math.round((Date.now()-pluginRunTally.startedAt)/1000):null,project:{slug:state.slug,name:state.name}});
    pluginRunTally={ready:0,error:0,cancelled:0,startedAt:null};
  }else if(stillPending&&pluginRunTally.startedAt===null)pluginRunTally.startedAt=Date.now();
  pluginGenerationSnapshot=current;
}
window.addEventListener('message',async event=>{const rf=$('#pluginFrame'),background=[...pluginBackgroundFrames.values()],frame=event.source===rf.contentWindow?rf:background.find(x=>x.contentWindow===event.source);if(!frame)return;const p=pluginCatalog.find(x=>x.id===(frame===rf?activePlugin?.id:frame.dataset.pluginId)&&x.enabled),msg=event.data||{};if(!p||msg.source!=='openmagia-plugin')return;if(msg.type==='ready'){postPluginInit(frame,p,frame===rf?'ui':'background');return;}if(msg.type!=='request')return;const reply={source:'openmagia-host',type:'response',requestId:msg.requestId};try{const grants=new Set(p.grants||[]),params=msg.params||{};if(msg.method==='context.get'){if(!grants.has('generation.read')&&!grants.has('project.read'))throw new Error('Permission denied');reply.result=pluginContext();}else if(msg.method==='settings.get'){if(!grants.has('storage'))throw new Error('Permission denied');reply.result=p.settings||{};}else if(msg.method==='settings.set'){if(!grants.has('storage'))throw new Error('Permission denied');const updated=await api('/api/plugins/'+encodeURIComponent(p.id)+'/settings',{method:'POST',body:{settings:params.settings||{}}});p.settings=updated.settings||{};
            // A background frame only receives settings at init, so without this
            // a preference change would not take effect until the page reloaded —
            // a hidden frame keeps sending with stale rules.
            for(const bg of pluginBackgroundFrames.values())if(bg.dataset.pluginId===p.id)postPluginInit(bg,p,'background');
            reply.result=p.settings;}else if(msg.method==='notifications.send'){if(!grants.has('notifications.'+params.channel))throw new Error('Permission denied');reply.result=await api('/api/plugins/'+encodeURIComponent(p.id)+'/notify',{method:'POST',body:params});}else if(msg.method==='log'){reply.result=await api('/api/plugins/'+encodeURIComponent(p.id)+'/log',{method:'POST',body:params});}else if(msg.method==='output.open'){if(!grants.has('output.open'))throw new Error('Permission denied');reply.result=openProgramOutput();}else if(msg.method==='ui.close'){closePluginRunner();reply.result={ok:true};}else throw new Error('Unknown plugin API method: '+msg.method);}catch(e){reply.error=e.message||String(e);}event.source.postMessage(reply,'*');});

function bindEvents() {
  $$('[data-inspector-tab]').forEach(b => b.addEventListener('click', () => setInspectorTab(b.dataset.inspectorTab)));
  bindPanelResize($('#mediaResize'), '--media-w', 180, 420, false);
  bindPanelResize($('#inspectorResize'), '--inspector-w', 280, 520, true);
  $('#playBtn').addEventListener('click', togglePlay);
  $('#toStart').addEventListener('click', () => seekTo(0));
  $('#toEnd').addEventListener('click', () => seekTo(timelineEnd()));
  $('#prevFrame').addEventListener('click', () => stepFrame(-1));
  $('#nextFrame').addEventListener('click', () => stepFrame(1));
  syncLoopButton();
  $('#loopBtn').addEventListener('click', () => { loop = !loop;localStorage.setItem('openmagia-loop',String(loop));syncLoopButton(); });
  $('#programOutputBtn').addEventListener('click',()=>{try{openProgramOutput();}catch(error){toast(error.message,'err');}});
  $('#muteBtn').addEventListener('click', () => { globalMute = !globalMute; syncGlobalMuteButton(); if (!globalMute && playing) unlockAudio(); else updateAudio(playTime); });
  $('#pluginsBtn').addEventListener('click', openPluginManager);
  $('#pluginSheetClose').addEventListener('click', closePluginManager);$('#pluginSheetScrim').addEventListener('click',closePluginManager);
  $('#pluginRunnerClose').addEventListener('click',closePluginRunner);bindPluginWindowDrag();
  $$('[data-plugin-tab]').forEach(button=>button.addEventListener('click',()=>{pluginTab=button.dataset.pluginTab;$$('[data-plugin-tab]').forEach(x=>x.classList.toggle('on',x===button));renderPluginManager();}));
  $('#splitBtn').addEventListener('click', splitAtPlayhead);
  $('#timelineMagiaBtn').addEventListener('click',openTimelineMagia);
  bindMagiaChat();
  $('#undoBtn').addEventListener('click', undoTimeline);
  $('#freezeBtn').addEventListener('click', freezeAtPlayhead);
  $('#frameBtn').addEventListener('click', extractFrameAtPlayhead);
  $('#detachAudioBtn').addEventListener('click',()=>{const c=sel&&sel.type==='clip'?findClip(sel.id):null;if(c)detachAudio(c,true);});
  $('#zoomIn').addEventListener('click', () => zoomTimeline(1));
  $('#zoomOut').addEventListener('click', () => zoomTimeline(-1));
  const zoomSlider = $('#zoomSlider');
  if (zoomSlider) { syncZoomUi(); zoomSlider.addEventListener('input', () => setZoom(+zoomSlider.value)); }
  $('#tlScroll').addEventListener('scroll',extendTimelineCanvas,{passive:true});
  // timeline resize + maximize
  const footer = $('#timeline');
  const resize = $('#tlResize');
  resize.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    const startY = e.clientY; const startH = footer.offsetHeight;
    resize.setPointerCapture && resize.setPointerCapture(e.pointerId);
    const move = (ev) => { const h = clamp(startH + (startY - ev.clientY), 250, window.innerHeight * 0.8); document.body.style.setProperty('--timeline-h', h + 'px'); footer.classList.remove('maximized'); };
    const up = () => {saveProjectLayout();window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
  });
  const maxBtn = $('#tlMaxBtn');
  const toggleMax = () => {
    const on = !footer.classList.contains('maximized');
    footer.classList.toggle('maximized', on);
    maxBtn.classList.toggle('on', on);
    $('#tlMaxLabel').textContent = on ? 'Collapse' : 'Expand';
    saveProjectLayout();
  };
  maxBtn.addEventListener('click', toggleMax);
  $('#tlHead .t').addEventListener('dblclick', toggleMax);
  const addTrack = (kind) => api('/api/tracks', { method: 'POST', body: { kind } }).then(() => { toast('Added ' + kind + ' track', 'ok'); refresh(); }).catch(e => toast(e.message, 'err'));
  $('#addVTrack').addEventListener('click', () => addTrack('video'));
  $('#addATrack').addEventListener('click', () => addTrack('audio'));
  $('#exportBtn').addEventListener('click', openExportMenu);
  document.addEventListener('pointerdown',event=>{if(!event.target.closest('.exportWrap'))closeExportMenu();});
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!$('#exportMenu').hidden){event.stopPropagation();closeExportMenu();$('#exportBtn').focus();}});
  $('#importBtn').addEventListener('click', () => $('#importFile').click());
  $('#importFile').addEventListener('change', (e) => { if (e.target.files.length) importFiles(Array.from(e.target.files)); e.target.value = ''; });
  // project name
  $('#projectName').addEventListener('change', (e) => api('/api/project', { method: 'POST', body: { name: e.target.value } }).catch(() => {}));
  $('#projectLibraryCrumb').addEventListener('click', () => setHubView('projects'));
  $('#logoHome').addEventListener('click', () => setHubView('projects'));
  // projects gallery
  $('#projectsBtn').addEventListener('click', openGallery);
  $('#galleryNew').addEventListener('click', newProject);
  $$('.sideNavItem').forEach(b => b.addEventListener('click', () => setHubView(b.dataset.view)));
  $('#projectSearch').addEventListener('input', renderGallery);
  const projectSortSelect=$('#projectSort');
  projectSortSelect.value=projectSort;
  projectSortSelect.addEventListener('change',e=>{projectSort=e.target.value;localStorage.setItem('omProjectSort',projectSort);renderGallery();});
  $('#assetSearch').addEventListener('input', renderAssetCenter);
  $('#assetImport').addEventListener('click', () => $('#importFile').click());
  $('#assetAssignPanel .detailScrim').addEventListener('click', () => { $('#assetAssignPanel').classList.remove('on'); $('#assetAssignPanel').setAttribute('aria-hidden','true'); });
  $('#assetAssignPanel .detailClose').addEventListener('click', () => { $('#assetAssignPanel').classList.remove('on'); $('#assetAssignPanel').setAttribute('aria-hidden','true'); });
  $$('[data-asset-filter]').forEach(b => b.addEventListener('click', () => { assetFilter = b.dataset.assetFilter; $$('[data-asset-filter]').forEach(x => x.classList.toggle('on', x === b)); renderAssetCenter(); }));
  $('#skillSearch').addEventListener('input', renderSkillsCenter);
  $('#addCustomSkill').addEventListener('click', openCustomSkillSheet);
  $$('[data-skill-filter]').forEach(b => b.addEventListener('click', () => { skillFilter = b.dataset.skillFilter; $$('[data-skill-filter]').forEach(x => x.classList.toggle('on', x === b)); renderSkillsCenter(); }));
  $$('[data-skill-type]').forEach(b => b.addEventListener('click', () => { skillTypeFilter = b.dataset.skillType; $$('[data-skill-type]').forEach(x => x.classList.toggle('on', x === b)); renderSkillsCenter(); }));
  $('#skillDetail .sheetScrim').addEventListener('click', closeSkillDetail);
  $('#skillDetail .detailClose').addEventListener('click', closeSkillDetail);
  $('#modelUninstallScrim').addEventListener('click',closeModelUninstall);$('#modelUninstallClose').addEventListener('click',closeModelUninstall);$('#modelUninstallCancel').addEventListener('click',closeModelUninstall);
  $('#modelUninstallConfirm').addEventListener('click',async()=>{if(!modelUninstallState)return;const button=$('#modelUninstallConfirm');button.disabled=true;if(modelUninstallState.engine){try{const result=await api('/api/skills/engines/'+modelUninstallState.engine,{method:'DELETE'});toast('Removed '+(result.removed||'Huashu Motion'),'ok');closeModelUninstall();await refresh(true);await loadSkillCatalog(true);renderSettings();}catch(error){button.disabled=false;toast(error.message,'err');}return;}try{const result=await api('/api/models/installations/'+modelUninstallState.installationId,{method:'DELETE'});toast('Removed '+result.removed,'ok');closeModelUninstall();await refresh(true);renderSettings();}catch(error){button.disabled=false;toast(error.message,'err');}});
  $('#modelLicenseScrim').addEventListener('click',closeModelLicense);$('#modelLicenseClose').addEventListener('click',closeModelLicense);$('#modelLicenseCancel').addEventListener('click',closeModelLicense);
  $('#modelLicenseConfirm').addEventListener('click',async()=>{if(!modelLicenseState)return;const button=$('#modelLicenseConfirm'),component=modelLicenseState.component,name=modelLicenseState.name;button.disabled=true;if(modelLicenseState.engine){try{await api('/api/skills/engines/'+modelLicenseState.engine+'/install',{method:'POST',body:{accepted_license:true}});toast(name+' download started','ok');closeModelLicense();await refresh(true);renderSettings();}catch(error){button.disabled=false;toast(error.message,'err');}return;}try{await api('/api/models/install',{method:'POST',body:{component,accepted_license:true}});localStorage.setItem('openmagiaH3LicenseAccepted','true');toast(name+' download started','ok');closeModelLicense();await refresh();renderSettings();}catch(error){button.disabled=false;toast(error.message,'err');}});
  // generate
  $('#genBtn').addEventListener('click', generate);
  $('#genType').value='video';
  $('#genType').addEventListener('change',applyGenerationType);
  $('#storyboardClose').addEventListener('click',closeStoryboard);
  $('#storyboardPickerClose').addEventListener('click',closeStoryboardReferencePicker);$('#storyboardPickerCancel').addEventListener('click',closeStoryboardReferencePicker);$('#storyboardPickerScrim').addEventListener('click',closeStoryboardReferencePicker);$('#storyboardPickerApply').addEventListener('click',applyStoryboardReferencePicker);$('#storyboardPickerSearch').addEventListener('input',event=>{if(!storyboardPickerState)return;storyboardPickerState.q=event.target.value;renderStoryboardReferencePicker();});
  $('#storyboardAdd').addEventListener('click',()=>{const draft=ensureStoryboardDraft();draft.scenes.push(storyboardNewCard(draft.scenes.length));renderStoryboard();scheduleStoryboardSave();requestAnimationFrame(()=>{const row=$('#storyboardScenes');row.scrollTo({left:row.scrollWidth,behavior:'smooth'});});});
  $('#storyboardMagia').addEventListener('click',openMagia);$('#magiaClose').addEventListener('click',closeMagia);$('#magiaCancel').addEventListener('click',closeMagia);$('#magiaScrim').addEventListener('click',closeMagia);$('#magiaDuration').addEventListener('input',updateMagiaPlan);$('#magiaOptimize').addEventListener('change',updateMagiaPlan);$('#magiaAddCast').addEventListener('click',()=>openStoryboardReferencePicker(magiaCard,0,'cast'));$('#magiaAddReferences').addEventListener('click',()=>openStoryboardReferencePicker(magiaCard,0,'references'));$('#magiaAddSkill').addEventListener('click',()=>openStoryboardReferencePicker(magiaCard,0,'skill'));$('#magiaCreate').addEventListener('click',createMagiaStoryboard);
  $('#storyboardGenerate').addEventListener('click',generateStoryboard);
  $('#continuityReviewClose').addEventListener('click',closeContinuityReview);$('#continuityReviewCancel').addEventListener('click',closeContinuityReview);$('#continuityReviewScrim').addEventListener('click',closeContinuityReview);$('#continuityReviewConfirm').addEventListener('click',confirmContinuityReview);
  $('#storyboardStyle').addEventListener('input',scheduleStoryboardSave);
  $('#storyboardStyleExpand').addEventListener('click',()=>{const body=$('#storyboardStyleBody');body.hidden=!body.hidden;$('#storyboardStyleExpand').setAttribute('aria-expanded',String(!body.hidden));});
  $('#storyboardStyleEnabled').addEventListener('change',event=>{ensureStoryboardDraft().use_project_style=event.target.checked;scheduleStoryboardSave();});
  $('#sharedStyleEnabled').addEventListener('change',async event=>{const enabled=event.target.checked;state.style_enabled=enabled;try{await api('/api/project',{method:'POST',body:{style_enabled:enabled}});}catch(error){toast(error.message,'err');}});
  ['#storyboardAspect','#storyboardResolution','#storyboardSteps','#storyboardSeed','#storyboardAudioMode','#storyboardAudioNotes'].forEach(id=>$(id).addEventListener('change',scheduleStoryboardSave));
  $('#storyboardQuality').addEventListener('change',()=>{const h3mlx=engine&&engine.h3_backend==='h3mlx';$('#storyboardSteps').value=({balanced:20,high:30,reference:h3mlx?30:50})[$('#storyboardQuality').value]||30;scheduleStoryboardSave();});
  document.addEventListener('keydown',event=>{if(event.key!=='Escape')return;if($('#magiaEditsSheet')?.classList.contains('on'))closeMagiaEdits();else if($('#musicLyricsSheet').classList.contains('on'))closeMusicLyricsSheet();else if($('#modelLicenseSheet').classList.contains('on'))closeModelLicense();else if($('#modelUninstallSheet').classList.contains('on'))closeModelUninstall();else if($('#timelineMagiaSheet').classList.contains('on'))closeTimelineMagia();else if($('#continuityReviewSheet').classList.contains('on'))closeContinuityReview();else if($('#storyboardReferencePicker').classList.contains('on'))closeStoryboardReferencePicker();else if($('#magiaSheet').classList.contains('on'))closeMagia();else if($('#storyboardWorkspace').classList.contains('on')&&!storyboardSubmitting)closeStoryboard();});
  $('#genAspect').addEventListener('change',e=>setProjectAspect(e.target.value));
  $('#sharedStyleExpand').addEventListener('click',()=>{const body=$('#sharedStyleBody'),card=$('#sharedStyleDetails'),expanded=body.hidden;body.hidden=!expanded;card.classList.toggle('expanded',expanded);$('#sharedStyleExpand').setAttribute('aria-expanded',expanded?'true':'false');if(expanded)requestAnimationFrame(()=>$('#genStyle').focus({preventScroll:true}));});
  $('#styleRefineBtn').addEventListener('click', async event => {event.preventDefault();event.stopPropagation();
    // Save the authored source before opening a sheet or changing views. A
    // background project refresh must never replace an unsaved style draft.
    const prompt=$('#genStyle').value.trim(),profile={name:prompt?'Custom project style':'No project style',prompt,skill_id:null,source:'custom'};
    state.style_profile=profile;state.base_prompt=prompt;
    state.style_enabled=true;
    try{await api('/api/project',{method:'POST',body:{style_profile:profile,style_enabled:true}});}catch(error){toast('Shared style could not be saved: '+error.message,'err');return;}
    if(!engine||!engine.formatter){toast('Shared style was saved. Install Prompt refinement in Models to refine it.','warn');setHubView('settings');return;}openPromptSheet('style');
  });
  $('#modelPickerBtn').addEventListener('click', () => openComposerPicker('models'));
  $('#sourcePickerBtn').addEventListener('click', openSourceSheet);
  $('#castPickerBtn').addEventListener('click', () => openComposerPicker('cast'));
  $('#referencePickerBtn').addEventListener('click', openReferenceSheet);
  $('#referenceFile').addEventListener('change',e=>{const files=Array.from(e.target.files||[]);e.target.value='';if(files.length)uploadReferenceFiles(files);});
  $('#sourceClearBtn').addEventListener('click', () => { sourceSelection = null; renderSourceContext(); });
  $('#guideBtn').addEventListener('click', () => {if(!engine||!engine.formatter){toast('Install Prompt refinement in Models to use Refine.','warn');setHubView('settings');return;}openPromptSheet('scene');});
  $('#skipQuestions').addEventListener('click', skipRefineQuestions);
  $('#sheetClose').addEventListener('click', closePromptSheet);
  $('#sheetScrim').addEventListener('click', closePromptSheet);
  $('#refineCancel').addEventListener('click', closePromptSheet);
  $('#applyPrompt').addEventListener('click', applyPromptTemplate);
  $('#promptSkillBtn').addEventListener('click', () => openComposerPicker('prompt'));
  $('#composerPickerClose').addEventListener('click', closeComposerPicker);
  $('#composerPickerScrim').addEventListener('click', closeComposerPicker);
  $('#composerPickerSearch').addEventListener('input', renderComposerPicker);
  $('#genStyle').addEventListener('change', () => {
    const prompt = $('#genStyle').value.trim();
    const profile = { name: prompt ? 'Custom project style' : 'No project style', prompt, skill_id: null, source: 'custom' };
    api('/api/project', { method: 'POST', body: { style_profile: profile, style_enabled:state.style_enabled!==false } }).then(() => { state.style_profile = profile; renderGenerate(); }).catch(() => {});
  });
  $('#genStyle').addEventListener('pointerup',()=>setTimeout(saveProjectLayout,0));
  $('#genPrompt').addEventListener('pointerup',()=>setTimeout(saveProjectLayout,0));
  $('#addCharBtn').addEventListener('click', () => openCharacterSheet());
  const ms = $('#mediaSearch');
  if (ms) ms.addEventListener('input', () => { mediaQuery = ms.value; renderMedia(); });
  const sortWrap = $('#mediaSortWrap'), sortBtn = $('#mediaSortBtn'), sortMenu = $('#mediaSortMenu');
  const paintSortUi = () => {
    const lbl = $('#mediaSortLabel');
    if (lbl) lbl.textContent = (MEDIA_SORTS[mediaSort] || MEDIA_SORTS.newest).label;
    if (sortMenu) {
      $$('[data-msort]', sortMenu).forEach(b => b.classList.toggle('on', b.dataset.msort === mediaSort));
      $$('[data-mview]', sortMenu).forEach(b => b.classList.toggle('on', b.dataset.mview === mediaView));
    }
  };
  paintSortUi();
  if (sortBtn && sortMenu && sortWrap) {
    sortBtn.addEventListener('click', e => {
      e.stopPropagation();
      sortMenu.classList.toggle('open');
    });
    sortMenu.addEventListener('click', e => e.stopPropagation());
    document.addEventListener('click', () => sortMenu.classList.remove('open'));
    $$('[data-msort]', sortMenu).forEach(b => b.addEventListener('click', () => {
      mediaSort = b.dataset.msort;
      localStorage.setItem('omMediaSort', mediaSort);
      paintSortUi();
      renderMedia();
      sortMenu.classList.remove('open');
    }));
    $$('[data-mview]', sortMenu).forEach(b => b.addEventListener('click', () => {
      mediaView = b.dataset.mview;
      localStorage.setItem('omMediaView', mediaView);
      paintSortUi();
      renderMedia();
      sortMenu.classList.remove('open');
    }));
  }
  $('#composeCharBtn').addEventListener('click', () => openSheetComposer());
  $('#charCancel').addEventListener('click', closeCharModal);
  $('#charSave').addEventListener('click', saveChar);
  $('#charUpload').addEventListener('click', () => $('#charFile').click());
  $('#charFile').addEventListener('change', (e) => { if (e.target.files[0]) pickCharImage(e.target.files[0]); e.target.value = ''; });
  $('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeCharModal(); });
  // window drop (import from desktop)
  window.addEventListener('dragover', (e) => { if (e.dataTransfer.types.includes('Files')) e.preventDefault(); });
  window.addEventListener('drop', (e) => {
    if (e.dataTransfer.files && e.dataTransfer.files.length) { e.preventDefault(); importFiles(Array.from(e.dataTransfer.files)); }
  });
  // keyboard
  window.addEventListener('keydown', (e) => {
    const path = e.composedPath ? e.composedPath() : [e.target];
    const editing = path.some(x => x && x.nodeType === 1 && (['INPUT','TEXTAREA','SELECT'].includes(x.tagName) || x.isContentEditable)) ||
      (document.activeElement && (['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName) || document.activeElement.isContentEditable));
    if (editing) return;
    if ((e.metaKey || e.ctrlKey) && !e.shiftKey && e.key.toLowerCase()==='z') { e.preventDefault(); undoTimeline(); return; }
    if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); stepFrame(-1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); stepFrame(1); }
    else if (e.key === 'Home') { e.preventDefault(); seekTo(0); }
    else if (e.key === 'End') { e.preventDefault(); seekTo(timelineEnd()); }
    else if (e.key === 's' || e.key === 'S') { splitAtPlayhead(); }
    else if (e.key === '+' || e.key === '=') { zoomTimeline(1); }
    else if (e.key === '-' || e.key === '_') { zoomTimeline(-1); }
    else if (e.key === 'Delete' || e.key === 'Backspace') { if (sel && sel.type === 'clip') { const c = findClip(sel.id); if (c) deleteClip(c); }
      else if (sel && sel.type === 'caption') { const cue=captionCueById(sel.id); if (cue && !cue.binding) { e.preventDefault(); captionEdit({action:'delete',scope:{cue_ids:[cue.id]}}).then(()=>select(null)).catch(error=>toast(error.message,'err')); } } }
  });
}

/* ---------------- init ---------------- */
function init() {
  pool = document.createElement('div');
  pool.style.cssText = 'position:fixed;left:-99999px;top:0;width:2px;height:2px;overflow:hidden;opacity:0;pointer-events:none';
  document.body.appendChild(pool);
  document.body.style.setProperty('--lane-head-w',LANE_OFFSET+'px');
  document.body.classList.remove('nav-collapsed');
  const savedMedia = parseFloat(localStorage.getItem('openmagia--media-w')); if (isFinite(savedMedia)) document.body.style.setProperty('--media-w', clamp(savedMedia, 180, 420) + 'px');
  const savedInspector = parseFloat(localStorage.getItem('openmagia--inspector-w')); if (isFinite(savedInspector)) document.body.style.setProperty('--inspector-w', clamp(savedInspector, 280, 520) + 'px');
  setInspectorTab('inspect');
  hubView = 'projects';
  $('#gallery').classList.add('on');
  bindEvents();
  bindPreviewTransform();bindInspectorNavigation();
  syncGlobalMuteButton();
  bindPromptHelp();
  bindInfoTooltips();
  updateSecsHint();
  $('#genFrames').addEventListener('input', updateSecsHint);
  $('#genQuality').addEventListener('change', () => {
    const h3mlx=engine&&engine.h3_backend==='h3mlx';
    $('#genSteps').value = ({ balanced: 20, high: 30, reference: h3mlx?30:50 })[$('#genQuality').value] || 30;
  });
  $('#guideDuration').addEventListener('input',()=>{const v=+$('#guideDuration').value;if(v>0){$('#genFrames').value=clamp(Math.round(v*24),8,360);updateSecsHint();}});
  $('#genPrompt').addEventListener('input', () => { const seconds = inferPromptSeconds($('#genPrompt').value); if (seconds) applyDurationSeconds(seconds); });
  loadPromptTemplates();
  loadPluginCatalog().then(syncPluginBackgrounds).catch(error=>console.warn('plugins',error));
  // optional deep-link to a time, e.g. ?t=2.5 (also used for automated checks)
  {
    const q = new URLSearchParams(location.search);
    if (q.has('t')) { const tt = parseFloat(q.get('t')); if (isFinite(tt)) playTime = clamp(tt, 0, 9999); }
  }
  refresh();
  rafId = programOutputActive() ? setTimeout(tick, 1000 / 60) : requestAnimationFrame(tick);
  scheduleRefreshPoll();
  document.addEventListener('visibilitychange',handleVisibilityChange);
  window.addEventListener('pageshow',()=>{if(!document.hidden)refresh().finally(scheduleRefreshPoll);});
  window.addEventListener('pagehide',()=>{clearTimeout(refreshTimer);refreshTimer=0;releaseMediaDecoders();});
}
init();

/* Editor tools live in the existing Clip, Color, Media and Magia panels. */
async function editorTool(action,body={}){return api('/api/editor/'+action,{method:'POST',body:{project:state?.slug,...body}});}
function toolButton(label,action){const button=document.createElement('button');button.type='button';button.className='btn ghost';button.textContent=label;button.addEventListener('click',()=>Promise.resolve().then(()=>action(button)).catch(e=>toast(e.message,'err')));return button;}
async function watchEditorJob(job,host){
 const row=div('editorJob');row.setAttribute('role','status');const text=document.createElement('span');row.appendChild(text);
 const cancel=toolButton('Cancel',async()=>{await editorTool('job',{id:job.id,cancel:true});});row.appendChild(cancel);host.appendChild(row);
 try{while(true){if(!row.isConnected&&host.isConnected)host.appendChild(row);text.textContent=job.kind+' · '+job.status;if(job.status==='complete')return job.result;if(job.status==='failed')throw new Error(job.error||'Analysis failed');if(job.status==='cancelled')throw new Error('Cancelled');await new Promise(resolve=>setTimeout(resolve,800));job=await editorTool('job',{id:job.id});}}
 finally{row.remove();}
}
function subtitleField(c,m){
 const field=div('field subtitleField'),heading=document.createElement('label');heading.textContent=m.kind==='audio'?'Subtitles':'Subtitles & footage search';field.appendChild(heading);
 if(m.transcript?.words?.length)field.appendChild(toggleRow('Show word subtitles',!!c.subtitles,value=>putClip(c,{subtitles:value})));
 if(c.subtitles&&m.transcript?.words?.some(word=>word.start<c.out&&word.end>c.in)){
  field.appendChild(toolButton('Move word subtitles to caption layer',()=>captionEdit({action:'create',clip_ids:[c.id],display:'word'})));
 }
 const speech=toolButton('Install local speech recognition',async button=>{
  button.disabled=true;
  try{
   await watchEditorJob(await editorTool('install-speech'),field);
   if(!(await editorTool('speech-status')).installed)throw new Error('Speech recognition installation could not be verified.');
   button.remove();
  }catch(error){button.disabled=false;throw error;}
 });
 speech.hidden=true;
 field.appendChild(speech);
 editorTool('speech-status').then(status=>{
  if(status.installed)speech.remove();
  else speech.hidden=false;
 }).catch(()=>{speech.hidden=false;});
 field.appendChild(toolButton(m.transcript?'Transcribe again':'Generate word subtitles',async button=>{button.disabled=true;const project=state.slug;try{await watchEditorJob(await editorTool('transcribe',{media_id:m.id}),field);if(state.slug===project){await putClip(c,{subtitles:true});await refresh(true);}toast('Word timestamps ready for review','ok');}finally{button.disabled=false;}}));
 if(m.kind!=='audio')field.appendChild(toolButton('Index what’s on screen',async button=>{button.disabled=true;try{await watchEditorJob(await editorTool('index-screen',{media_id:m.id}),field);await refresh(true);toast('Screen search ready','ok');}finally{button.disabled=false;}}));
 if(m.transcript?.words?.length){
  const note=document.createElement('small');note.textContent=(m.transcript.review_required?'Review word timing, especially quiet or overlapping speech. ':'')+'Times below are source seconds.';field.appendChild(note);
  const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Edit words & timing';details.appendChild(summary);const list=div('subtitleWords');details.appendChild(list);field.appendChild(details);
  let page=0;const words=m.transcript.words.map(w=>({...w}));const draw=()=>{list.replaceChildren();for(let i=page*60;i<Math.min(words.length,(page+1)*60);i++){const word=words[i],row=div('subtitleWord');for(const key of ['word','start','end']){const input=document.createElement('input');input.className='txt';input.type=key==='word'?'text':'number';input.value=word[key];input.setAttribute('aria-label',key+' for word '+(i+1));if(key!=='word'){input.step='.01';input.min='0';}input.addEventListener('change',()=>word[key]=key==='word'?input.value:+input.value);row.appendChild(input);}row.appendChild(toolButton('▶',()=>{seekTo(c.start+clipTimelineTime(c,word.start));}));list.appendChild(row);}const navigation=div('subtitlePagination');if(page>0)navigation.appendChild(toolButton('Previous',()=>{page--;draw();}));if((page+1)*60<words.length)navigation.appendChild(toolButton('Next',()=>{page++;draw();}));if(navigation.childElementCount)list.appendChild(navigation);};draw();
  details.appendChild(toolButton('Save words',async()=>{await editorTool('words',{media_id:m.id,words});await refresh(true);toast('Subtitle timing saved','ok');}));
 }
 return field;
}
function colorManagementField(c){
 const field=div('field colorManagement'),title=document.createElement('label');title.textContent='Input & LUT';field.appendChild(title);
 const select=document.createElement('select');select.className='txt';for(const [value,label] of [['auto','Automatic (source metadata)'],['rec709','Rec.709'],['pq','HDR · Rec.2020 PQ'],['hlg','HDR · Rec.2020 HLG'],['log','Camera Log · input LUT']]){const option=document.createElement('option');option.value=value;option.textContent=label;select.appendChild(option);}select.value=c.color?.input||'auto';select.addEventListener('change',async()=>{if(select.value==='log'&&!c.color?.input_lut){select.value=c.color?.input||'auto';toast('Import the camera’s Log-to-Rec.709 input LUT first','warn');return;}if(await putClip(c,{color:{...colorSettings(c),input:select.value}}))await prepareColorPreview(c,field);});field.appendChild(select);
 for(const [key,label] of [['input_lut','Import camera input LUT'],['lut','Import look LUT']]){
  const file=document.createElement('input');file.type='file';file.accept='.cube';file.hidden=true;field.appendChild(file);
  const button=toolButton(c.color?.[key]?label+' · loaded':label,()=>file.click());field.appendChild(button);
  file.addEventListener('change',async()=>{try{const source=file.files[0];if(!source)return;if(source.size>16*1024*1024)throw new Error('LUT exceeds 16 MB');const lut=await editorTool('lut',{text:await source.text(),name:source.name});if(await putClip(c,{color:{...colorSettings(c),[key]:lut.path,...(key==='input_lut'?{input:'log'}:{})}}))await prepareColorPreview(c,field);toast('LUT imported','ok');}catch(e){toast(e.message,'err');}});
  if(c.color?.[key])field.appendChild(toolButton('Remove '+(key==='lut'?'look':'input LUT'),()=>{const color={...colorSettings(c),[key]:null};if(key==='input_lut'&&color.input==='log')color.input='rec709';return putClip(c,{color});}));
 }
 field.appendChild(toolButton('Render accurate color preview',async button=>{button.disabled=true;try{await prepareColorPreview(c,field);}finally{button.disabled=false;}}));
 const note=document.createElement('small');note.textContent='Rec.709 working space and export. PQ/HLG are tone-mapped; camera Log uses its input LUT. Render preview to check LUTs and color accurately.';field.appendChild(note);return field;
}
function drawSubtitles(ctx,t){
 drawCaptionOverlays(ctx,t);
 const active=[];for(const track of state.tracks){if(track.muted&&track.kind==='video')continue;for(const c of track.clips){if(!c.subtitles||t<c.start||t>=c.start+clipDuration(c))continue;const source=clipSourceTime(c,t-c.start),m=mediaById(c.mediaId),word=m?.transcript?.words.find(w=>source>=w.start&&source<w.end);if(word)active.push(word.word);}}
 if(!active.length)return;ctx.save();const size=Math.max(18,Math.round(state.canvas.height*.05));ctx.font='600 '+size+'px sans-serif';ctx.textAlign='center';ctx.textBaseline='bottom';ctx.lineJoin='round';ctx.lineWidth=size*.14;ctx.strokeStyle='black';ctx.fillStyle='white';const text=active.join(' '),x=state.canvas.width/2,y=state.canvas.height*.9;ctx.strokeText(text,x,y,state.canvas.width*.9);ctx.fillText(text,x,y,state.canvas.width*.9);ctx.restore();
}
async function renderFootageMatches(grid,query){
 const project=state.slug;try{const result=await editorTool('search',{query});if(!grid.isConnected||query!==mediaQuery.trim().toLowerCase()||project!==state.slug)return;const host=div('footageMatches');for(const match of result.results.filter(r=>r.kind!=='name').slice(0,30)){const button=toolButton(match.name+' · '+fmtDur(match.start)+' · '+match.text,()=>{const clip=state.tracks.flatMap(t=>t.clips).find(c=>c.mediaId===match.media_id&&match.start>=c.in&&match.start<c.out);if(clip){sel={type:"clip",id:clip.id};renderInspector();seekTo(clip.start+clipTimelineTime(clip,match.start));}else{sel={type:'media',id:match.media_id};renderInspector();toast('Source match at '+fmtDur(match.start)+' · add this media to the timeline to edit','ok');}});button.title=match.kind==='dialogue'?'Dialogue · source time':'Screen labels / text · sampled source time';host.appendChild(button);}if(host.children.length)grid.prepend(host);}catch(error){console.warn('Footage search',error);}
}
function agentConnectionField(){
 const field=div('field'),label=document.createElement('label');label.textContent='Claude / ChatGPT / Codex';field.appendChild(label);
 const note=document.createElement('small');note.textContent='Connect a desktop agent through the built-in MCP server. Agents inspect, search and propose edits; applied edits support Undo. Local Magia uses your configured on-device model.';field.appendChild(note);
 field.appendChild(toolButton('Copy MCP connection',async()=>{const root=await api('/api/editor-connection');await navigator.clipboard.writeText(JSON.stringify(root,null,2));toast('MCP configuration copied','ok');}));return field;
}

async function prepareColorPreview(c,field){
 const project=state.slug,color=JSON.stringify(c.color||{});
 const host=field.isConnected?field:document.querySelector('.colorManagement')||document.querySelector('.clipInspectorPanels');
 const result=await watchEditorJob(await editorTool('color-preview',{media_id:c.mediaId,clip_id:c.id}),host);
 if(project===state.slug&&color===JSON.stringify(findClip(c.id)?.color||{})){colorPreviews.set(c.id,{project,color,url:result.url});drawNow();toast('Color preview ready','ok');}
}

function magiaAgentSettingsHtml(){return `<article class="settingsCard magiaAgentSettings" id="magiaAgentSettings">
 <h2>Magia & agents</h2><p>Choose a model for Magia, or connect your own editing agent.</p>
 <section class="magiaConnectionSection"><h3>Chat model</h3>
 <label for="magiaConnectionMode">Use<select id="magiaConnectionMode" class="txt"><option value="builtin">Existing OpenMagia model</option><option value="endpoint">Connect a model endpoint</option></select></label>
 <div id="magiaEndpointFields" hidden><label for="magiaEndpointUrl">Base URL<input id="magiaEndpointUrl" class="txt" type="url" placeholder="https://your-provider.example/v1" autocomplete="off"></label><label for="magiaEndpointModel">Model ID<input id="magiaEndpointModel" class="txt" placeholder="Model name from your provider" autocomplete="off"></label><label for="magiaEndpointKey">API key <small>Optional for a model on this computer</small><input id="magiaEndpointKey" class="txt" type="password" autocomplete="new-password" placeholder="API key"></label><label class="magiaClearKey"><input type="checkbox" id="magiaEndpointClearKey">Remove saved key</label><small>Works with OpenAI-compatible servers, including other providers and models on your computer. Messages and timeline details go to the endpoint you choose.</small></div>
 <div class="magiaConnectionActions"><button class="btn ghost" id="magiaTestModel">Test connection</button><button class="btn primary" id="magiaSaveModel">Save model</button></div><p id="magiaConnectionStatus" role="status">Loading connection…</p></section>
 <section class="magiaConnectionSection"><div class="magiaMcpHead"><h3>External editing agents · MCP</h3><button class="btn ghost" id="magiaTestMcp">Test MCP</button></div><p>Use Claude, ChatGPT / Codex, or another MCP-compatible agent to inspect and edit the open project. The agent uses its own model; keep OpenMagia running.</p>
 <label for="magiaMcpClient">Set up<select id="magiaMcpClient" class="txt"><option value="json">Claude Desktop / JSON client</option><option value="codex">ChatGPT / Codex · command</option><option value="toml">ChatGPT / Codex · config file</option><option value="manual">Another stdio MCP client</option></select></label>
 <ol id="magiaMcpSteps"></ol><pre id="magiaMcpConfig" tabindex="0" aria-label="MCP connection configuration"></pre>
 <div class="magiaConnectionActions"><button class="btn ghost" id="magiaCopyMcp">Copy configuration</button><button class="btn ghost" id="magiaCopyAgentGuide">Copy agent instructions</button><button class="btn ghost" id="magiaDownloadMcp">Download JSON</button></div><p id="magiaMcpStatus" role="status"></p>
 <details class="magiaMcpGuide"><summary>How the agent knows what to do</summary><p>The server describes its tools when the agent connects. It also provides an editing guide with supported operations, time units and the inspect → propose → confirm → apply workflow.</p><p id="magiaMcpToolNames"></p><p><a href="https://modelcontextprotocol.io/docs/develop/connect-local-servers" target="_blank" rel="noopener">MCP client setup guide ↗</a> · <a href="https://developers.openai.com/codex/mcp" target="_blank" rel="noopener">ChatGPT / Codex setup ↗</a></p><small>This connection runs on your computer. A hosted web client needs its own supported connection to your computer; this configuration does not publish the editor online.</small></details>
 </section></article>`;}
async function bindMagiaAgentSettings(body){
 const data=await editorTool('connection-settings');if(!body.isConnected)return;const root=$('#magiaAgentSettings',body);if(!root)return;
 const el=id=>root.querySelector('#'+id),config=data.model,setup=data.mcp;
 el('magiaConnectionMode').value=config.mode||'builtin';el('magiaEndpointUrl').value=config.endpoint||'';el('magiaEndpointModel').value=config.model||'';el('magiaEndpointKey').placeholder=config.has_key?'Saved key · leave blank to keep':'API key';
 const sync=()=>{el('magiaEndpointFields').hidden=el('magiaConnectionMode').value!=='endpoint';};sync();el('magiaConnectionMode').addEventListener('change',sync);
 const payload=()=>({mode:el('magiaConnectionMode').value,endpoint:el('magiaEndpointUrl').value.trim(),model:el('magiaEndpointModel').value.trim(),api_key:el('magiaEndpointKey').value,clear_key:el('magiaEndpointClearKey').checked});
 el('magiaConnectionStatus').textContent=config.mode==='endpoint'?'Using '+config.model:'Using your existing model selection.';
 for(const [id,action,label] of [['magiaSaveModel','connection-save','Model saved.'],['magiaTestModel','connection-test','Connection works.']])el(id).addEventListener('click',async()=>{const button=el(id),status=el('magiaConnectionStatus');button.disabled=true;status.textContent=action==='connection-test'?'Testing connection…':'Saving…';try{const result=await editorTool(action,payload());status.textContent=result.message||label;if(action==='connection-save'){el('magiaEndpointKey').value='';el('magiaEndpointClearKey').checked=false;el('magiaEndpointKey').placeholder=result.has_key?'Saved key · leave blank to keep':'API key';}}catch(error){status.textContent=error.message;}finally{button.disabled=false;}});
 let copyValue='';const steps={
  json:['Open your MCP client’s settings. In Claude Desktop, use Settings → Developer → Edit Config.','Merge the openmagia entry below into mcpServers, keeping any existing servers.','Restart or reconnect the client. Ask it to inspect the open OpenMagia project.'],
  codex:['Copy and run this command on the computer running OpenMagia.','Restart the MCP connection in ChatGPT / Codex.','Ask the agent to inspect your open project and suggest an edit.'],
  toml:['Open ~/.codex/config.toml (or your project’s .codex/config.toml).','Add the block below alongside your existing MCP servers, then restart the connection.','ChatGPT desktop, Codex CLI and the IDE can use the configured server.'],
  manual:['Add a stdio MCP server named openmagia in your agent’s settings.','Use the command, arguments and environment below. No separate Node package is required.','Connect, then ask the agent to call get_editing_guide and inspect_project.']};
 const update=()=>{const choice=el('magiaMcpClient').value;copyValue=choice==='codex'?setup.codex_command:choice==='toml'?setup.codex_toml:JSON.stringify(choice==='manual'?setup.configuration.mcpServers.openmagia:setup.configuration,null,2);el('magiaMcpConfig').textContent=copyValue;el('magiaMcpSteps').replaceChildren(...steps[choice].map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));};update();el('magiaMcpClient').addEventListener('change',update);
 const copy=async value=>{try{await navigator.clipboard.writeText(value);el('magiaMcpStatus').textContent='Copied.';}catch(error){el('magiaMcpStatus').textContent='Select and copy the configuration above.';}};
 el('magiaCopyMcp').addEventListener('click',()=>copy(copyValue));el('magiaCopyAgentGuide').addEventListener('click',()=>copy(setup.agent_instructions));
 el('magiaDownloadMcp').addEventListener('click',()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(setup.configuration,null,2)],{type:'application/json'})),link=document.createElement('a');link.href=url;link.download='openmagia-mcp.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
 el('magiaMcpToolNames').textContent='Available tools: '+setup.tools.join(', ')+'.';
 el('magiaTestMcp').addEventListener('click',async()=>{const button=el('magiaTestMcp'),status=el('magiaMcpStatus');button.disabled=true;status.textContent='Testing MCP…';try{const result=await editorTool('mcp-test');status.textContent=result.message+' '+result.tools+' tools available.';}catch(error){status.textContent=error.message;}finally{button.disabled=false;}});
}

/* First-class caption lanes; original source transcripts remain separate. */
const captionView={project:null,key:'',cues:[],tracks:[],defaults:{},pending:false};
const captionFrames=new Map();let captionFonts=null;
function ensureCaptionManifest(){
 if(!state)return;const key=JSON.stringify([state.slug,state.captionTracks,state.captionStyle,state.tracks.map(t=>[t.id,t.muted,t.clips.map(c=>[c.id,c.captionSourceId,c.start,c.in,c.out,c.speed,c.muted])]),state.media.map(m=>[m.id,m.transcript?.user_edited_at,m.transcript?.job_id,m.transcript?.words])]);
 if(captionView.key===key)return;captionView.key=key;
 // Keep the current lanes on screen while the same project reloads them.
 if(captionView.project!==state.slug||!state.captionTracks?.length){captionView.cues=[];captionView.tracks=[];}
 captionView.project=state.slug;
 if(!state.captionTracks?.length)return;
 const project=state.slug;editorTool('captions',{project}).then(data=>{if(project!==state.slug||captionView.key!==key)return;captionView.cues=data.cues;captionView.tracks=data.tracks;captionView.defaults=data.defaults;timelineRenderKey='';renderTimeline();renderInspector();drawNow();}).catch(e=>toast(e.message,'warn'));
}
function captionCueById(id){return state.captionTracks?.flatMap(t=>t.cues).find(c=>c.id===id);}
async function captionEdit(body){await editorTool('caption-edit',{project:state.slug,...body});await refresh(true);captionView.key='';ensureCaptionManifest();renderInspector();}
function highlightCaptionOwner(id,on){
 for(const clip of document.querySelectorAll('[data-clip]')){
  if(clip.dataset.clip===id)clip.classList.toggle('captionOwnerHighlight',on);
 }
}
/* Detached and hand-added captions own their timing, so they move and resize freely. */
let captionSaving=Promise.resolve();
function onCaptionDown(e,cue,button,mode){
 if(e.button!==0)return;
 e.preventDefault();e.stopPropagation();
 // A reload with unchanged timing keeps the lane but replaces the cue objects.
 cue=captionView.cues.find(item=>item.id===cue.id)||cue;
 if($('#inspector').contains(document.activeElement))document.activeElement.blur();
 select({type:'caption',id:cue.id});
 beginTimelineEdit();
 const startX=e.clientX,startY=e.clientY,start=cue.start,end=cue.end,originalTrack=cue.track_id;let moved=false;
 const frames=timelinePointerFrames(ev=>{
  if(!moved&&Math.abs(ev.clientX-startX)<3&&Math.abs(ev.clientY-startY)<3)return;
  moved=true;button.classList.add('dragging');
  const delta=(ev.clientX-startX)/pxPerSec;
  if(mode==='l')cue.start=clamp(start+delta,0,end-.1);
  else if(mode==='r')cue.end=clamp(end+delta,start+.1,86400);
  else{
   cue.start=clamp(start+delta,0,86400-(end-start));cue.end=cue.start+(end-start);
   const lane=document.elementFromPoint(ev.clientX,ev.clientY)?.closest('.captionLane');
   if(lane){cue.track_id=lane.dataset.captionTrack;if(button.parentElement!==lane)lane.appendChild(button);button.style.top='7px';}
  }
  button.style.left=(cue.start*pxPerSec)+'px';button.style.width=Math.max(16,(cue.end-cue.start)*pxPerSec)+'px';
  drawNow();
 });
 const move=frames.move;
 const up=ev=>{
  move(ev);frames.flush();
  window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);window.removeEventListener('pointercancel',up);
  button.classList.remove('dragging');
  if(!moved){endTimelineEdit();renderTimeline();return;}
  const fields={start:+cue.start.toFixed(3),end:+cue.end.toFixed(3)},track_id=cue.track_id!==originalTrack?cue.track_id:undefined,project=state.slug;
  // One save at a time so quick successive drags apply in order.
  captionSaving=captionSaving.then(()=>editorTool('caption-edit',{project,action:'update',scope:{cue_ids:[cue.id]},fields,track_id}))
   .catch(error=>toast(error.message,'err'))
   .then(async()=>{endTimelineEdit();await refresh(true);captionView.key='';ensureCaptionManifest();renderInspector();})
   .catch(error=>toast(error.message,'err'));
 };
 window.addEventListener('pointermove',move);window.addEventListener('pointerup',up);window.addEventListener('pointercancel',up);
}
function renderCaptionLanes(rows){
 for(const track of captionView.tracks){const cues=captionView.cues.filter(c=>c.track_id===track.id);if(!cues.length)continue;
  const row=div('tlrow captionRow'),head=div('tlhead'),name=div('nm');name.textContent=track.name||'Captions';head.appendChild(name);row.appendChild(head);
  const lane=div('tlane captionLane');lane.dataset.captionTrack=track.id;
  // Cues that overlap in time stack within their lane so each stays reachable.
  const levelEnds=[];for(const cue of cues){const button=document.createElement('button');button.type='button';button.className='captionCue'+(sel?.type==='caption'&&sel.id===cue.id?' sel':'');button.dataset.caption=cue.id;if(cue.owner_clip_id)button.dataset.ownerClip=cue.owner_clip_id;
  button.textContent=cue.text;
  let level=levelEnds.findIndex(end=>end<=cue.start+.000001);if(level<0)level=levelEnds.length;levelEnds[level]=cue.end;button.style.top=(7+level*40)+'px';
  const owner=cue.owner_clip_id&&findClip(cue.owner_clip_id);
  if(owner){
   button.classList.add('linked');
   const source=state.media.find(item=>item.id===owner.mediaId);
   button.title=cue.text+' · Linked to '+(source?.name||'clip');
   button.setAttribute('aria-label',button.title);
   button.addEventListener('pointerenter',()=>highlightCaptionOwner(owner.id,true));
   button.addEventListener('pointerleave',()=>highlightCaptionOwner(owner.id,false));
  }else{
   button.title=cue.text+' · Drag to move, drag either edge to resize';
   for(const edge of ['l','r']){const handle=document.createElement('span');handle.className='captionTrim '+edge;handle.setAttribute('aria-hidden','true');button.appendChild(handle);}
   button.addEventListener('pointerdown',e=>onCaptionDown(e,cue,button,e.target.classList.contains('captionTrim')?(e.target.classList.contains('l')?'l':'r'):'move'));
  }button.style.left=(cue.start*pxPerSec)+'px';button.style.width=Math.max(16,(cue.end-cue.start)*pxPerSec)+'px';button.addEventListener('click',e=>{e.stopPropagation();select({type:'caption',id:cue.id});if(owner)highlightCaptionOwner(owner.id,true);});lane.appendChild(button);}row.style.minHeight=(52+Math.max(0,levelEnds.length-1)*40)+'px';lane.addEventListener('pointerdown',e=>{if(e.target===lane)seekFromTimelinePointer(e,lane);});row.appendChild(lane);rows.appendChild(row);
 }
}
function captionSuggestions(host,c){
 const actions=div('captionSuggestions');for(const [label,message] of [['Add dialogue captions','Add editable dialogue captions.'],['Suggest on-screen copy','Suggest captions for this video.'],['Style for readability','Make the captions bold with a black background.']]){const button=magiaChatAction(label,()=>{if(c)sel={type:'clip',id:c.id};openTimelineMagia();sendMagiaChat(message);},'btn ghost');actions.appendChild(button);}host.appendChild(actions);
}
function captionClipField(c,m){
 const field=div('field captionClipField'),heading=document.createElement('label');heading.textContent='Captions & on-screen text';field.appendChild(heading);
 const help=document.createElement('p');help.className='d';help.textContent='Edit attached text below, or add another text layer.';field.appendChild(help);
 if(m.transcript?.words?.length){const display=document.createElement('select');display.className='txt';display.setAttribute('aria-label','Caption grouping');for(const [v,label] of [['phrase','Short phrases'],['word','One word at a time']]){const option=document.createElement('option');option.value=v;option.textContent=label;display.appendChild(option);}field.appendChild(display);field.appendChild(toolButton('Create editable captions',()=>captionEdit({action:'create',clip_ids:[c.id],display:display.value,append:true})));}
 const layerOrder=new Map((state.captionTracks||[]).flatMap(track=>track.cues).map((cue,index)=>[cue.id,index]));
 const existing=captionView.cues.filter(cue=>cue.owner_clip_id===c.id).sort((a,b)=>(layerOrder.get(a.id)??0)-(layerOrder.get(b.id)??0));
 const seen=new Set();
 for(const cue of existing){
  if(seen.has(cue.id))continue;seen.add(cue.id);
  const card=div('magiaChatProposal clipTextLayer');card.dataset.clipOwner=c.id;const label=document.createElement('strong');label.textContent='Text '+seen.size;
  const text=document.createElement('textarea');text.className='txt';text.value=cue.text;text.setAttribute('aria-label','Text '+seen.size+' content');
  let timer=0,lastSaved=text.value,saving=Promise.resolve();
  const save=()=>{clearTimeout(timer);const value=text.value;if(value===lastSaved)return;lastSaved=value;saving=saving.then(()=>captionEdit({action:'update',scope:{cue_ids:[cue.id]},fields:{text:value}})).catch(error=>{lastSaved=null;toast(error.message,'err');});};
  text.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(save,350);});text.addEventListener('change',save);
  const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Style text '+seen.size;details.appendChild(summary);details.className='attachedTextStyle';
  const key=state.slug+':'+cue.id;details.open=expandedTextStyles.has(key);
  const editor=div('attachedTextEditor');details.appendChild(editor);
  const fill=()=>{if(details.open&&!editor.children.length)renderCaptionInspector(editor,cue.id,{embedded:true});};fill();
  // Restoring an open section also emits toggle. Only an explicit summary
  // activation may change selection; delayed layout events must never steal it.
  summary.addEventListener('click',event=>{event.preventDefault();const open=!details.open;if(open)expandedTextStyles.add(key);else expandedTextStyles.delete(key);if(open&&(sel?.type!=='caption'||sel.id!==cue.id)){select({type:'caption',id:cue.id});return;}details.open=open;fill();});
  details.addEventListener('toggle',()=>{if(!details.isConnected)return;if(details.open)expandedTextStyles.add(key);else expandedTextStyles.delete(key);fill();});
  const head=div('clipTextLayerHead'),remove=toolButton('×',()=>captionEdit({action:'delete',scope:{cue_ids:[cue.id]}}));remove.className='animationRemove captionDelete';remove.title='Delete this text layer';remove.setAttribute('aria-label','Delete text '+seen.size);head.append(label,remove);card.append(head,text,details);field.appendChild(card);
 }
 const add=toolButton('Add text layer',async button=>{
  button.disabled=true;
  try{await captionEdit({action:'create',mode:'editorial',clip_ids:[c.id],text:'',append:true,draft:true});
   const until=performance.now()+3000;
   const focus=()=>{if(sel?.type!=='clip'||sel.id!==c.id)return;const input=$('#inspBody [aria-label="Text '+(seen.size+1)+' content"]');if(input)input.focus();else if(performance.now()<until)requestAnimationFrame(focus);};focus();
  }finally{button.disabled=false;}
 });field.appendChild(add);captionSuggestions(field,c);return field;
}
function renderCaptionInspector(body,id,{embedded=false}={}){
 const cue=captionCueById(id),resolved=captionView.cues.find(c=>c.id===id);if(!cue){body.textContent='This caption was removed.';return;}body.classList.add('captionInspector');
 if(!embedded){const head=div('clipTextLayerHead'),title=document.createElement('h3'),remove=toolButton('×',()=>captionEdit({action:'delete',scope:{cue_ids:[id]}}));title.textContent='Caption';remove.className='animationRemove captionDelete';remove.title='Delete this caption';remove.setAttribute('aria-label','Delete this caption');head.append(title,remove);body.appendChild(head);}
 const target=()=>({cue_ids:[id]});
 const text=document.createElement('textarea');text.className='txt captionText';text.setAttribute('aria-label','Caption text');text.value=cue.text;text.rows=3;text.addEventListener('change',()=>captionEdit({action:'update',scope:{cue_ids:[id]},fields:{text:text.value}}));
 const style={...captionView.defaults,...(state.captionStyle||{}),...(cue.style||{})};
 const edit=patch=>captionEdit({action:'style',scope:target(),style:patch});
 const toolbar=div('captionTextToolbar');toolbar.setAttribute('role','group');toolbar.setAttribute('aria-label','Text formatting');
 for(const [key,label,glyph] of [['bold','Bold','B'],['italic','Italic','I']]){
  const button=toolButton(glyph,()=>edit({[key]:!style[key]}));
  button.classList.add('captionFormat',key);button.title=label;
  button.setAttribute('aria-label',label);button.setAttribute('aria-pressed',String(!!style[key]));
  toolbar.appendChild(button);
 }
 for(const [value,label,glyph] of [['left','Align left','≡'],['center','Align center','☰'],['right','Align right','≡']]){
  const button=toolButton(glyph,()=>edit({align:value}));button.setAttribute('aria-label',label);
  button.setAttribute('aria-pressed',String(style.align===value));toolbar.appendChild(button);
 }
 if(!embedded)body.appendChild(text);body.appendChild(toolbar);
 const color=(label,key)=>{
  const row=div('captionColor'),lab=document.createElement('label'),controls=div('captionColorControls'),input=document.createElement('input'),hex=document.createElement('input');lab.textContent=label;
  input.type='color';input.value=style[key]||'#ffffff';input.setAttribute('aria-label',label);
  hex.type='text';hex.className='txt captionColorHex';hex.value=input.value.toUpperCase();hex.maxLength=7;hex.setAttribute('aria-label',label+' hex');
  const save=value=>{if(!/^#[0-9a-f]{6}$/i.test(value)){hex.value=input.value.toUpperCase();toast('Use a color such as #FF88CC.','err');return;}input.value=value;hex.value=value.toUpperCase();const patch={[key]:value};if(key==='background')patch.background_opacity=style.background_opacity||.8;if(key==='glow_color')patch.glow=style.glow||12;edit(patch).catch(error=>toast(error.message,'err'));};
  input.addEventListener('change',()=>save(input.value));hex.addEventListener('change',()=>save(hex.value));controls.append(input,hex);row.append(lab,controls);body.appendChild(row);
 };
 const presets=div('captionPresets');
 const effectOptions=[
  ['Clean',!style.bold&&!style.stroke&&!style.background_opacity&&!style.glow,{bold:false,stroke:0,background_opacity:0,glow:0}],
  ['Social',!!style.bold&&+style.stroke>0,{bold:true,stroke:2}],
  ['Boxed',+style.background_opacity>0,{background_opacity:.8}],
  ['Glow',+style.glow>0,{glow:12}]
 ];
 for(const [label,active,patch] of effectOptions){
  const button=toolButton(label,()=>edit(active&&label!=='Clean'?(label==='Boxed'?{background_opacity:0}:label==='Glow'?{glow:0}:{bold:false,stroke:0}):patch));
  button.setAttribute('aria-pressed',String(active));button.classList.toggle('on',active);
  const check=document.createElement('span');check.className='captionEffectCheck';check.setAttribute('aria-hidden','true');check.textContent=active?'✓':'';button.prepend(check);
  if(label==='Glow')button.style.textShadow='0 0 8px currentColor';presets.appendChild(button);
 }
 body.appendChild(presets);
 color('Text color','fill');color('Background color','background');color('Glow color','glow_color');

 if(!cue.binding){
 const timing=div('captionTiming');for(const [key,label] of [['start','Show at (s)'],['end','Hide at (s)']]){const input=document.createElement('input');input.className='txt';input.type='number';input.step='.01';input.min=0;input.value=(resolved?.[key]??cue[key]).toFixed(2);input.setAttribute('aria-label','Caption '+label.toLowerCase());input.addEventListener('change',()=>captionEdit({action:'update',scope:{cue_ids:[id]},fields:{start:key==='start'?+input.value:(resolved?.start??cue.start),end:key==='end'?+input.value:(resolved?.end??cue.end)}}));const wrap=document.createElement('label');wrap.textContent=label;wrap.appendChild(input);timing.appendChild(wrap);}body.appendChild(timing);}

 else {const timing=document.createElement('p');timing.className='d';timing.textContent='Visible with clip · '+(resolved?.start??cue.start).toFixed(2)+'–'+(resolved?.end??cue.end).toFixed(2)+'s';body.appendChild(timing);}
 const note=document.createElement('p');note.className='d';note.textContent=cue.binding?'Linked timing, animation and visual effects follow this clip. Detach to edit independently.':'This cue uses sequence timing.';body.appendChild(note);
 const font=document.createElement('select');font.className='txt captionFont';font.setAttribute('aria-label','Installed caption font');const loading=document.createElement('option');loading.textContent='Reading installed fonts…';font.appendChild(loading);toolbar.prepend(font);
 const fillFonts=data=>{font.replaceChildren();const families=[...new Set(data.faces.map(f=>f.family))];for(const family of families){const face=data.faces.find(f=>f.family===family&&!f.bold&&!f.italic)||data.faces.find(f=>f.family===family);const option=document.createElement('option');option.value=face.id;option.textContent=family;option.style.fontFamily=JSON.stringify(family);const current=data.faces.find(f=>f.id===(style.font||data.default));option.selected=current?.family===family;font.appendChild(option);} font.addEventListener('change',()=>edit({font:font.value}));};
 if(captionFonts)fillFonts(captionFonts);else editorTool('fonts').then(data=>{captionFonts=data;fillFonts(data);}).catch(e=>{loading.textContent=e.message;});
 const number=(label,key,min,max,step=1)=>{const control=precisionRangeField(label,style[key]??0,min,max,step,()=>{},value=>edit({[key]:value}));body.appendChild(control);};

 const typographyGrid=div('captionTypography');toolbar.after(typographyGrid);
 const typography=(label,key,value,min,max,step,convert=value=>value)=>{
  const wrap=document.createElement('label');wrap.textContent=label;
  const input=document.createElement('input');input.type='number';input.className='txt';input.value=value;input.min=min;input.max=max;input.step=step;input.setAttribute('aria-label',label);
  input.addEventListener('change',()=>edit({[key]:convert(+input.value)}));wrap.appendChild(input);typographyGrid.appendChild(wrap);
 };
 typography('Size','size',+(state.canvas.height*style.size/100).toFixed(1),1,state.canvas.height/5,.5,value=>value*100/state.canvas.height);
 typography('Spacing','kerning',style.kerning||0,-10,50,.5);
 typography('Line spacing','line_spacing',style.line_spacing??.15,0,2,.05);
 number('Position X (%)','x',0,100);number('Position Y (%)','y',0,100);number('Text width (%)','width',10,100);
 const appearance=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Background, stroke, shadow & glow';appearance.appendChild(summary);const start=body.children.length;
 number('Background opacity','background_opacity',0,1,.05);number('Background padding','padding',0,2,.05);number('Stroke width','stroke',0,20,.5);color('Stroke color','stroke_color');number('Shadow blur','shadow_blur',0,100);number('Shadow offset X','shadow_x',-100,100);number('Shadow offset Y','shadow_y',-100,100);color('Shadow color','shadow_color');number('Glow','glow',0,100);
 while(body.children.length>start)appearance.appendChild(body.children[start]);body.appendChild(appearance);
 captionSuggestions(body,null);
 const actions=div('captionEndActions'),reset=toolButton('Reset selected caption appearance',()=>captionEdit({action:'style',scope:target(),reset:true}));actions.appendChild(reset);
 if(cue.binding){const detach=toolButton('Detach caption',()=>captionEdit({action:'detach',scope:{cue_ids:[id]}}));detach.classList.add('danger');actions.appendChild(detach);}body.appendChild(actions);
}
function drawCaptionOverlays(ctx,t){
 for(const cue of captionView.cues.filter(cue=>cue.text.trim()&&cue.start<=t&&t<cue.end)){
  const owner=cue.owner_clip_id&&findClip(cue.owner_clip_id);
  const parent=owner?{zoom:owner.zoom,position:owner.position,keyframes:owner.keyframes,transformLayers:owner.transformLayers,motion:owner.motion,color:owner.color,blur:owner.blur,mask:owner.mask,transition:owner.transition}:null;
  const dynamic=owner&&(owner.keyframes||(owner.transformLayers||[]).length||(owner.motion?.type&&owner.motion.type!=='none')||transitionItems(owner).length);
  const key=JSON.stringify([state.slug,cue.id,cue.text,cue.style,parent,dynamic||cue.style.inherit_fades?Math.floor(t*24):null]);
  let cached=captionFrames.get(key);
  if(captionDragSnapshot?.id===cue.id){
   const snap=captionDragSnapshot;
   ctx.drawImage(snap.image,(cue.style.x-snap.x)*state.canvas.width/100*snap.zoom,(cue.style.y-snap.y)*state.canvas.height/100*snap.zoom,state.canvas.width,state.canvas.height);
   continue;
  }
  if(cached?.image?.complete&&cached.image.naturalWidth){
   ctx.drawImage(cached.image,0,0,state.canvas.width,state.canvas.height);cue.renderedImage=cached.image;
   continue;
  }
  if(!cached){
   cached={pending:true};captionFrames.set(key,cached);const project=state.slug;
   editorTool('caption-frame',{project,time:(Math.floor(t*24)+.5)/24,cue_id:cue.id}).then(data=>{
    if(project!==state?.slug)return;
    const image=new Image();image.onload=()=>{
    const mask=document.createElement('canvas');mask.width=image.naturalWidth;mask.height=image.naturalHeight;
    const context=mask.getContext('2d');context.drawImage(image,0,0);
    const pixels=context.getImageData(0,0,mask.width,mask.height).data;
    let left=mask.width,top=mask.height,right=0,bottom=0;
    for(let y=0;y<mask.height;y++)for(let x=0;x<mask.width;x++){
     if(pixels[(y*mask.width+x)*4+3]>8){left=Math.min(left,x);top=Math.min(top,y);right=Math.max(right,x);bottom=Math.max(bottom,y);}
    }
    image.captionBounds={left,top,right,bottom};cached.image=image;drawNow();
   };image.src=mediaPathUrl(data.url);
   }).catch(error=>toast(error.message,'err'));
   if(captionFrames.size>250)captionFrames.delete(captionFrames.keys().next().value);
  }
  if(cue.renderedImage)ctx.drawImage(cue.renderedImage,0,0,state.canvas.width,state.canvas.height);
 }
}

let captionDragSnapshot=null;
let captionDragging=false;
function renderCaptionHandle(){
 let handle=$('#captionDragHandle');if(!handle){handle=document.createElement('button');handle.id='captionDragHandle';handle.type='button';handle.setAttribute('aria-label','Drag caption position');handle.title='Drag to position this caption';handle.textContent='';$('#previewStage').appendChild(handle);
 handle.addEventListener('pointerdown',e=>{if(sel?.type!=='caption'||playing)return;e.preventDefault();e.stopPropagation();const cue=captionView.cues.find(c=>c.id===sel.id);if(!cue||!cue.renderedImage)return;const parent=cue.owner_clip_id&&findClip(cue.owner_clip_id),zoom=parent&&!(parent.lessonPresenter&&['transcript','lyrics'].includes(cue.origin))?clipMotion(parent,playTime-parent.start).zoom:1;captionDragSnapshot={id:cue.id,image:cue.renderedImage,x:cue.style.x,y:cue.style.y,zoom};const r=$('#preview').getBoundingClientRect(),x=cue.style.x,y=cue.style.y,startX=e.clientX,startY=e.clientY;captionDragging=true;inspectorControlActive=true;
 const move=ev=>{cue.style={...cue.style,x:clamp(x+(ev.clientX-startX)/r.width*100/zoom,0,100),y:clamp(y+(ev.clientY-startY)/r.height*100/zoom,0,100)};drawNow();};
 const up=()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);captionDragging=false;inspectorControlActive=false;captionEdit({action:'style',scope:{cue_ids:[cue.id]},style:{x:cue.style.x,y:cue.style.y}}).finally(()=>{captionDragSnapshot=null;drawNow();}).catch(e=>toast(e.message,'err'));};window.addEventListener('pointermove',move);window.addEventListener('pointerup',up,{once:true});
 });}
 const cue=!playing&&sel?.type==='caption'&&captionView.cues.find(c=>c.id===sel.id&&playTime>=c.start&&playTime<c.end);handle.hidden=!cue;if(!cue)return;const cv=$('#preview').getBoundingClientRect(),stage=$('#previewStage').getBoundingClientRect();const bounds=cue.renderedImage?.captionBounds;
 const deltaX=captionDragSnapshot?.id===cue.id?(cue.style.x-captionDragSnapshot.x)*cv.width/100*captionDragSnapshot.zoom:0;
 const deltaY=captionDragSnapshot?.id===cue.id?(cue.style.y-captionDragSnapshot.y)*cv.height/100*captionDragSnapshot.zoom:0;
 const left=bounds?bounds.left/state.canvas.width*cv.width:cv.width*(cue.style.x-cue.style.width/2)/100;
 const top=bounds?bounds.top/state.canvas.height*cv.height:cv.height*cue.style.y/100-20;
 const width=bounds?(bounds.right-bounds.left)/state.canvas.width*cv.width:cv.width*cue.style.width/100;
 const height=bounds?(bounds.bottom-bounds.top)/state.canvas.height*cv.height:40;
 handle.style.width=(width+12)+'px';handle.style.height=(height+12)+'px';
 handle.style.left=(cv.left-stage.left+left+deltaX-6)+'px';
 handle.style.top=(cv.top-stage.top+top+deltaY-6)+'px';
}

/* Visual storyboard review and production use the existing generation queue. */
const productionView={project:null,key:'',data:null,pending:false};let productionManual=false, productionReview=null, castReview=null;
async function showProductionProposal(body){
 openTimelineMagia('storyboard');const session=magiaChatSession();if(session.busy)return;session.busy=true;session.pending=null;session.busyLabel=body.action==='suggest-characters'?'Finding recurring characters…':'Preparing storyboard changes…';renderMagiaChat();
 try{const result=await editorTool('production-propose',{project:session.project,...body});session.pending=result.proposal;magiaChatAdd(session,'assistant','Review these storyboard changes before applying.',{proposal:result.proposal});return true;}
 catch(error){magiaChatAdd(session,'assistant',error.message);return false;}
 finally{session.busy=false;saveMagiaChat(session);if(activeMagiaSession(session))renderMagiaChat();}
}

async function useProductionRequest(id){const request=productionView.data?.requests.find(r=>r.id===id),result=await editorTool('production-use',{request_id:id});openTimelineMagia(['extend','regenerate'].includes(request?.action)?'timeline':'storyboard');const session=magiaChatSession();session.pending=result.proposal;magiaChatAdd(session,'assistant','Review the new sequence placement, captions and soundtrack. Your current edit remains available.',{proposal:result.proposal});}
async function productionEdit(body){await editorTool('production-edit',body);await refresh(true);productionView.key='';ensureProductionView();}
function ensureProductionView(){
 if(!state)return;if(productionView.project!==state.slug){productionView.project=state.slug;productionView.data=null;productionView.key='';productionView.boardId=state.productionBoard?.id||null;productionManual=false;productionReview=null;}
 // A storyboard made from outside this tab (MCP or another window) is announced, not silently waiting.
 const boardId=state.productionBoard?.id||null;if(boardId&&boardId!==productionView.boardId&&!$('#storyboardWorkspace')?.classList.contains('on'))toast('A new storyboard was added to this project. Open Storyboard to review it.');productionView.boardId=boardId;const key=JSON.stringify([state.slug,state.productionBoard,state.productionRequests,state.characters,state.scenes.filter(s=>s.production).map(s=>[s.id,s.status,s.mediaId,s.error]),state.media.map(m=>[m.id,m.src]),engine?.progress]);if(key===productionView.key)return;productionView.key=key;
 if(!state.productionBoard&&!state.productionRequests?.length){productionView.data=null;renderProductionBoard();return;}
 const slug=state.slug;editorTool('production-state').then(data=>{if(state.slug!==slug||productionView.key!==key)return;productionView.data=data;renderProductionBoard();if($('#timelineMagiaSheet').classList.contains('on'))renderMagiaChat();timelineRenderKey='';renderTimeline();}).catch(e=>toast(e.message,'warn'));
}
function productionBusy(request){return request&&!['cancelled','used'].includes(request.status)&&((request.jobs||[]).some(j=>['queued','running'].includes(j.status))||(!request.jobs?.length&&['approved','dispatching','queued','running'].includes(request.status)));}
function productionRequestFor(id,kind){return [...(productionView.data?.requests||[])].reverse().find(r=>(kind==='characters'?r.action==='characters':kind==='video'?r.action==='produce':r.action==='previews')&&(r.shot_ids||[]).includes(id)&&productionBusy(r)&&(!r.jobs?.length||r.jobs.some(j=>j.shot_id===id&&['queued','running'].includes(j.status))));}

function productionPhase(progress){const phase=String(progress?.phase||'').toLowerCase();let label=/text|qwen|vision|prompt/.test(phase)?'Preparing scene':/decode|vae/.test(phase)?'Decoding frames':/denois|sampl|enqueue/.test(phase)?'Rendering':/load|weight|transformer|adaln/.test(phase)?'Loading model':/audio|music/.test(phase)?'Generating sound':/encod|mux|sav/.test(phase)?'Saving video':'Processing';if(progress?.total)label+=' · '+Math.round(Math.max(0,Math.min(1,progress.completed/progress.total))*100)+'%';return label;}
function productionLook(value){return value==='sketch'?'Animated sketch':value==='realistic'?'Photorealistic':'Scene’s visual style';}
function productionProgress(host,status,text){const line=div('productionProgress');line.setAttribute('role','status');if(['running','queued','approved'].includes(status)){const spinner=div('productionSpinner');spinner.setAttribute('aria-hidden','true');line.appendChild(spinner);}const label=document.createElement('span');label.textContent=text||({running:'Generating…',queued:'Waiting in queue',approved:'Preparing…',ready:'Ready',error:'Generation failed'}[status]||'Not generated');line.appendChild(label);host.appendChild(line);}
async function cancelProduction(request,sceneId){await editorTool('production-cancel',{request_id:request.id,...(sceneId?{scene_id:sceneId}:{})});await refresh(true);productionView.key='';ensureProductionView();}
const productionCommands=new Set();
async function startProductionPreview(body){
 const project=state.slug,key=project+':'+JSON.stringify(body);if(productionCommands.has(key))return;productionCommands.add(key);
 try{await editorTool('production-edit',{project,...body});await refresh(true);productionView.key='';ensureProductionView();}
 finally{productionCommands.delete(key);}
}
function productionGenerateButton(label,body,request,sceneId){const button=magiaChatAction(request?'Cancel generation':label,()=>request?cancelProduction(request,sceneId):['previews','characters'].includes(body.action)?startProductionPreview(body):showProductionProposal(body),'btn '+(request?'ghost':'primary'));if(request)button.setAttribute('aria-label','Cancel generation'+(sceneId?' for this scene':''));return button;}
const LESSON_LAYOUTS=[['together','Presenter in front of the picture'],['corner','Presenter small in a corner'],['full','Picture only'],['presenter','Presenter only']];
function lessonSteps(lesson){
 const stage=div('productionStage lessonSteps'),title=document.createElement('h3');title.textContent=lesson.title;stage.appendChild(title);
 const list=document.createElement('ol');
 for(const step of lesson.steps){const row=document.createElement('li'),name=document.createElement('span'),value=document.createElement('span');row.dataset.state=step.state;name.textContent=step.label;value.textContent={ready:'Ready',working:'Being made',error:'Failed',waiting:'To do'}[step.state];if(step.error)value.title=step.error;row.append(name,value);list.appendChild(row);}
 stage.appendChild(list);
 const failed=lesson.steps.find(step=>step.error);if(failed){const error=document.createElement('p');error.className='productionError';error.textContent=failed.label+': '+failed.error;stage.appendChild(error);}
 const done=lesson.steps.every(step=>step.state==='ready');
 stage.appendChild(magiaChatAction(done?'Show in timeline':'Next step',()=>{if(done){closeStoryboard();return;}openTimelineMagia('storyboard');return sendMagiaChat('Next step');},'btn primary'));
 return stage;
}
function lessonSceneFields(card,shot,index,{prompt,timing,caption,references}){
 const revise=fields=>productionEdit({action:'revise',shot_ids:[shot.id],fields});
 const field=(text,control)=>{const label=document.createElement('label');label.className='lessonField';label.append(text,control);return label;};
 const say=document.createElement('textarea');say.className='txt';say.rows=3;say.value=shot.say||'';say.addEventListener('change',()=>{if(say.value.trim())revise({say:say.value});else say.value=shot.say||'';});
 const layout=document.createElement('select');layout.className='txt';for(const [value,text] of LESSON_LAYOUTS){const option=document.createElement('option');option.value=value;option.textContent=text;layout.appendChild(option);}layout.value=shot.layout||'together';layout.addEventListener('change',()=>revise({layout:layout.value}));
 card.querySelector('.productionStatus')?.remove();
 caption.remove();references.remove();timing.remove();prompt.rows=3;
 const own=shot.material_media_id&&mediaById(shot.material_media_id);
 const fields=[field('The presenter says',say)];
 if(own){prompt.remove();const note=document.createElement('p');note.className='productionCastLabel';note.textContent='Shows “'+own.name+'” from Media';fields.push(note);}
 else if(shot.layout==='presenter')prompt.remove();
 else {prompt.remove();fields.push(field('The picture shows',prompt));}
 if(own||shot.layout==='presenter')card.querySelector('.productionVisual').hidden=true;
 card.append(...fields,field('Layout',layout));
}
function renderProductionBoard(){
 const workspace=$('#storyboardWorkspace');if(!workspace?.classList.contains('on'))return;const body=$('.storyboardBody');let root=$('#productionBoard');if(!root){root=div('productionBoard');root.id='productionBoard';body.prepend(root);}if(root.contains(document.activeElement)&&['TEXTAREA','INPUT','SELECT'].includes(document.activeElement.tagName))return;
 if(productionReview&&root.querySelector('#approvedFinalLook'))return;
 root.replaceChildren();const board=productionView.data?.board||state.productionBoard;
 for(const child of [...body.children])if(child!==root)child.hidden=!productionManual;const footer=$('.storyboardFooter');if(footer)footer.hidden=!productionManual;
 const previousContinue=$('#productionContinue');if(previousContinue)previousContinue.remove();$('#storyboardGenerate').hidden=false;
 const top=div('productionBoardHead'),intro=div('productionBoardIntro');intro.innerHTML=productionManual?'<h2>Make the video</h2>':'<h2>Plan your film</h2>';top.appendChild(intro);
 const controls=div('productionBoardActions');
 controls.appendChild(magiaChatAction(productionManual?'Back to planning':'Storyboard settings (manual)',()=>{
  if(productionReview)leaveApprovedSceneForm();
  else productionManual=!productionManual;
  renderStoryboard();renderProductionBoard();
 },'btn ghost'));
  if(!productionManual){
  const magia=magiaChatAction('Open Magia',()=>openTimelineMagia('storyboard'),'btn magiaButton');
  magia.prepend($('#timelineMagiaBtn svg').cloneNode(true));controls.appendChild(magia);
}
 top.appendChild(controls);root.appendChild(top);
 if(!board){const empty=div('productionBoardEmpty');empty.innerHTML='<h3>What would you like to make?</h3><p>Start with an idea. Magia can plan scenes, captions, recurring characters and music.</p>';empty.appendChild(magiaChatAction('Describe your video',()=>openTimelineMagia('storyboard'),'btn primary'));root.appendChild(empty);return;}
 if(productionManual){
  $('.storyboardStyleSection').hidden=!!productionReview;
  $('#storyboardAdd').hidden=!!productionReview;
  $('#storyboardMagia').hidden=!!productionReview;
  if(productionReview){
   const extras=div('productionReviewOptions');
   extras.innerHTML='<label>Final video look <select class="txt" id="approvedFinalLook"><option value="original">Finished scene style</option><option value="sketch">Animated storyboard sketch</option></select></label><label><input type="checkbox" id="approvedMuteAudio"> Mute scene audio on the timeline</label><label><input type="checkbox" id="approvedSoundtrack"> Generate soundtrack</label>';
   root.appendChild(extras);
   $('#approvedFinalLook').value='original';
   $('#approvedSoundtrack').checked=productionReview.includeMusic;
   $('#approvedSoundtrack').disabled=!!productionReview.existingMusic;
  }
  return;
 }
 const look=div('productionStage'),lookTitle=document.createElement('h3');lookTitle.textContent='Final video look';look.appendChild(lookTitle);const style=document.createElement('select');style.className='txt';style.setAttribute('aria-label','Final video style');if(!board.video_style){const placeholder=document.createElement('option');placeholder.value='';placeholder.disabled=true;placeholder.textContent='Choose the final video look…';style.appendChild(placeholder);}for(const [value,text] of [['original','Finished scene style'],['sketch','Animated storyboard sketch'],['realistic','Photorealistic video']]){const option=document.createElement('option');option.value=value;option.textContent=text;style.appendChild(option);}style.value=board.video_style||'';style.disabled=(productionView.data?.requests||[]).some(productionBusy);style.addEventListener('change',()=>productionEdit({action:'configure',video_style:style.value}));look.appendChild(style);
 if(engine?.huashu_motion?.ready||board.engine==='huashu-motion'){if(!motionTemplates.length)loadMotionTemplates();const engineTitle=document.createElement('h3');engineTitle.textContent='Video engine';const engineSelect=document.createElement('select');engineSelect.className='txt';engineSelect.setAttribute('aria-label','Video engine');for(const [value,text] of [['h3','Installed video model'],['huashu-motion','Huashu Motion (motion graphics)']]){const option=document.createElement('option');option.value=value;option.textContent=text;engineSelect.appendChild(option);}engineSelect.value=board.engine||'h3';engineSelect.disabled=style.disabled;engineSelect.addEventListener('change',()=>productionEdit({action:'configure',engine:engineSelect.value}));look.prepend(engineTitle,engineSelect);if(board.engine==='huashu-motion'){lookTitle.hidden=true;style.hidden=true;}}const note=document.createElement('p');note.textContent='Choose the look for the next video generation. Each scene’s preview can be realistic or a planning sketch. Existing takes keep their generated look.';root.appendChild(look);
 const cast=div('productionStage productionCast'),castTitle=document.createElement('h3');castTitle.textContent='Cast';cast.appendChild(castTitle);const castNote=document.createElement('p');castNote.textContent='Approve one reference per character and reuse it in assigned scenes. References guide identity; review every result.';
 const castGrid=div('productionCastGrid');for(const character of board.cast||[]){const card=div('productionCharacter'),title=document.createElement('strong');title.textContent=characterDisplayName(character.name);
 const heading=div('productionSceneHead');heading.appendChild(title);
 const remove=toolButton('×',()=>removeStoryboardCharacter(character,board));
 remove.className='storyboardSceneRemove';remove.setAttribute('aria-label','Remove '+characterDisplayName(character.name));
 heading.appendChild(remove);card.appendChild(heading);const frame=div('productionPreviewEmpty');if(character.preview_url){const image=document.createElement('img');image.src=mediaPathUrl(character.preview_url);image.alt=character.name+' reference';const thumb=productionThumbnail(image,character.name+' reference');frame.appendChild(thumb);}const request=productionRequestFor(character.id,'characters'),job=request?.jobs?.find(j=>j.id===character.preview_scene_id);if(request)productionProgress(frame,job?.status||'queued');if(!character.character_id)frame.appendChild(productionGenerateButton('Generate character reference',{action:'characters',character_id:character.id},request,job?.id));else{const approved=document.createElement('span');approved.textContent='Reference approved';frame.appendChild(approved);}card.appendChild(frame);const copy=document.createElement('textarea');copy.className='txt';copy.value=character.description;copy.setAttribute('aria-label',character.name+' description');copy.addEventListener('change',()=>productionEdit({action:'revise-character',character_id:character.id,name:character.name,description:copy.value}));card.appendChild(copy);const scenes=document.createElement('p');scenes.textContent='Scenes '+board.scenes.map((s,i)=>character.shot_ids.includes(s.id)?i+1:null).filter(Boolean).join(', ');card.appendChild(scenes);const assignments=document.createElement('details'),assignmentTitle=document.createElement('summary');assignmentTitle.textContent='Choose scenes';assignments.appendChild(assignmentTitle);for(const [i,shot] of board.scenes.entries()){const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.value=shot.id;check.checked=character.shot_ids.includes(shot.id);label.append(check,document.createTextNode('Scene '+(i+1)));assignments.appendChild(label);}assignments.appendChild(magiaChatAction('Apply scene assignments',()=>showProductionProposal({action:'assign-character',character_id:character.id,shot_ids:[...assignments.querySelectorAll('input:checked')].map(i=>i.value),rewrite_scenes:true}),'btn ghost'));card.appendChild(assignments);if(character.preview_status==='ready'&&!character.character_id)card.appendChild(magiaChatAction('Approve character reference',()=>productionEdit({action:'approve-character',character_id:character.id}),'btn primary'));castGrid.appendChild(card);}root.appendChild(cast);
 const lesson=productionManual?null:productionView.data?.lesson;
 const sceneStage=div('productionStage'),sceneTitle=document.createElement('h3');sceneTitle.textContent='Scenes';sceneStage.appendChild(sceneTitle);const previewRequest=[...(productionView.data?.requests||[])].reverse().find(r=>r.action==='previews'&&productionBusy(r));const actions=div('productionBoardActions');if(previewRequest)actions.appendChild(productionGenerateButton('Generate missing previews',{action:'previews'},previewRequest));sceneStage.appendChild(actions);
 const grid=div('productionSceneGrid');for(const [index,shot] of board.scenes.entries()){
  const card=div('productionScene'),head=div('productionSceneHead'),label=document.createElement('strong'),status=document.createElement('span');label.textContent=shot.name||('Scene '+(index+1));status.className='productionStatus';status.textContent=shot.approved?'Approved':shot.preview_status==='ready'?(shot.preview_current?'Ready to review':'Preview outdated'):shot.preview_status==='running'?'Generating':shot.preview_status==='queued'?'Waiting in queue':'Needs review';head.append(label,status);
  const remove=toolButton('×',()=>productionEdit({action:'delete-scene',shot_ids:[shot.id]}));
  remove.className='storyboardSceneRemove';remove.setAttribute('aria-label','Delete '+shot.name);
  remove.disabled=!!productionRequestFor(shot.id,'video')||!!productionRequestFor(shot.id,'image');
  head.appendChild(remove);card.appendChild(head);
  const frame=div('productionVisual');frame.style.aspectRatio=(board.canvas?.width||state.canvas.width)+' / '+(board.canvas?.height||state.canvas.height);const videoRequest=productionRequestFor(shot.id,'video'),previewRequest=productionRequestFor(shot.id,'image'),request=videoRequest||previewRequest,sceneId=videoRequest?shot.video_scene_id:shot.preview_scene_id,job=request?.jobs?.find(j=>j.id===sceneId);
  if(shot.preview_url){const image=document.createElement('img');image.src=mediaPathUrl(shot.preview_url);image.alt=shot.name+' '+shot.preview_style+' preview';frame.appendChild(productionThumbnail(image,shot.name+' preview'));}
  const failed=shot.video_status==='error'||shot.preview_status==='error';if(request||!shot.preview_url||failed){const overlay=div('productionFrameActions');if(request){const live=state.scenes.find(s=>s.id===job?.id),p=live?.progress;const look=videoRequest?' · '+productionLook(request.shots.find(s=>s.id===shot.id)?.video_style||board.video_style):'',kind=videoRequest?'video':'image preview';productionProgress(overlay,job?.status||'queued',job?.status==='running'?'Generating '+kind+look+' · '+productionPhase(p):'Waiting for '+kind+look);}if(failed&&!request){productionProgress(overlay,'error','Generation failed');overlay.appendChild(magiaChatAction(shot.video_status==='error'?'Retry video':'Retry image preview',()=>editorTool('production-retry',{scene_id:shot.video_status==='error'?shot.video_scene_id:shot.preview_scene_id}).then(()=>refresh(true)),'btn primary'));}else if(board.engine==='huashu-motion'){const note=document.createElement('span');note.textContent='Huashu Motion · '+(motionTemplates.find(t=>t.id===shot.motion?.template)?.name||shot.motion?.template||'template');overlay.appendChild(note);if(shot.video_url)overlay.appendChild(magiaChatAction('Play video',()=>openProductionVideo(shot.video_url,shot.name+' generated video'),'btn ghost'));}else overlay.appendChild(productionGenerateButton('Generate image preview',{action:'previews',shot_ids:[shot.id]},request,job?.id));frame.appendChild(overlay);}else{const tools=div('productionFrameTools');if(shot.video_url)tools.appendChild(magiaChatAction('Play video',()=>openProductionVideo(shot.video_url,shot.name+' generated video'),'btn ghost'));tools.appendChild(magiaChatAction('Regenerate image',()=>showProductionProposal({action:'previews',shot_ids:[shot.id]}),'btn ghost'));card.appendChild(tools);}
  if(shot.caption&&shot.preview_url){const slug=state.slug;editorTool('production-caption-preview',{shot_id:shot.id}).then(result=>{if(state.slug!==slug||!frame.isConnected)return;const overlay=document.createElement('img');overlay.className='productionCaptionOverlay';overlay.alt=shot.caption;overlay.src=mediaPathUrl(result.url);frame.appendChild(overlay);}).catch(()=>{});}card.insertBefore(frame,card.querySelector('.productionFrameTools'));
  const prompt=document.createElement('textarea');prompt.className='txt';prompt.rows=4;prompt.value=shot.prompt;prompt.setAttribute('aria-label','Scene '+(index+1)+' prompt');prompt.addEventListener('change',()=>productionEdit({action:'revise',shot_ids:[shot.id],fields:{prompt:prompt.value}}));card.appendChild(prompt);
  const timing=div('productionSceneOptions'),duration=document.createElement('input');duration.type='number';duration.className='txt';duration.min=1;duration.max=15;duration.step=.1;duration.value=shot.seconds;duration.setAttribute('aria-label','Scene '+(index+1)+' duration in seconds');duration.addEventListener('change',()=>productionEdit({action:'revise',shot_ids:[shot.id],fields:{seconds:+duration.value}}));const durationLabel=document.createElement('label');durationLabel.textContent='Duration (seconds)';durationLabel.appendChild(duration);timing.appendChild(durationLabel);const treatment=document.createElement('select');treatment.className='txt';treatment.setAttribute('aria-label','Scene '+(index+1)+' preview style');for(const [v,text] of [['original','Scene look (colour)'],['sketch','Planning sketch'],['realistic','Photorealistic preview']]){const o=document.createElement('option');o.value=v;o.textContent=text;treatment.appendChild(o);}treatment.value=shot.preview_style;treatment.addEventListener('change',()=>productionEdit({action:'revise',shot_ids:[shot.id],fields:{preview_style:treatment.value}}));const treatmentLabel=document.createElement('label');treatmentLabel.textContent='Preview look';treatmentLabel.appendChild(treatment);treatmentLabel.hidden=board.engine==='huashu-motion';timing.appendChild(treatmentLabel);card.appendChild(timing);
  const caption=document.createElement('input');caption.className='txt';caption.value=shot.caption||'';caption.placeholder='Optional on-screen caption';caption.setAttribute('aria-label','Scene '+(index+1)+' caption');caption.addEventListener('change',()=>productionEdit({action:'revise',shot_ids:[shot.id],fields:{caption:caption.value}}));card.appendChild(caption);
  const references=document.createElement('details'),referenceTitle=document.createElement('summary');
  referenceTitle.textContent='Media references ('+(shot.reference_media_ids||[]).length+')';
  references.appendChild(referenceTitle);
  const selectedRefs=new Set(shot.reference_media_ids||[]);
  const picker=div('productionReferenceGrid');
  for(const item of state.media.filter(item=>['image','video','audio'].includes(item.kind)&&(!item.status||item.status==='ready'))){
   const button=document.createElement('button');button.type='button';button.className='productionReferenceCard';
   button.setAttribute('aria-label',item.name);button.setAttribute('aria-pressed',String(selectedRefs.has(item.id)));
   if(item.kind==='audio'){const icon=document.createElement('span');icon.textContent='♫';button.appendChild(icon);}
   else {const image=document.createElement('img');image.src=mediaPathUrl(item.thumb||item.src);image.alt='';button.appendChild(image);}
   const name=document.createElement('span');name.textContent=item.name;button.appendChild(name);
   button.addEventListener('click',()=>{if(selectedRefs.has(item.id))selectedRefs.delete(item.id);else selectedRefs.add(item.id);button.setAttribute('aria-pressed',String(selectedRefs.has(item.id)));});
   picker.appendChild(button);
  }
  references.append(picker,toolButton('Apply references',()=>productionEdit({action:'revise',shot_ids:[shot.id],fields:{reference_media_ids:[...selectedRefs]}})));
  card.appendChild(references);
  if(lesson)lessonSceneFields(card,shot,index,{prompt,timing,caption,references});
  if(shot.character_ids?.length){const line=document.createElement('p');line.className='productionCastLabel';line.textContent='Cast: '+shot.character_ids.map(id=>state.characters.find(c=>c.id===id)?.name||'Character').join(', ');card.appendChild(line);}
  const approval=document.createElement('label');approval.className='productionApproval';
  if(!lesson&&shot.preview_status==='ready'&&!shot.preview_current){const notice=document.createElement('p');notice.className='productionPreviewNotice';notice.textContent='This image predates your scene changes. Regenerate the image to review them visually, or approve the current scene text below.';card.appendChild(notice);}
  const approvalText=document.createElement('span');approvalText.textContent=shot.preview_current?'Approve scene':'Approve scene text';
  const approve=document.createElement('input');approve.type='checkbox';approve.checked=!!shot.approved;
  approve.setAttribute('role','switch');approve.setAttribute('aria-label','Approve '+shot.name);
  approve.disabled=!!request;
  approve.addEventListener('change',async()=>{
   const checked=approve.checked;
   approve.disabled=true;
   try{
    await productionEdit({action:checked?'approve':'unapprove',shot_ids:[shot.id],text_only:!shot.preview_current});
   }catch(error){approve.checked=!checked;toast(error.message,'err');}
   finally{approve.disabled=!!request;}
  });
  approval.append(approvalText,approve);if(!lesson)card.appendChild(approval);
  if(shot.preview_error||shot.video_error){const error=document.createElement('p');error.className='productionError';error.textContent=shot.video_error||shot.preview_error;card.appendChild(error);}grid.appendChild(card);
 }
 const addTile=toolButton('+ Add scene',()=>startStoryboardScene(board));
 addTile.className='productionScene productionAddScene';
 if(!lesson)grid.appendChild(addTile);
 sceneStage.appendChild(grid);
 const addCharacter=toolButton('+ Add character',()=>startStoryboardCharacter(board));
 addCharacter.className='productionScene productionAddScene';castGrid.appendChild(addCharacter);
 castGrid.classList.add('productionSceneGrid');cast.appendChild(castGrid);cast.hidden=!!lesson||board.engine==='huashu-motion';
 const settings=div('productionPlanningSettings');settings.appendChild(look);
 root.insertBefore(settings,cast);root.appendChild(sceneStage);
 if(lesson){settings.hidden=true;actions.hidden=true;root.insertBefore(lessonSteps(lesson),settings);return;}
 const produce=div('productionStage productionFinish'),title=document.createElement('h3');title.textContent='2. Make the video';const guidance=document.createElement('p'),approved=board.scenes.filter(s=>s.approved===true);guidance.textContent=approved.length+' of '+board.scenes.length+' scenes approved · Final video: '+(board.engine==='huashu-motion'?'Huashu Motion films':board.video_style?(board.video_style==='realistic'?'photorealistic':board.video_style==='sketch'?'animated sketch':'scene’s visual style'):'scene’s visual style');produce.appendChild(guidance);const include=document.createElement('button');include.type='button';include.className='btn ghost';include.setAttribute('aria-pressed',String(!!board.music_brief));include.textContent=board.existing_music_clip_id?'Keep existing music':board.music_brief?'Soundtrack included':'Add soundtrack';let includeMusic=!!board.music_brief&&!board.existing_music_clip_id;include.disabled=!!board.existing_music_clip_id;include.addEventListener('click',()=>{includeMusic=!includeMusic;include.textContent=includeMusic?'Soundtrack included':'Add soundtrack';include.setAttribute('aria-pressed',String(includeMusic));});
 const productionRequest=[...(productionView.data?.requests||[])].reverse().find(r=>r.action==='produce'&&productionBusy(r));include.disabled=include.disabled||!!productionRequest;const make=productionGenerateButton('Produce approved scenes',{action:'produce',shot_ids:approved.map(s=>s.id),include_music:includeMusic},productionRequest);// Soundtrack choice is captured by the production action below.
 if(!productionRequest&&!productionReview){
  const footer=$('.storyboardFooter');footer.hidden=false;
  const action=div('productionContinue');action.id='productionContinue';
  const replacement=magiaChatAction('Continue to storyboard settings',()=>{
   if(!approved.length){toast('Approve at least one scene to continue. Use “Approve scene” or “Approve scene text” under a scene.','err');return;}
   reviewApprovedSelection(board,approved,includeMusic);
  },'btn primary');
  action.appendChild(replacement);footer.appendChild(action);$('#storyboardGenerate').hidden=true;
 }else if(productionRequest){productionProgress(produce,productionRequest.status,productionRequest.jobs.filter(j=>['queued','running'].includes(j.status)).every(j=>j.kind==='music')?'Generating soundtrack…':'Making approved scenes…');produce.appendChild(make);}
 const latest=[...(productionView.data?.requests||[])].reverse().find(r=>r.action==='produce'),musicError=latest?.jobs.find(j=>j.kind==='music'&&j.status==='error');if(musicError){const error=document.createElement('p');error.className='productionError';error.textContent='Soundtrack failed: '+musicError.error;produce.appendChild(error);produce.appendChild(magiaChatAction('Retry soundtrack',()=>editorTool('production-retry',{scene_id:musicError.id}).then(()=>refresh(true)),'btn ghost'));}const completed=[...(productionView.data?.requests||[])].reverse().find(r=>r.action==='produce'&&r.status==='awaiting review');if(completed)produce.appendChild(magiaChatAction('Review sequence placement',()=>useProductionRequest(completed.id),'btn primary')); if(productionRequest){look.hidden=cast.hidden=true;}
 root.appendChild(produce);
}

function renderProductionChatJobs(host){
 if(magiaWorkspace==='storyboard'){renderCastReview(host);if(storyboardCharacterForm?.project===state.slug&&storyboardCharacterForm.boardId===productionView.data?.board?.id)host.appendChild(storyboardCharacterForm.node);return;}
 const requests=productionView.data?.requests?.filter(r=>(magiaWorkspace==='storyboard'?['produce'].includes(r.action):['extend','regenerate'].includes(r.action))&&r.status!=='used'&&r.status!=='cancelled').slice(-3)||[];
 for(const request of requests){const card=div('magiaChatProposal'),title=document.createElement('strong');title.textContent=({previews:'Image previews',produce:'Storyboard production',extend:'Scene continuation',regenerate:'New scene take'}[request.action]||'Generation')+' · '+request.status;card.appendChild(title);const summary=document.createElement('p');summary.className='productionChatSummary';summary.textContent=(request.jobs||[]).filter(j=>j.status==='ready').length+' of '+(request.jobs||[]).length+' ready. Progress is shown on the storyboard scenes.';card.appendChild(summary);if(request.status==='awaiting review'&&request.action!=='previews')card.appendChild(magiaChatAction(request.action==='extend'?'Review continuation & ripple':'Review generated take',()=>useProductionRequest(request.id),'btn primary'));if(['running','queued','approved'].includes(request.status))card.appendChild(magiaChatAction('Cancel generation',()=>editorTool('production-cancel',{request_id:request.id}).then(()=>refresh(true)),'btn ghost'));host.appendChild(card);}
}

function productionThumbnail(image,title){const button=document.createElement('button');button.type='button';button.className='productionThumb';button.setAttribute('aria-label','Enlarge '+title);button.appendChild(image);button.addEventListener('click',()=>openProductionImage(image.src,title));return button;}
function openProductionImage(src,title){let dialog=$('#productionImageDialog');if(!dialog){dialog=document.createElement('dialog');dialog.id='productionImageDialog';dialog.className='productionImageDialog';dialog.setAttribute('aria-label','Storyboard image preview');const close=document.createElement('button');close.type='button';close.className='sheetClose';close.setAttribute('aria-label','Close image preview');close.textContent='×';close.addEventListener('click',()=>dialog.close());const image=document.createElement('img');dialog.append(close,image);dialog.addEventListener('click',event=>{if(event.target===dialog){const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();}});document.body.appendChild(dialog);}const image=dialog.querySelector('img');image.src=mediaPathUrl(src);image.alt=title;if(!dialog.open)dialog.showModal();}

function openProductionVideo(src,title){const dialog=document.createElement('dialog');dialog.className='productionImageDialog';dialog.setAttribute('aria-label',title);const close=toolButton('×',()=>dialog.close());close.className='sheetClose';close.setAttribute('aria-label','Close video take');const video=document.createElement('video');video.src=mediaPathUrl(src);video.controls=true;video.style.cssText='max-width:85vw;max-height:80vh';dialog.append(close,video);dialog.addEventListener('close',()=>{video.pause();dialog.remove();});document.body.appendChild(dialog);dialog.showModal();}
function reviewApprovedSelection(board,approved,includeMusic){
 castReview={project:state.slug,boardId:board.id,ids:approved.map(shot=>shot.id),includeMusic,selected:new Set(approved.map(shot=>shot.id)),sceneContent:new Map(approved.map(shot=>[shot.id,castReviewSceneContent(shot)]))};
 openTimelineMagia('storyboard');
 magiaChatAdd(magiaChatSession(),'assistant','Choose which approved scenes to make. If characters recur, I can draft a Cast and generate references for you to review first.');
 renderMagiaChat();
}

function castReviewSceneContent(shot){
 return JSON.stringify([shot.prompt,shot.seconds,shot.caption,shot.preview_style,shot.video_style,shot.reference_media_ids,shot.caption_style]);
}
function renderCastReview(host){
 const review=castReview,board=productionView.data?.board;
 if(!review||review.project!==state.slug||review.boardId!==board?.id)return;
 const card=div('magiaChatProposal castReviewSummary');
 const title=document.createElement('h3');title.textContent='Prepare scenes for production';card.appendChild(title);
 const intro=document.createElement('p');intro.className='castReviewIntro';intro.textContent='Choose scenes, then prepare their character references before reviewing production settings.';card.appendChild(intro);
 const sceneSection=div('castReviewSection'),sceneTitle=document.createElement('strong');sceneTitle.textContent='Selected scenes';sceneSection.appendChild(sceneTitle);
 for(const shot of board.scenes.filter(shot=>review.ids.includes(shot.id))){
  const label=document.createElement('label'),check=document.createElement('input');
  check.type='checkbox';check.checked=review.selected.has(shot.id);
  check.onchange=()=>{if(check.checked)review.selected.add(shot.id);else review.selected.delete(shot.id);renderMagiaChat();};
  label.append(check,' '+shot.name);sceneSection.appendChild(label);
 }
 card.appendChild(sceneSection);
 const characters=(board.cast||[]).filter(person=>person.shot_ids.some(id=>review.selected.has(id)));
 const missing=characters.filter(person=>!person.character_id);
 const transition=async action=>{await productionEdit(action);renderMagiaChat();};
 const refs=div('castReviewSection'),refsTitle=document.createElement('strong');refsTitle.textContent='Character references';refs.appendChild(refsTitle);
 const readiness=document.createElement('p');readiness.className='castReviewReadiness';readiness.textContent=missing.length?missing.length+' reference'+(missing.length===1?' needs':'s need')+' attention: '+missing.map(p=>p.name).join(', ')+'. Generate missing images, then approve each reference.':characters.length?'All character references are approved.':'No recurring characters assigned to these scenes.';refs.appendChild(readiness);
 if(!characters.length)refs.appendChild(toolButton('Suggest recurring characters',()=>transition({action:'suggest-characters'})));
 for(const person of characters){
  const item=div('castReviewCharacter'),copy=div('castReviewCharacterCopy'),name=document.createElement('strong');name.textContent=person.name;copy.appendChild(name);
  const status=document.createElement('span');status.className='castReviewStatus'+(person.character_id?' ready':'');status.textContent=person.character_id?'Approved':person.preview_status==='ready'?'Needs approval':['queued','running'].includes(person.preview_status)?'Generating reference…':person.preview_status==='error'?'Generation failed':'Reference image missing';copy.appendChild(status);
  const description=document.createElement('p');description.textContent=person.description;copy.appendChild(description);item.appendChild(copy);
  if(person.preview_url){const image=document.createElement('img');image.src=mediaPathUrl(person.preview_url);image.alt=person.name+' reference';item.appendChild(productionThumbnail(image,person.name+' reference'));}
  if(!person.character_id){
   if(person.preview_status==='ready'){const approve=toolButton('Approve '+person.name+' reference',()=>transition({action:'approve-character',character_id:person.id}));approve.className='btn primary';item.appendChild(approve);}
   else if(!['queued','running'].includes(person.preview_status))item.appendChild(toolButton('Generate '+person.name+' reference',()=>transition({action:'characters',character_id:person.id})));
  }
  refs.appendChild(item);
 }
 card.appendChild(refs);
 const footer=div('castReviewFooter'),next=document.createElement('p');next.textContent=missing.length?'Next: finish the character references above to continue.':'Next: review video style, soundtrack and production settings. Nothing is generated when you continue.';footer.appendChild(next);
 const continueButton=toolButton('Confirm selected scenes and continue',async()=>{
  try{
  const ids=[...review.selected];
  if(!ids.length)throw new Error('Choose at least one scene');
  const current=(await editorTool('production-state')).board;
  if(current?.id!==review.boardId)throw new Error('The storyboard changed. Select the scenes again.');
  const chosen=current.scenes.filter(shot=>ids.includes(shot.id));
  const needsApproval=chosen.filter(shot=>!shot.approved);
  if(needsApproval.length){
   if(!characters.some(person=>person.character_id)||needsApproval.some(shot=>review.sceneContent.get(shot.id)!==castReviewSceneContent(shot)))throw new Error('Review the changed scenes in planning before continuing.');
   await editorTool('production-edit',{action:'approve',shot_ids:needsApproval.map(shot=>shot.id)});
  }
  const updated=(await editorTool('production-state')).board;
  castReview=null;closeTimelineMagia();
  openApprovedSceneForm(updated,updated.scenes.filter(shot=>ids.includes(shot.id)&&shot.approved),review.includeMusic);
  }catch(error){toast(error.message,'err');}
 });
 continueButton.className='btn primary';continueButton.disabled=missing.length>0;footer.appendChild(continueButton);card.appendChild(footer);
 host.appendChild(card);
}

function openApprovedSceneForm(board,approved,includeMusic){
 const previous=ensureStoryboardDraft();
 productionReview={previous,includeMusic,existingMusic:board.existing_music_clip_id};
 clearTimeout(storyboardSaveTimer);
 storyboardDraft={...structuredClone(previous),output:{...previous.output,aspect:canvasAspect(board.canvas)},scenes:approved.map(shot=>({
  ...structuredClone(shot),continue_previous:false,params:{frames:Math.round(shot.seconds*24)}
 }))};
 productionManual=true;
 renderStoryboard();renderProductionBoard();
 $('.storyboardBody').scrollTop=0;
}
function leaveApprovedSceneForm(){
 storyboardDraft=productionReview.previous;
 productionReview=null;
 productionManual=false;
}
async function generateApprovedSceneForm(){
 if(storyboardSubmitting)return;
 captureStoryboardFields();
 storyboardSubmitting=true;
 const button=$('#storyboardGenerate');button.disabled=true;
 try{
  const draft=storyboardDraft;
  const result=await editorTool('production-propose',{
   action:'produce',shot_ids:draft.scenes.map(scene=>scene.id),
   video_style:$('#approvedFinalLook').value,include_music:$('#approvedSoundtrack').checked,
   mute_scene_audio:$('#approvedMuteAudio').checked,output:draft.output,
   render_scenes:draft.scenes.map(scene=>({id:scene.id,prompt:scene.prompt,frames:scene.params.frames,
    character_ids:scene.character_ids||[],character_reference_ids:scene.character_reference_ids||{},
    reference_media_ids:scene.reference_media_ids||[]}))
  });
  await editorTool('chat-apply',{id:result.proposal.id});
  closeStoryboard();await refresh(true);toast('Approved videos queued','ok');
 }catch(error){toast(error.message,'err');}
 finally{storyboardSubmitting=false;button.disabled=false;}
}

function startStoryboardScene(board){
 openTimelineMagia('storyboard');
 const session=magiaChatSession();
 magiaChatAdd(session,'assistant','What happens in the next scene? Describe the action and setting, or continue the story from the previous scene.');
 const host=$('#magiaChatBody'),form=div('magiaChatProposal'),text=document.createElement('textarea');
 text.className='txt';text.placeholder='Describe your new scene…';text.setAttribute('aria-label','New scene description');
 const continueLabel=document.createElement('label'),continuation=document.createElement('input');
 continuation.type='checkbox';continueLabel.append(continuation,' Continue the previous scene');
 const previous=board.scenes.at(-1);
 if(previous){const suggestion=toolButton('Continue after '+previous.name,()=>{continuation.checked=true;text.value='Continue the story after this moment: '+previous.prompt;text.focus();});form.appendChild(suggestion);}
 form.append(text,continueLabel,toolButton('Add text scene',async button=>{
  if(!text.value.trim()){text.focus();throw new Error('Describe what happens in the scene first.');}
  button.disabled=true;
  try{await productionEdit({action:'add-scene',prompt:text.value.trim(),continue_previous:continuation.checked});form.remove();magiaChatAdd(session,'assistant','Scene added for review. You can revise its text or generate an image preview.');}
  catch(error){button.disabled=false;throw error;}
 }));
 host.appendChild(form);text.focus();
}

function startStoryboardCharacter(board){
 storyboardCharacterForm=null;openTimelineMagia('storyboard');
 const draft={board,step:1,name:'',description:'',direction:'',selected:null,reuseCharacterId:null};
 renderCharacterWizard(draft);
}
function reviewCharacterScenes(board,name,description,reuseCharacterId=null){
 if(!name.trim())throw new Error('Enter the character name first.');
 storyboardCharacterForm=null;openTimelineMagia('storyboard');
 renderCharacterWizard({board,step:2,name,description,direction:'',selected:null,reuseCharacterId});
}
function renderCharacterWizard(draft){
 const {board}=draft,session=magiaChatSession();
 const previous=storyboardCharacterForm?.node;storyboardCharacterForm=null;previous?.remove();
 const form=div('magiaChatProposal storyboardCharacterForm'),heading=document.createElement('strong');
 heading.textContent=draft.step===1?'Step 1 of 2 · Character details':'Step 2 of 2 · Scenes';form.appendChild(heading);
 if(draft.step===1){
  form.appendChild(toolButton('Suggest characters from scenes',async button=>{
   button.disabled=true;const current=storyboardCharacterForm;storyboardCharacterForm=null;
   try{const result=await editorTool('production-propose',{action:'suggest-characters'});session.pending=result.proposal;magiaChatAdd(session,'assistant','Review the suggested new characters before adding them.',{proposal:result.proposal});form.remove();}
   catch(error){storyboardCharacterForm=current;toast(error.message,'err');renderMagiaChat();}
   finally{button.disabled=false;}
  }));
  const available=(state.characters||[]).filter(character=>!(board.cast||[]).some(person=>person.character_id===character.id||person.name.trim().toLowerCase()===character.name.trim().toLowerCase()));
  if(available.length){const label=document.createElement('p');label.textContent='Other saved characters';form.appendChild(label);for(const character of available)form.appendChild(toolButton(characterDisplayName(character.name),()=>{draft.name=character.name;draft.description=character.description||'';draft.reuseCharacterId=character.id;draft.step=2;renderCharacterWizard(draft);}));}
  const name=document.createElement('input'),description=document.createElement('textarea');name.className=description.className='txt';
  name.placeholder='Character name';name.setAttribute('aria-label','Character name');name.value=draft.name;
  description.placeholder='Appearance, hair, clothes and distinctive features';description.setAttribute('aria-label','Character description');description.value=draft.description;
  name.oninput=()=>{draft.name=name.value;draft.reuseCharacterId=null;};description.oninput=()=>{draft.description=description.value;draft.reuseCharacterId=null;};
  form.append(name,description,toolButton('Choose character scenes',()=>{if(!draft.name.trim()){name.focus();throw new Error('Enter the character name first.');}draft.step=2;renderCharacterWizard(draft);}));
 }else{
  const identity=document.createElement('p');identity.textContent=draft.name+' · '+draft.description;form.appendChild(identity);
  if(!draft.selected)draft.selected=new Set(board.scenes.filter(scene=>scene.prompt.toLowerCase().includes(draft.name.trim().toLowerCase())).map(scene=>scene.id));
  for(const scene of board.scenes){const row=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.checked=draft.selected.has(scene.id);check.onchange=()=>{if(check.checked)draft.selected.add(scene.id);else draft.selected.delete(scene.id);};row.append(check,' '+scene.name);form.appendChild(row);}
  const direction=document.createElement('textarea');direction.className='txt';direction.placeholder='How should this character fit the story?';direction.setAttribute('aria-label','Character story direction');direction.value=draft.direction;direction.oninput=()=>draft.direction=direction.value;
  const actions=div('productionBoardActions');actions.append(toolButton('Back to character details',()=>{draft.step=1;renderCharacterWizard(draft);}),toolButton('Review character assignment',async button=>{
   if(!draft.selected.size)throw new Error('Choose at least one scene.');
   button.disabled=true;session.characterContext={name:draft.name.trim(),description:draft.description.trim()};saveMagiaChat(session);storyboardCharacterForm=null;
   const ok=await showProductionProposal({action:'add-character',reuse_character_id:draft.reuseCharacterId,name:draft.name.trim(),description:draft.description.trim(),direction:draft.direction.trim(),shot_ids:[...draft.selected]});
   if(ok)form.remove();else renderCharacterWizard(draft);
  }));form.append(direction,actions);
 }
 storyboardCharacterForm={project:state.slug,boardId:board.id,node:form,draft};$('#magiaChatBody').appendChild(form);form.scrollIntoView({block:'nearest'});
}

function characterDisplayName(name){
 return name===name.toUpperCase()?name.toLowerCase().replace(/(^|[ -])\p{L}/gu,letter=>letter.toUpperCase()):name;
}
async function removeStoryboardCharacter(character,board){
 const affected=board.scenes.filter(shot=>character.shot_ids.includes(shot.id)||shot.prompt.toLowerCase().includes(character.name.toLowerCase()));
 await productionEdit({action:'remove-character',character_id:character.id});
 const session=magiaChatSession();
 if(session.characterContext?.name.toLowerCase()===character.name.toLowerCase()){
  session.characterContext=null;saveMagiaChat(session);
 }
 if(!affected.length)return;
 openTimelineMagia('storyboard');
 magiaChatAdd(magiaChatSession(),'assistant',characterDisplayName(character.name)+' was removed from the storyboard Cast. Would you like to revise the scenes where they appeared?',{
  suggestions:[{label:'Revise affected scenes',message:'Revise scenes '+affected.map(shot=>board.scenes.indexOf(shot)+1).join(', ')+' to remove '+character.name+' from the story. Preserve the other characters and the story continuity.'}]
 });
}
