// popup.js v7 — 2 tabs, 2 columns, 3 modes

let agents=[], results=[], activeChains=[], orchestrations=[], pipelines=[], loops=[];
let msgLog=[], currentResultView='results', plaintextMode=true;
const pipeLogs={}, orchLogs={}, loopLogs={};
let pipeSteps=[], nextStepId=1;
function savePipeConfig() {
  chrome.storage.local.set({
    pipe_steps: pipeSteps,
    pipe_next_id: nextStepId,
    pipe_init_text: document.getElementById('pipeInitText')?.value || ''
  });
}
let isFullscreen=false, isAOT=false;
const DEFAULT_W=840, DEFAULT_H=660, MIN_W=500, MIN_H=440;

// ── Init ──────────────────────────────────────────────────────────
chrome.runtime.sendMessage({type:'GET_STATE'}, r => {
  if (!r) return;
  agents=r.agents||[]; activeChains=r.chains||[]; orchestrations=r.orchestrations||[];
  pipelines=r.pipelines||[]; results=r.results||[]; loops=r.loops||[];
  msgLog=r.messageLog||[];
  if (r.plaintextMode !== undefined) {
    plaintextMode = r.plaintextMode;
    const chk = document.getElementById('plaintextToggle');
    const lbl = document.getElementById('plaintextChk');
    if (chk) chk.checked = plaintextMode;
    if (lbl) lbl.classList.toggle('on', plaintextMode);
  }
  if (r.pipeLogs) Object.assign(pipeLogs, r.pipeLogs);
  if (r.orchLogs) Object.assign(orchLogs, r.orchLogs);
  if (r.loopLogs) Object.assign(loopLogs, r.loopLogs);
  renderAgents(); renderQueue(r.queue||[]); renderChains();
  renderOrch(); renderPipeSessions(); renderLoops(); renderPipeCanvas(); renderResults(); renderMsgLog(); renderOrchFlow(); updateStats();
});

chrome.storage.local.get(['popup_w','popup_h','popup_col_w','pipe_steps','pipe_next_id','pipe_init_text'], r => {
  document.body.style.width    = Math.max(MIN_W, r.popup_w||DEFAULT_W) + 'px';
  document.body.style.minHeight= Math.max(MIN_H, r.popup_h||DEFAULT_H) + 'px';
  if (r.popup_col_w) document.getElementById('colAgents').style.width = r.popup_col_w + 'px';
  if (r.pipe_steps && Array.isArray(r.pipe_steps) && r.pipe_steps.length > 0) {
    pipeSteps = r.pipe_steps;
    nextStepId = r.pipe_next_id || (Math.max(...pipeSteps.map(s=>s.id||0)) + 1);
    renderPipeCanvas();
  }
  if (r.pipe_init_text) {
    const el = document.getElementById('pipeInitText');
    if (el) el.value = r.pipe_init_text;
  }
});

// ── Live messages ─────────────────────────────────────────────────
chrome.runtime.onMessage.addListener(msg => {
  if (msg.type==='AGENTS')         { agents=msg.list; renderAgents(); updateStats(); }
  if (msg.type==='QUEUE')          { renderQueue(msg.list); updateStats(); }
  if (msg.type==='CHAINS')         { activeChains=msg.list; renderChains(); }
  if (msg.type==='ORCHESTRATIONS') { orchestrations=msg.list; renderOrch(); renderOrchFlow(); }
  if (msg.type==='PIPELINES')      { pipelines=msg.list; renderPipeSessions(); }
  if (msg.type==='LOOPS')          { loops=msg.list; renderLoops(); }
  if (msg.type==='RESULTS_CLEARED'){ results=[]; renderResults(); }
  if (msg.type==='AUTO_ROUTE') {
    // Показываем уведомление об авторутинге
    const bar = document.createElement('div');
    bar.style.cssText = `position:fixed;bottom:30px;left:50%;transform:translateX(-50%);background:rgba(0,229,255,.12);border:1px solid rgba(0,229,255,.3);color:var(--acc);font-family:'JetBrains Mono',monospace;font-size:10px;padding:5px 12px;border-radius:6px;z-index:9999;white-space:nowrap;`;
    bar.textContent = `🔀 Авторутинг: ${msg.from} → ${msg.to}`;
    document.body.appendChild(bar);
    setTimeout(()=>bar.remove(), 3500);
  }
  if (msg.type==='LOOP_LOG_LINE') {
    if (!loopLogs[msg.loopId]) loopLogs[msg.loopId]=[];
    loopLogs[msg.loopId].push(msg.text); renderLoops();
  }
  if (msg.type==='PIPE_LOG') {
    if (!pipeLogs[msg.pipeId]) pipeLogs[msg.pipeId]=[];
    pipeLogs[msg.pipeId].push(msg.text); renderPipeSessions();
  }
  if (msg.type==='ORCH_LOG') {
    if (!orchLogs[msg.orchId]) orchLogs[msg.orchId]=[];
    orchLogs[msg.orchId].push(msg.text); renderOrch();
  }
  if (msg.type==='RESULT') {
    results.unshift(msg);
    if (results.length>200) results=results.slice(0,200);
    renderResults(); flashResults();
  }
  if (msg.type==='MSG_LOG_ENTRY') {
    msgLog.push(msg.entry);
    if (msgLog.length>300) msgLog=msgLog.slice(-300);
    renderMsgLog(); if (currentResultView==='msglog') flashResults();
  }
  if (msg.type==='LOG_CLEARED') { msgLog=[]; renderMsgLog(); }
  if (msg.type==='ORCH_FINAL') {
    // Stamp done time for flow widget auto-hide
    const finO = orchestrations.find(o=>o.id===msg.orchId);
    if (finO) finO._doneAt = Date.now();
    showFinal(msg.text, msg.orchestratorName, msg.orchId);
    renderOrchFlow();
    flashResults();
  }
  if (msg.type==='LOOP_FINAL') {
    showFinal(msg.text, `Агентный цикл ${msg.loopId}`);
    flashResults();
  }
  if (msg.type==='PIPE_DONE') { showFinal(msg.finalText,'Пайплайн — итог'); flashResults(); }
});

// ── Window controls ───────────────────────────────────────────────
function toggleFs() {
  isFullscreen=!isFullscreen;
  const btn=document.getElementById('fsBtn');
  document.body.classList.toggle('fullscreen', isFullscreen);
  btn.textContent = isFullscreen ? '⊠' : '⛶';
  btn.classList.toggle('fs-on', isFullscreen);
  btn.title = isFullscreen ? 'Выйти из полного экрана' : 'Полный экран';
  document.querySelectorAll('.rh').forEach(h => h.style.display = isFullscreen ? 'none' : '');
}
// Detect standalone window via URL param — prevents re-opening loop
const IS_STANDALONE = location.search.includes('standalone=1');

function toggleAOT() {
  if (IS_STANDALONE) {
    // Already standalone — just toggle visual indicator
    isAOT = !isAOT;
    _setAOT(isAOT);
    return;
  }
  // Open exactly ONE standalone window with ?standalone=1 flag
  const w = Math.max(MIN_W, document.body.offsetWidth || DEFAULT_W);
  const h = Math.max(MIN_H, document.body.offsetHeight || DEFAULT_H);
  const url = chrome.runtime.getURL('popup.html') + '?standalone=1';
  chrome.windows.create({ url, type: 'popup', width: w, height: h, focused: true }, win => {
    if (win) try { chrome.windows.update(win.id, { alwaysOnTop: true }, () => {}); } catch(e) {}
  });
}

function _setAOT(state) {
  isAOT = state;
  const btn = document.getElementById('aotBtn');
  document.getElementById('aotBar').classList.toggle('show', state);
  btn.classList.toggle('on', state);
  btn.title = state ? 'Отключить подсветку' : 'Поверх всех окон';
}

// Auto-activate indicator if this IS the standalone window
if (IS_STANDALONE) _setAOT(true);
function resetSize() {
  document.body.style.width=DEFAULT_W+'px'; document.body.style.minHeight=DEFAULT_H+'px';
  isFullscreen=false; document.body.classList.remove('fullscreen');
  const btn=document.getElementById('fsBtn'); btn.textContent='⛶'; btn.classList.remove('fs-on');
  document.querySelectorAll('.rh').forEach(h=>h.style.display='');
  chrome.storage.local.set({popup_w:DEFAULT_W,popup_h:DEFAULT_H});
}

// ── Outer resize ──────────────────────────────────────────────────
(function initResize() {
  let active=false, dir='', sx,sy,sw,sh, timer=null;
  document.querySelectorAll('.rh').forEach(h => {
    h.addEventListener('mousedown', e => {
      if (isFullscreen) return;
      active=true; dir=h.dataset.dir;
      sx=e.clientX; sy=e.clientY;
      sw=document.body.offsetWidth; sh=document.body.offsetHeight;
      e.preventDefault(); document.body.style.userSelect='none';
    });
  });
  document.addEventListener('mousemove', e => {
    if (!active) return;
    const dx=e.clientX-sx, dy=e.clientY-sy;
    let w=sw, h=sh;
    if (dir.includes('e')) w=Math.max(MIN_W, sw+dx);
    if (dir.includes('w')) w=Math.max(MIN_W, sw-dx);
    if (dir.includes('s')) h=Math.max(MIN_H, sh+dy);
    if (dir.includes('n')) h=Math.max(MIN_H, sh-dy);
    document.body.style.width=w+'px'; document.body.style.minHeight=h+'px';
  });
  document.addEventListener('mouseup', () => {
    if (!active) return; active=false;
    document.body.style.userSelect='';
    clearTimeout(timer);
    timer=setTimeout(()=>chrome.storage.local.set({popup_w:document.body.offsetWidth,popup_h:document.body.offsetHeight}),500);
  });
})();

// ── Column splitter ───────────────────────────────────────────────
(function initSplit() {
  const spl=document.getElementById('colSplit');
  const col=document.getElementById('colAgents');
  let active=false, sx=0, sw=0, timer=null;
  spl.addEventListener('mousedown', e => {
    active=true; sx=e.clientX; sw=col.offsetWidth;
    spl.classList.add('drag');
    document.body.style.userSelect='none'; e.preventDefault();
  });
  document.addEventListener('mousemove', e => {
    if (!active) return;
    const w=Math.max(180, Math.min(sw+e.clientX-sx, document.body.offsetWidth*0.6));
    col.style.width=w+'px';
  });
  document.addEventListener('mouseup', () => {
    if (!active) return; active=false;
    spl.classList.remove('drag');
    document.body.style.userSelect='';
    clearTimeout(timer);
    timer=setTimeout(()=>chrome.storage.local.set({popup_col_w:col.offsetWidth}),500);
  });
})();

// ── Tab switching ─────────────────────────────────────────────────
function switchTab(name) {
  document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('on',t.dataset.tab===name));
  document.querySelectorAll('.pane').forEach(p=>p.classList.toggle('on',p.id==='pane-'+name));
  if (name==='results') document.getElementById('td-results').classList.remove('show');
}
function flashResults() {
  const active=document.querySelector('.tab[data-tab="results"].on');
  if (!active) document.getElementById('td-results').classList.add('show');
}

// ── Mode switching (within right column) ─────────────────────────
function switchMode(name) {
  document.querySelectorAll('.mtab').forEach(t=>t.classList.toggle('on',t.dataset.mode===name));
  document.querySelectorAll('.mpane').forEach(p=>p.classList.toggle('on',p.id==='mpane-'+name));
}

// ══ AGENTS ════════════════════════════════════════════════════════
function renderAgents() {
  const el=document.getElementById('agentsList');
  document.getElementById('agentsCount').textContent=agents.length;
  if (!agents.length) { el.innerHTML='<div class="empty">Открой вкладки AI ниже</div>'; updateOrchUI(); return; }
  el.innerHTML=agents.map(a=>`
    <div class="acard ${a.status} ${a.isOrchestrator?'orch-card':''}">
      <div class="atop">
        <div class="dot ${a.status}"></div>
        ${a.isOrchestrator?'<span class="orch-badge">👑</span>':''}
        <span class="pbadge">${emoji(a.platform)}</span>
        <input class="aname" data-field="name" data-tabid="${a.tabId}" value="${esc(a.customName||a.name)}" placeholder="Имя">
        <span class="adone">${a.done||0}✓</span>
        <div class="abtns">
          <button class="ibtn ${a.isOrchestrator?'orch-on':''}" data-action="toggleOrch" data-tabid="${a.tabId}" title="Назначить главным">👑</button>
          <button class="ibtn" data-action="focusTab" data-tabid="${a.tabId}" title="Перейти на вкладку">👁</button>
          <button class="ibtn red" data-action="closeAgent" data-tabid="${a.tabId}" title="Закрыть вкладку">✕</button>
        </div>
      </div>
      <div class="arole">
        <div class="role-row">
          <select class="role-sel" data-field="role-preset" data-tabid="${a.tabId}" title="Выбрать должность">
            <option value="">— должность —</option>
          </select>
          <button class="role-edit-btn" data-action="openRolesModal" title="Редактировать должности">✏️</button>
        </div>
        <div class="role-preview ${a.rolePreset ? 'v' : ''}" data-tabid="${a.tabId}">${esc(a.rolePreset ? (getRoles().find(r=>r.id===a.rolePreset)?.name || '') : '')}</div>
        <textarea class="rinput ${a.rolePreset ? '' : 'v'}" data-field="role" data-tabid="${a.tabId}" placeholder="или введи роль вручную...">${esc(a.role||'')}</textarea>
      </div>
      <div class="alast ${a.lastResult?'v':''}">${esc((a.lastResult||'').slice(0,120))}${(a.lastResult||'').length>120?'…':''}</div>
    </div>`).join('');
  updateTargetSel(); updateOrchUI(); updateLoopArchitectSel();
  setTimeout(fillRoleSelects, 0);
}

function updateOrchUI() {
  const oa=agents.find(a=>a.isOrchestrator);
  const ws=agents.filter(a=>!a.isOrchestrator);
  const btn=document.getElementById('startOrchBtn');
  const info=document.getElementById('orchInfo');
  if (oa&&ws.length>0) {
    btn.disabled=false;
    info.textContent=`👑 ${oa.customName||oa.name} → ${ws.length} исполнителей`;
    info.className='orch-info-box ok';
  } else if (!oa) {
    btn.disabled=true; info.textContent='Назначь одного агента главным — нажми 👑 на карточке слева';
    info.className='orch-info-box';
  } else {
    btn.disabled=true; info.textContent='Нужен хотя бы 1 исполнитель (не-главный агент)';
    info.className='orch-info-box';
  }
}

function toggleOrchestrator(tabId) {
  const a=agents.find(a=>a.tabId===tabId); if (!a) return;
  const newVal=!a.isOrchestrator;
  if (newVal) agents.forEach(ag=>{ if(ag.tabId!==tabId&&ag.isOrchestrator) chrome.runtime.sendMessage({type:'SET_AGENT',tabId:ag.tabId,isOrchestrator:false}); });
  chrome.runtime.sendMessage({type:'SET_AGENT',tabId,isOrchestrator:newVal});
}

function updateTargetSel() {
  const base=`<option value="ALL">📡 Всем агентам</option><option value="ANY">⚡ Первому свободному</option>`;
  document.getElementById('targetSel').innerHTML=base+agents.map(a=>`<option value="${a.tabId}">${emoji(a.platform)} ${esc(a.customName||a.name)}</option>`).join('');
}

function updateLoopArchitectSel() {
  const sel = document.getElementById('loopArchitect');
  if (!sel) return;
  const prev = sel.value;
  sel.innerHTML = agents.map(a => {
    const label = `${emoji(a.platform)} ${esc(a.customName||a.name)}${a.isOrchestrator?' 👑':''}`;
    return `<option value="${a.tabId}"${a.isOrchestrator?' selected':''}>${label}</option>`;
  }).join('');
  // Сохраняем предыдущий выбор если агент ещё существует
  if (prev && agents.find(a => String(a.tabId) === prev)) sel.value = prev;
}

// ══ TASK MODE ═════════════════════════════════════════════════════
function sendTask() {
  const text=document.getElementById('taskText').value.trim(); if (!text) return;
  chrome.runtime.sendMessage({type:'SEND_TASK',text,target:document.getElementById('targetSel').value,role:document.getElementById('roleInput').value.trim()});
}
function renderQueue(list) {
  const el=document.getElementById('queueList');
  if (!list.length) { el.innerHTML='<div class="empty">Задач нет</div>'; return; }
  el.innerHTML=list.slice().reverse().map(t=>{
    let lbl='';
    if (t.isSynthesis) lbl=`<span class="qlbl qlbl-synth">🧠</span>`;
    else if (t.pipeId) lbl=`<span class="qlbl qlbl-pipe">🔀${t.pipeId} с${(t.pipeStep??0)+1}</span>`;
    else if (t.orchId) lbl=`<span class="qlbl qlbl-orch">${t.orchId}</span>`;
    else if (t.chainId) lbl=`<span class="qlbl qlbl-chain">⛓</span>`;
    return `<div class="qitem"><span class="qid">${t.id}</span>${lbl}<span class="qtxt">${esc(t.text)}</span><span class="badge b-${t.status}">${t.status}</span></div>`;
  }).join('');
}
function renderChains() {
  const el=document.getElementById('chainsList'); if (!el) return;
  el.innerHTML=activeChains.filter(c=>c.status!=='done').map(c=>`
    <div class="chcard">
      <span style="color:var(--pur);font-weight:700;font-size:10px;">⛓ ${c.id}</span>
      <div class="chprog">
        ${c.steps.map((s,i)=>`<span class="chstep ${i<c.stepIdx?'done':i===c.stepIdx?'active':''}">${i+1}.${esc(String(s))}</span>${i<c.steps.length-1?'<span style="color:var(--dim)">→</span>':''}`).join('')}
      </div>
    </div>`).join('');
}

// ══ PIPELINE MODE ════════════════════════════════════════════════
function renderPipeCanvas() {
  const canvas=document.getElementById('pipeCanvas');
  if (!pipeSteps.length) { canvas.innerHTML='<div class="empty" style="padding:28px 14px;">Нажми «＋ Шаг» чтобы начать</div>'; updatePipeHint(); return; }
  let html='';
  pipeSteps.forEach((step,idx)=>{
    if (idx>0) html+=`<div class="ps-arrow"><div class="ps-arrow-line"></div><div class="ps-arrow-tip">▼</div></div>`;
    const isArch=step.isArch;
    const chips=step.agents.map(a=>`
      <div class="ps-achip ${isArch?'arch':''}">
        <div class="ps-adot" style="background:${platformColor(a.platform)};"></div>
        <span class="ps-aname">${esc(a.name)}</span>
        <button class="ps-arm" data-action="rmPipeAgent" data-stepid="${step.id}" data-tabid="${a.tabId}">✕</button>
      </div>`).join('');
    const avail=agents.filter(a=>!step.agents.find(sa=>sa.tabId===a.tabId));
    const opts=avail.length ? avail.map(a=>`<option value="${a.tabId}">${emoji(a.platform)} ${esc(a.customName||a.name)}</option>`).join('') : `<option disabled>Все добавлены</option>`;
    html+=`
      <div class="ps-row">
        <div class="ps-num ${isArch?'arch':''}">${idx+1}</div>
        <div class="ps-block ${isArch?'arch-block':''}">
          <div class="ps-row-top">
            <span class="ps-lbl ${isArch?'arch':''}">${isArch?'👑 Архитектор':step.agents.length>1?`⚡ ${step.agents.length} паралл.`:'→ Шаг'}</span>
            <button class="ps-delbtn" data-action="delPipeStep" data-stepid="${step.id}">✕ удалить</button>
          </div>
          <div class="ps-agents">${chips||'<span style="color:var(--dim);font-size:10px;">Добавь агента ↓</span>'}</div>
          <div class="ps-add">
            <select class="ps-asel" id="sel-${step.id}" data-action="addPipeAgentSelect" data-stepid="${step.id}">
              <option value="">— выбери агента —</option>
              ${opts}
            </select>
          </div>
          <div class="ps-role-row">
            <select class="ps-role-sel ${step.instruction?'active':''}" data-action="setPipeRole" data-stepid="${step.id}" title="Выбрать должность для шага">
              <option value="">— выбрать должность —</option>
            </select>
          </div>
          <textarea class="ps-instr" placeholder="${isArch?'Инструкция архитектору...':'Инструкция для шага (или выбери должность выше)...'}" data-action="setPipeInstr" data-stepid="${step.id}">${esc(step.instruction)}</textarea>
        </div>
      </div>`;
  });
  canvas.innerHTML=html; updatePipeHint();
  setTimeout(fillRoleSelects, 0);
}

function updatePipeHint() {
  const hint=document.getElementById('pipeHint');
  const btn=document.getElementById('startPipeBtn');
  if (!pipeSteps.length) { hint.textContent='Добавь шаги и агентов'; btn.disabled=true; return; }
  const hasAgents=pipeSteps.some(s=>s.agents.length>0);
  if (!hasAgents) { hint.textContent='Добавь агентов хотя бы в 1 шаг'; btn.disabled=true; return; }
  hint.textContent=`${pipeSteps.length} шагов · ${pipeSteps.reduce((s,st)=>s+st.agents.length,0)} агентов`;
  btn.disabled=false;
}
function addPipeStep(isArch) { pipeSteps.push({id:nextStepId++,agents:[],instruction:'',isArch:!!isArch}); renderPipeCanvas(); savePipeConfig(); }
function delPipeStep(id) { pipeSteps=pipeSteps.filter(s=>s.id!==id); renderPipeCanvas(); savePipeConfig(); }
function addPipeAgent(stepId) {
  const step=pipeSteps.find(s=>s.id===stepId); if (!step) return;
  const sel=document.getElementById('sel-'+stepId); if (!sel||!sel.value) return;
  const tabId=parseInt(sel.value);
  const agent=agents.find(a=>a.tabId===tabId); if (!agent) return;
  if (step.isArch) step.agents=[];
  if (!step.agents.find(a=>a.tabId===tabId)) step.agents.push({tabId,name:agent.customName||agent.name,platform:agent.platform});
  renderPipeCanvas();
  savePipeConfig();
}
function rmPipeAgent(stepId,tabId) { const s=pipeSteps.find(s=>s.id===stepId); if(s) s.agents=s.agents.filter(a=>a.tabId!==tabId); renderPipeCanvas(); savePipeConfig(); }
function setPipeInstr(stepId,value) { const s=pipeSteps.find(s=>s.id===stepId); if(s) s.instruction=value; }
function clearPipe() { pipeSteps=[]; nextStepId=1; document.getElementById('pipeInitText').value=''; renderPipeCanvas(); savePipeConfig(); }
function startPipeline() {
  const initText=document.getElementById('pipeInitText').value.trim();
  if (!initText) { alert('Введи начальную задачу вверху пайплайна'); return; }
  const valid=pipeSteps.filter(s=>s.agents.length>0);
  if (!valid.length) { alert('Добавь агентов хотя бы в один шаг (выбери из dropdown и нажми + агент)'); return; }
  const archIdx=valid.findIndex(s=>s.isArch);
  const steps=valid.map(s=>({agentTabIds:s.agents.map(a=>a.tabId),instruction:s.instruction,isArch:s.isArch,getsAllHistory:s.isArch}));
  chrome.runtime.sendMessage({type:'START_PIPELINE',steps,initialText:initText,lastStepIsOrch:archIdx>=0&&archIdx===valid.length-1}, r => {
    if (chrome.runtime.lastError) { alert('Ошибка: ' + chrome.runtime.lastError.message); return; }
    if (r?.pipeId) {
      const lp=document.getElementById('pipeLivePanel');
      if (lp) lp.style.display='';
      renderPipeSessions(); switchTab('results');
    } else { alert('Не удалось запустить пайплайн. Попробуй перезагрузить расширение.'); }
  });
}
function cancelPipeline(pipeId) { chrome.runtime.sendMessage({type:'CANCEL_PIPELINE',pipeId}); }
function renderPipeSessions() {
  const el=document.getElementById('pipeSessionsList'); if (!el||!pipelines.length) { if(el)el.innerHTML=''; return; }
  document.getElementById('pipeLivePanel').style.display='';
  el.innerHTML=pipelines.slice().reverse().map(p=>{
    const stlbl={running:'⏳',done:'🎯',cancelled:'⛔'}[p.status]||p.status;
    const chips=p.stepNames.map((n,si)=>{
      const isDone=si<p.currentStep||p.status==='done';
      const isCurr=si===p.currentStep&&p.status==='running';
      return `<span class="pchip ${isDone?'done':isCurr?'active':'wait'}">${isDone?'✓':isCurr?'⏳':'○'} ${esc(n)}</span>${si<p.totalSteps-1?'<span class="pchip-arr">→</span>':''}`;
    }).join('');
    const logs=(pipeLogs[p.id]||[]).slice(-3).map(l=>`<div class="plog-line">${esc(l)}</div>`).join('');
    return `<div class="psess">
      <div class="psess-hdr">
        <span class="psess-id">${p.id}</span>
        <span class="psess-st">${stlbl} ${p.status==='running'?`шаг ${p.currentStep+1}/${p.totalSteps}`:''}</span>
        ${p.status==='running'?`<button class="btn btn-cancel" style="padding:1px 6px;font-size:9px;" data-action="cancelPipeline" data-pipeid="${p.id}">⛔</button>`:''}
        <span class="psess-t">${new Date(p.created).toLocaleTimeString('ru-RU')}</span>
      </div>
      <div class="pschips">${chips}</div>
      ${logs?`<div>${logs}</div>`:''}
    </div>`;
  }).join('');
}

// ══ ORCHESTRATION MODE ════════════════════════════════════════════
function startOrchestration() {
  const question=document.getElementById('orchQuestion').value.trim(); if (!question){alert('Введи задачу');return;}
  const oa=agents.find(a=>a.isOrchestrator);
  const workers=agents.filter(a=>!a.isOrchestrator&&a.status==='idle');
  if (!oa){alert('Назначь главного (👑)');return;}
  if (!workers.length){alert('Нет свободных исполнителей');return;}
  chrome.runtime.sendMessage({type:'START_ORCHESTRATION',orchestratorTabId:oa.tabId,workerTabIds:workers.map(a=>a.tabId),question,workerInstruction:document.getElementById('orchWorkerInstr').value.trim()});
}
function cancelOrch(orchId) { chrome.runtime.sendMessage({type:'CANCEL_ORCHESTRATION',orchId}); }
function renderOrch() {
  const el=document.getElementById('orchList'); if (!el) return;
  if (!orchestrations.length) { el.innerHTML=''; return; }
  el.innerHTML=orchestrations.slice().reverse().map(o=>{
    const logs=(orchLogs[o.id]||[]).map(l=>`<div class="olog">${esc(l)}</div>`).join('');
    const s={collecting:'⏳ Сбор',synthesizing:'🧠 Синтез...',done:'🎯 Готово',cancelled:'⛔ Отменено'}[o.status]||o.status;
    const prog=o.status==='collecting'?`${o.totalWorkers-o.pendingCount}/${o.totalWorkers}`:o.totalWorkers;
    const canCancel=o.status==='collecting'||o.status==='synthesizing';
    return `<div class="osess ${o.status}">
      <div class="osess-hdr">
        <span class="osess-id">${o.id}</span>
        <span class="osess-st">${s} (${prog})</span>
        ${canCancel?`<button class="btn btn-cancel" style="padding:1px 6px;font-size:9px;" data-action="cancelOrch" data-oid="${o.id}">⛔</button>`:''}
        <span class="osess-t">${new Date(o.created).toLocaleTimeString('ru-RU')}</span>
      </div>
      <div class="osess-q">${esc(o.question)}</div>
      ${logs?`<div class="osess-logs">${logs}</div>`:''}
      ${o.finalAnswer?`<div class="osess-final"><div class="osess-final-lbl">🎯 Финал:</div><div class="osess-final-txt">${esc(o.finalAnswer.slice(0,220))}${o.finalAnswer.length>220?'…':''}</div><button class="cpbtn" data-action="copyOrchFinal" data-oid="${o.id}" style="margin-top:3px;">📋</button></div>`:''}
    </div>`;
  }).join('');
}

// ══ RESULTS ═══════════════════════════════════════════════════════
function renderResults() {
  const el=document.getElementById('resultsList');
  const cnt=document.getElementById('resCount');
  if (cnt) cnt.textContent=results.length ? `${results.length} результатов` : '';
  if (!results.length) { el.innerHTML='<div class="empty">Результаты появятся здесь</div>'; return; }
  el.innerHTML=results.map((r,i)=>{
    const typeClass = r.isSynthesis ? 'type-synthesis' : r.orchId ? 'type-orch' : r.pipeId ? 'type-pipe' : r.loopId ? 'type-loop' : 'type-normal';
    let tags = '';
    if (r.isSynthesis) tags += `<span class="r-tag-pill tag-synth">🧠 Синтез</span>`;
    if (r.orchId) tags += `<span class="r-tag-pill tag-orch">${r.orchId}</span>`;
    if (r.pipeId) tags += `<span class="r-tag-pill tag-pipe">${r.pipeId}${r.pipeStep!==undefined?' с'+(r.pipeStep+1):''}</span>`;
    if (r.loopId) tags += `<span class="r-tag-pill tag-loop">${r.loopId} р${r.loopRound||''}</span>`;
    return `
    <div class="rcard-new ${typeClass}" data-ridx="${i}">
      <div class="rhdr-new">
        <span class="r-emoji">${r.isSynthesis?'🎯':emoji(r.platform)}</span>
        <span class="r-agent-name">${esc(r.agentName||r.platform||'Агент')}</span>
        <span class="r-tags">${tags}</span>
        <span class="rts-new" style="margin-left:auto;">${new Date(r.ts).toLocaleTimeString('ru-RU')}</span>
      </div>
      <div class="rtxt-new" id="rtxt-${i}">${esc(r.text||'')}</div>
      <div class="r-footer">
        <button class="cpbtn" data-action="toggleExpand" data-idx="${i}">⤢ развернуть</button>
        <button class="cpbtn" data-action="copyResult" data-idx="${i}">📋</button>
      </div>
    </div>`;
  }).join('');
}
// ══ MESSAGE LOG ════════════════════════════════════════════════════
function renderMsgLog() {
  const el = document.getElementById('msgLogList');
  if (!el) return;
  if (!msgLog.length) { el.innerHTML='<div class="empty">Лог сообщений появится здесь</div>'; return; }
  // Group by taskId
  const groups = {};
  msgLog.forEach(m => {
    const key = m.taskId || 'unknown';
    if (!groups[key]) groups[key] = { taskId: key, sent: null, received: null, meta: m };
    if (m.direction === 'sent') groups[key].sent = m;
    if (m.direction === 'received') groups[key].received = m;
    if (!groups[key].meta.loopId && m.loopId) groups[key].meta = m;
    if (!groups[key].meta.pipeId && m.pipeId) groups[key].meta = m;
    if (!groups[key].meta.orchId && m.orchId) groups[key].meta = m;
  });
  const sorted = Object.values(groups).sort((a, b) => {
    const ta = a.sent?.ts || a.received?.ts || 0;
    const tb = b.sent?.ts || b.received?.ts || 0;
    return tb - ta;
  });
  el.innerHTML = sorted.map(g => {
    const m = g.meta;
    let tags = '';
    if (m.loopId) tags += `<span class="rtag" style="background:rgba(155,109,255,.12);color:var(--pur);">${m.loopId}${m.loopRound?' р'+m.loopRound:''}</span>`;
    if (m.pipeId) tags += `<span class="rtag rtag-pipe">${m.pipeId}${m.pipeStep!==undefined?' с'+(m.pipeStep+1):''}</span>`;
    if (m.orchId) tags += `<span class="rtag rtag-orch">${m.orchId}</span>`;
    const sentBlock = g.sent
      ? `<div class="msg-sent"><div class="msg-dir sent">▶ Отправлено → ${esc(g.sent.agentName||'?')}</div><div class="msg-body">${esc((g.sent.text||'').slice(0,500))}${(g.sent.text||'').length>500?'…':''}</div></div>`
      : '';
    const recvBlock = g.received
      ? `<div class="msg-recv"><div class="msg-dir recv">◀ Получено от ${esc(g.received.agentName||'?')}</div><div class="msg-body">${esc((g.received.text||'').slice(0,500))}${(g.received.text||'').length>500?'…':''}</div></div>`
      : (g.sent ? '<div class="msg-wait">⏳ Ожидание ответа...</div>' : '');
    return `<div class="mlog-card">
      <div class="mlog-hdr">
        <span class="mlog-tid">${esc(g.taskId)}</span>
        <span class="mlog-tags">${tags}</span>
        <span style="margin-left:auto;">${g.sent ? new Date(g.sent.ts).toLocaleTimeString('ru-RU') : ''}</span>
      </div>
      ${sentBlock}${recvBlock}
    </div>`;
  }).join('');
}

function switchResultView(view) {
  currentResultView = view;
  document.querySelectorAll('.res-vtab').forEach(t => t.classList.toggle('on', t.dataset.view === view));
  document.getElementById('resultsList').style.display = view === 'results' ? '' : 'none';
  document.getElementById('msgLogList').style.display = view === 'msglog' ? '' : 'none';
  document.getElementById('clearResultsBtn').style.display = view === 'results' ? '' : 'none';
  document.getElementById('clearLogBtn').style.display = view === 'msglog' ? '' : 'none';
  const fb = document.getElementById('finalBlock');
  if (fb) fb.style.display = (view === 'results' && fb.classList.contains('show')) ? 'flex' : 'none';
  const ofp = document.getElementById('orchFlowPanel');
  if (ofp) ofp.style.display = view === 'results' ? '' : 'none';
}

function showFinal(text, name, orchId) {
  const el=document.getElementById('finalBlock');
  el.classList.remove('shimmer');
  el.classList.add('show');
  document.getElementById('finalName').textContent=`🎯 ${name}`;
  document.getElementById('finalText').textContent=text;
  // Show sources for orchestrations
  const srcEl=document.getElementById('finalSources');
  const srcList=document.getElementById('finalSourcesList');
  if (orchId && srcEl && srcList) {
    const o = orchestrations.find(o=>o.id===orchId);
    if (o && o.workerNames && o.workerNames.length) {
      srcList.innerHTML = o.workerNames.map(w =>
        `<div style="font-size:10px;color:var(--dim);margin:1px 0;">${emoji(w.platform)} ${esc(w.name)} ${w.done?'✅':'⏳'}</div>`
      ).join('');
      srcEl.style.display = '';
    }
  } else if (srcEl) { srcEl.style.display='none'; }
  switchTab('results');
  // Shimmer animation after a tick
  requestAnimationFrame(()=>{ el.classList.add('shimmer'); });
}

// ══ AGENTIC LOOP ═════════════════════════════════════════════════
function startLoop() {
  const goal = document.getElementById('loopGoal').value.trim();
  if (!goal) { alert('Введи цель'); return; }
  const maxRounds = parseInt(document.getElementById('loopMaxRounds').value) || 8;
  const available = agents.filter(a => a.status === 'idle' || a.status === 'busy');
  if (available.length < 2) { alert('Нужно минимум 2 агента (1 архитектор + 1 исполнитель)'); return; }

  // Архитектор — агент с isOrchestrator, или выбранный в селекте
  const selEl = document.getElementById('loopArchitect');
  let architectTabId = selEl ? parseInt(selEl.value) : null;
  if (!architectTabId || !agents.find(a => a.tabId === architectTabId)) {
    const orch = available.find(a => a.isOrchestrator);
    architectTabId = orch ? orch.tabId : available[0].tabId;
  }
  const workers = available.filter(a => a.tabId !== architectTabId);
  if (!workers.length) { alert('Нужен хотя бы 1 исполнитель помимо архитектора'); return; }

  chrome.runtime.sendMessage({
    type: 'START_LOOP',
    architectTabId,
    workerTabIds: workers.map(a => a.tabId),
    goal, maxRounds
  }, r => {
    if (r?.loopId) { renderLoops(); switchTab('results'); }
  });
}

function cancelLoop(loopId) { chrome.runtime.sendMessage({type:'CANCEL_LOOP',loopId}); }

function renderLoops() {
  const el = document.getElementById('loopsList'); if (!el) return;
  if (!loops.length) { el.innerHTML=''; return; }
  el.innerHTML = loops.slice().reverse().map(l => {
    const stIcon = {running:'⏳',done:'🎯',cancelled:'⛔'}[l.status]||l.status;
    const logs = (loopLogs[l.id]||[]).slice(-5).map(t=>`<div class="plog-line">${esc(t)}</div>`).join('');
    const canCancel = l.status==='running';
    return `<div class="psess" style="border-left:3px solid ${l.status==='done'?'var(--grn)':l.status==='cancelled'?'var(--mut)':'var(--pur)'};">
      <div class="psess-hdr">
        <span class="psess-id" style="color:var(--pur);">${l.id}</span>
        <span class="psess-st">${stIcon} Раунд ${l.round}/${l.maxRounds}</span>
        ${canCancel?`<button class="btn btn-cancel" style="padding:1px 6px;font-size:9px;" data-action="cancelLoop" data-loopid="${l.id}">⛔</button>`:''}
        <span class="psess-t">${new Date(l.created).toLocaleTimeString('ru-RU')}</span>
      </div>
      <div style="font-size:10px;color:var(--txt);margin-bottom:3px;opacity:.8;">${esc(l.goal)}</div>
      <div style="font-size:9px;color:var(--dim);">👑 ${esc(l.architectName)} → [${l.workerNames.map(esc).join(', ')}]</div>
      ${logs?`<div style="margin-top:3px;">${logs}</div>`:''}
      ${l.finalAnswer?`<div class="osess-final" style="margin-top:4px;"><div class="osess-final-lbl">🎯 Итог:</div><div class="osess-final-txt">${esc(l.finalAnswer.slice(0,200))}${l.finalAnswer.length>200?'…':''}</div></div>`:''}
    </div>`;
  }).join('');
}

// ══ ROLES LIBRARY ════════════════════════════════════════════════
function getRoles() { return window.rolesLib || []; }

function fillRoleSelects() {
  const roles = getRoles();
  const catLabels = {orchestration:'🧠 Оркестрация', analysis:'📊 Анализ', content:'✍️ Контент', technical:'🔧 Техника', planning:'🎯 Планирование'};

  function buildGroupedOpts(placeholder) {
    const grouped = {};
    roles.forEach(r => { const c = r.category||'other'; (grouped[c]=grouped[c]||[]).push(r); });
    let html = `<option value="">${placeholder}</option>`;
    for (const [cat, label] of Object.entries(catLabels)) {
      const group = grouped[cat];
      if (!group?.length) continue;
      html += `<optgroup label="${label}">`;
      group.forEach(r => { html += `<option value="${esc(r.id)}">${esc(r.name)}</option>`; });
      html += `</optgroup>`;
    }
    if (grouped.other?.length) {
      html += `<optgroup label="Другие">`;
      grouped.other.forEach(r => { html += `<option value="${esc(r.id)}">${esc(r.name)}</option>`; });
      html += `</optgroup>`;
    }
    return html;
  }

  document.querySelectorAll('.role-sel[data-field="role-preset"]').forEach(sel => {
    const tabId = parseInt(sel.dataset.tabid);
    const a = agents.find(a=>a.tabId===tabId);
    sel.innerHTML = buildGroupedOpts('— должность —');
    if (a?.rolePreset) sel.value = a.rolePreset;
  });

  document.querySelectorAll('.ps-role-sel').forEach(sel => {
    const stepId = parseInt(sel.dataset.stepid);
    const step = pipeSteps.find(s=>s.id===stepId);
    sel.innerHTML = buildGroupedOpts('— выбрать должность —');
    if (step?.rolePreset) { sel.value = step.rolePreset; sel.classList.add('active'); }
  });
}

function applyRolePreset(tabId, roleId) {
  const role = getRoles().find(r=>r.id===roleId);
  const a = agents.find(a=>a.tabId===tabId);
  const ta = document.querySelector(`.rinput[data-field="role"][data-tabid="${tabId}"]`);
  const preview = document.querySelector(`.role-preview[data-tabid="${tabId}"]`);

  if (role) {
    if (ta) { ta.classList.remove('v'); ta.value = role.prompt; }
    if (preview) { preview.textContent = role.name; preview.classList.add('v'); }
    if (a) { a.rolePreset = roleId; a.role = role.prompt; }
    chrome.runtime.sendMessage({type:'SET_AGENT', tabId, role: role.prompt, roleName: role.name});
  } else {
    // Сброс (выбрали "— должность —")
    if (ta) ta.classList.add('v');
    if (preview) { preview.textContent = ''; preview.classList.remove('v'); }
    if (a) { a.rolePreset = ''; }
    chrome.runtime.sendMessage({type:'SET_AGENT', tabId, role: a?.role||'', roleName: ''});
  }
}

function applyPipeRolePreset(stepId, roleId) {
  const role = getRoles().find(r=>r.id===roleId);
  const step = pipeSteps.find(s=>s.id===stepId);
  if (!step) return;
  step.rolePreset = roleId;
  if (role) {
    step.instruction = role.prompt;
    // Обновляем textarea
    const ta = document.querySelector(`.ps-instr[data-stepid="${stepId}"]`);
    if (ta) { ta.value = role.prompt; ta.style.maxHeight='80px'; }
    const sel = document.querySelector(`.ps-role-sel[data-stepid="${stepId}"]`);
    if (sel) sel.classList.add('active');
  }
  savePipeConfig();
}

// ── Модалка редактора должностей ──────────────────────────────────
function openRolesModal() {
  loadRoles(() => {
    renderRolesModal();
    document.getElementById('rolesModal').classList.add('on');
  });
}
function closeRolesModal() {
  document.getElementById('rolesModal').classList.remove('on');
  // Обновляем все селекты
  fillRoleSelects();
}

function renderRolesModal() {
  const roles = getRoles();
  const el = document.getElementById('rolesList');
  const searchVal = (document.getElementById('rolesSearch')?.value || '').toLowerCase().trim();
  const filtered = searchVal
    ? roles.filter(r => r.name.toLowerCase().includes(searchVal) || r.prompt.toLowerCase().includes(searchVal))
    : roles;
  el.innerHTML = filtered.map((r) => {
    const i = roles.indexOf(r);
    return `
    <div class="role-item" data-roleid="${r.id}">
      <div class="role-item-hdr">
        <input class="role-item-name" value="${esc(r.name)}" data-ri="${i}" data-field="rname" placeholder="Название должности">
        ${r.isSmartArchitect ? `<span style="padding:1px 7px;border-radius:3px;font-size:9px;background:rgba(155,109,255,.15);color:#9b6dff;border:1px solid rgba(155,109,255,.35);white-space:nowrap;flex-shrink:0;">🧠 Архитектор</span>` : ''}
        <button class="role-del" data-action="delRole" data-ri="${i}">✕</button>
      </div>
      <textarea class="role-item-prompt" data-ri="${i}" data-field="rprompt" placeholder="Промт поведения...">${esc(r.prompt)}</textarea>
    </div>`;
  }).join('');
}

function addNewRole() {
  const roles = getRoles();
  roles.push({ id: 'custom_'+Date.now(), name: '🆕 Новая должность', prompt: '' });
  window.rolesLib = roles;
  saveRoles(roles);
  renderRolesModal();
}

function delRole(ri) {
  const roles = getRoles();
  roles.splice(ri, 1);
  window.rolesLib = roles;
  saveRoles(roles);
  renderRolesModal();
}

function updateRoleField(ri, field, value) {
  const roles = getRoles();
  if (!roles[ri]) return;
  if (field === 'rname') roles[ri].name = value;
  if (field === 'rprompt') roles[ri].prompt = value;
  window.rolesLib = roles;
  saveRoles(roles);
}

// ══ STATS ═════════════════════════════════════════════════════════
function updateStats() {
  const t=agents.length, f=agents.filter(a=>a.status==='idle').length, b=agents.filter(a=>a.status==='busy').length;
  document.getElementById('statsBar').textContent=`${t} агентов`;
  const sf=document.getElementById('sb-free'), sb=document.getElementById('sb-busy'), sq=document.getElementById('sb-queue');
  if(sf) sf.textContent=`${f} своб`;
  if(sb) sb.textContent=`${b} занято`;
  if(sq) sq.textContent=`очередь: ${document.querySelectorAll('.b-pending,.b-running').length}`;
}

// ══ MISC ══════════════════════════════════════════════════════════
function retryPending()    { chrome.runtime.sendMessage({type:'RETRY_PENDING'}); }
function focusTab(tabId)   { chrome.runtime.sendMessage({type:'FOCUS_TAB',tabId}); }
function closeAgent(tabId) { if(confirm('Закрыть вкладку?')) chrome.runtime.sendMessage({type:'CLOSE_AGENT',tabId}); }
function clearQueue()      { chrome.runtime.sendMessage({type:'CLEAR_QUEUE'}); }
function clearResults()    { chrome.runtime.sendMessage({type:'CLEAR_RESULTS'}); const fb=document.getElementById('finalBlock'); fb.classList.remove('show'); fb.classList.remove('shimmer'); }
function copyResult(i)     { navigator.clipboard.writeText(results[i]?.text||''); }
function copyOrchFinal(oid){ const o=orchestrations.find(o=>o.id===oid); if(o?.finalAnswer) navigator.clipboard.writeText(o.finalAnswer); }
function openTab(url)      { chrome.runtime.sendMessage({type:'OPEN_TAB',url}); }
function openCustomUrl()   { const u=document.getElementById('customUrl').value.trim(); if(u) chrome.runtime.sendMessage({type:'OPEN_TAB',url:u}); }

// ── Chain modal ───────────────────────────────────────────────────
let chainN=0;
function openChainModal() {
  chainN=0; document.getElementById('chainSteps').innerHTML='';
  document.getElementById('chainInitText').value=document.getElementById('taskText').value||'';
  addChainStep(); addChainStep();
  document.getElementById('chainModal').classList.add('on');
}
function closeChainModal() { document.getElementById('chainModal').classList.remove('on'); }
function addChainStep() {
  chainN++;
  const opts=agents.map(a=>`<option value="${a.tabId}">${emoji(a.platform)} ${esc(a.customName||a.name)}</option>`).join('');
  const d=document.createElement('div'); d.className='cstep'; d.dataset.step=chainN;
  d.innerHTML=`<span class="cstep-num">${chainN}.</span><select class="cstep-agent">${opts}</select><textarea class="cstep-prefix" placeholder="Инструкция"></textarea><button class="cstep-rm" data-action="removeChainStep" data-step="${chainN}">✕</button>`;
  document.getElementById('chainSteps').appendChild(d);
}
function removeChainStep(n) { const e=document.querySelector(`.cstep[data-step="${n}"]`); if(e)e.remove(); }
function startChain() {
  const init=document.getElementById('chainInitText').value.trim(); if(!init)return;
  const steps=[],prefixes=[];
  document.querySelectorAll('.cstep').forEach(s=>{steps.push(parseInt(s.querySelector('.cstep-agent').value));prefixes.push(s.querySelector('.cstep-prefix').value.trim());});
  if(!steps.length)return;
  chrome.runtime.sendMessage({type:'START_CHAIN',text:init,steps,prefixes});
  closeChainModal();
}

// ── Events ────────────────────────────────────────────────────────
document.addEventListener('click', e => {
  const el=e.target.closest('[data-action]'); if(!el) return;
  const act=el.dataset.action;
  const tabId=el.dataset.tabid?parseInt(el.dataset.tabid):null;
  const stepId=el.dataset.stepid?parseInt(el.dataset.stepid):null;

  if(act==='launchAll')      launchAll();
  if(act==='openTab')        openTab(el.dataset.url);
  if(act==='openCustomUrl')  openCustomUrl();
  if(act==='sendTask')       sendTask();
  if(act==='retryPending')   retryPending();
  if(act==='clearQueue')     clearQueue();
  if(act==='clearResults')   clearResults();
  if(act==='clearLog')       { chrome.runtime.sendMessage({type:'CLEAR_LOG'}); }
  if(act==='copyFinal')      navigator.clipboard.writeText(document.getElementById('finalText').textContent);
  if(act==='closeFinal')     { const fb=document.getElementById('finalBlock'); fb.classList.remove('show'); fb.classList.remove('shimmer'); }
  if(act==='startOrch')      startOrchestration();
  if(act==='cancelOrch')     cancelOrch(el.dataset.oid);
  if(act==='copyOrchFinal')  copyOrchFinal(el.dataset.oid);
  if(act==='startLoop')      startLoop();
  if(act==='cancelLoop')     cancelLoop(el.dataset.loopid);
  if(act==='addPipeStep')    addPipeStep(false);
  if(act==='addArchStep')    addPipeStep(true);
  if(act==='startPipeline')  startPipeline();
  if(act==='clearPipe')      clearPipe();
  if(act==='cancelPipeline') cancelPipeline(el.dataset.pipeid);
  if(act==='openRolesModal') openRolesModal();
  if(act==='closeRolesModal') closeRolesModal();
  if(act==='addNewRole') addNewRole();
  if(act==='delRole') delRole(parseInt(el.dataset.ri));
  if(act==='resetRoles') { if(confirm('Сбросить все должности к стандартным?')) { resetRolesToDefault(); renderRolesModal(); fillRoleSelects(); } }
  if(act==='closeChainModal')closeChainModal();
  if(act==='addChainStep')   addChainStep();
  if(act==='startChain')     startChain();
  if(act==='toggleAOT')      toggleAOT();
  if(act==='toggleFs')       toggleFs();
  if(act==='resetSize')      resetSize();
  if(act==='copyResult'  )   copyResult(parseInt(el.dataset.idx));
  if(act==='toggleExpand') {
    const idx=parseInt(el.dataset.idx);
    const card=el.closest('.rcard-new');
    if (card) {
      const expanded=card.classList.toggle('expanded');
      el.textContent=expanded?'⤡ свернуть':'⤢ развернуть';
    } else {
      // Legacy fallback
      const box=document.getElementById('rtxt-'+idx);
      if (!box) return;
      const expanded=box.style.maxHeight==='none';
      box.style.maxHeight=expanded?'65px':'none';
      box.style.overflow=expanded?'hidden':'auto';
      el.textContent=expanded?'⤢ развернуть':'⤡ свернуть';
    }
  }
  if(act==='removeChainStep')removeChainStep(parseInt(el.dataset.step));
  if(act==='focusTab'  &&tabId) focusTab(tabId);
  if(act==='closeAgent'&&tabId) closeAgent(tabId);
  if(act==='toggleOrch'&&tabId) toggleOrchestrator(tabId);
  if(act==='delPipeStep' &&stepId) delPipeStep(stepId);
  if(act==='addPipeAgent'&&stepId) addPipeAgent(stepId);
  if(act==='rmPipeAgent' &&stepId&&tabId) rmPipeAgent(stepId,tabId);
});

document.querySelectorAll('.tab').forEach(t=>t.addEventListener('click',()=>switchTab(t.dataset.tab)));
document.querySelectorAll('.mtab').forEach(t=>t.addEventListener('click',()=>switchMode(t.dataset.mode)));
document.querySelectorAll('.res-vtab').forEach(t=>t.addEventListener('click',()=>switchResultView(t.dataset.view)));

document.addEventListener('change', e=>{
  // Plaintext mode toggle
  if (e.target.id === 'plaintextToggle') {
    plaintextMode = e.target.checked;
    document.getElementById('plaintextChk').classList.toggle('on', plaintextMode);
    chrome.runtime.sendMessage({type:'SET_PLAINTEXT_MODE', enabled: plaintextMode});
    return;
  }
  // Auto-add pipeline agent on select
  if (e.target.dataset.action==='addPipeAgentSelect') {
    addPipeAgent(parseInt(e.target.dataset.stepid));
    return;
  }
  // Role preset for agent card
  if (e.target.dataset.field==='role-preset') {
    const tabId=parseInt(e.target.dataset.tabid);
    applyRolePreset(tabId, e.target.value);
    return;
  }
  // Role preset for pipeline step
  if (e.target.dataset.action==='setPipeRole') {
    const stepId=parseInt(e.target.dataset.stepid);
    if (e.target.value) applyPipeRolePreset(stepId, e.target.value);
    return;
  }
  const tabId=e.target.dataset.tabid?parseInt(e.target.dataset.tabid):null; if(!tabId)return;
  const f=e.target.dataset.field;
  if(f==='name') chrome.runtime.sendMessage({type:'SET_AGENT',tabId,customName:e.target.value});
  if(f==='role') chrome.runtime.sendMessage({type:'SET_AGENT',tabId,role:e.target.value});
});

document.addEventListener('input', e=>{
  if(e.target.dataset.action==='setPipeInstr') { setPipeInstr(parseInt(e.target.dataset.stepid),e.target.value); savePipeConfig(); }
  if(e.target.id==='pipeInitText') updatePipeHint();
  // Roles modal live edit
  const ri = e.target.dataset.ri;
  if(ri!==undefined && e.target.dataset.field==='rname') updateRoleField(parseInt(ri),'rname',e.target.value);
  if(ri!==undefined && e.target.dataset.field==='rprompt') updateRoleField(parseInt(ri),'rprompt',e.target.value);
});

document.addEventListener('keydown', e=>{
  if(e.target.id==='customUrl'&&e.key==='Enter') openCustomUrl();
  if(e.target.id==='taskText'&&e.key==='Enter'&&e.ctrlKey) sendTask();
  if(e.key==='Escape'&&isFullscreen) toggleFs();
  if(e.key==='F11'){e.preventDefault();toggleFs();}
});

// ══ ORCH FLOW WIDGET ══════════════════════════════════════════
let _orchFlowTimer = null;
function renderOrchFlow() {
  const panel = document.getElementById('orchFlowPanel');
  if (!panel) return;
  // Show active orchestrations + recently done (within 15 sec)
  const now = Date.now();
  const visible = orchestrations.filter(o =>
    o.status === 'collecting' || o.status === 'synthesizing' ||
    (o.status === 'done' && o._doneAt && (now - o._doneAt) < 15000)
  );
  if (!visible.length) { panel.innerHTML = ''; return; }
  panel.innerHTML = visible.map(o => {
    const workers = o.workerNames || [];
    const totalW = o.totalWorkers || workers.length;
    const doneW = workers.filter(w => w.done).length;
    const phaseLbl = {collecting:`⏳ Сбор ${doneW}/${totalW}`, synthesizing:'🧠 Синтез...', done:'🎯 Готово'}[o.status] || o.status;
    const phaseClass = o.status;
    let pct = 0;
    if (o.status === 'collecting') pct = totalW ? Math.round((doneW / totalW) * 80) : 0;
    else if (o.status === 'synthesizing') pct = 90;
    else if (o.status === 'done') pct = 100;
    const workerChips = workers.map(w => {
      const chipClass = w.done ? 'done' : 'working';
      return `<div class="of-wchip ${chipClass}">
        <span class="of-wchip-emoji">${emoji(w.platform)}</span>
        <span class="of-wchip-name">${esc(w.name)}</span>
        <span class="of-wchip-status">${w.done ? '✅' : '...'}</span>
      </div>`;
    }).join('');
    const orchNodeActive = o.status === 'synthesizing' ? 'active' : '';
    const cardDone = o.status === 'done' ? 'done-reveal' : '';
    return `<div class="of-card ${cardDone}">
      <div class="of-header">
        <span class="of-id">🔄 ${o.id}</span>
        <span class="of-question">${esc(o.question)}</span>
        <span class="of-phase ${phaseClass}">${phaseLbl}</span>
      </div>
      <div class="of-workers">${workerChips}</div>
      <div class="of-connector">
        <div class="of-conn-line"></div>
        <div class="of-conn-arrow">▼</div>
      </div>
      <div class="of-orch-node ${orchNodeActive}">
        <span>${emoji(o.orchestratorPlatform||'')}</span>
        <span class="of-orch-label">👑 ${esc(o.orchestratorName)} ${o.status==='synthesizing'?'· Синтезирует...':o.status==='done'?'· Готово':''}</span>
      </div>
      <div class="of-progress">
        <div class="of-progress-bar" style="width:${pct}%"></div>
      </div>
    </div>`;
  }).join('');
  clearTimeout(_orchFlowTimer);
  if (visible.some(o => o.status === 'done')) {
    _orchFlowTimer = setTimeout(renderOrchFlow, 15000);
  }
}

// ══ LAUNCH ALL ═══════════════════════════════════════════════
function launchAll() {
  const checkboxes = document.querySelectorAll('.launch-chk-input');
  const urls = [];
  checkboxes.forEach(cb => { if (cb.checked) urls.push(cb.dataset.launchUrl); });
  if (!urls.length) { alert('Выбери хотя бы одну модель'); return; }
  chrome.runtime.sendMessage({type:'LAUNCH_ALL', urls});
}

// Persist launch checkboxes
function saveLaunchConfig() {
  const cfg = {};
  document.querySelectorAll('.launch-chk-input').forEach(cb => { cfg[cb.dataset.launchUrl] = cb.checked; });
  chrome.storage.local.set({launch_config: cfg});
}
chrome.storage.local.get('launch_config', r => {
  if (!r.launch_config) return;
  document.querySelectorAll('.launch-chk-input').forEach(cb => {
    const url = cb.dataset.launchUrl;
    if (url in r.launch_config) cb.checked = r.launch_config[url];
  });
});
document.addEventListener('change', e => {
  if (e.target.classList.contains('launch-chk-input')) saveLaunchConfig();
}, true);

// ── Helpers ───────────────────────────────────────────────────────
function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function emoji(p){return{DeepSeek:'🔵',ChatGPT:'🟢',Claude:'🟠',Gemini:'🔷',Grok:'🩵',Copilot:'🔹',Poe:'🟣',Perplexity:'🩵'}[p]||'🤖';}
function platformColor(p){return{DeepSeek:'#4f8ef7',ChatGPT:'#10a37f',Claude:'#d4730a',Gemini:'#4285f4',Grok:'#1da1f2'}[p]||'#3d5266';}
