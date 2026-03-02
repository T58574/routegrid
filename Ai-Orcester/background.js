// background.js v6 — Agentic Loop (no API) + Pipeline + Orchestrator

const agents        = {};
const queue         = [];
const chains        = {};
const orchestrations= {};
const pipelines     = {};
const agentLoops    = {};
const results       = [];
let tid=0, cid=0, oid=0, pid=0, lid=0;

const messageLog   = [];
let mid = 0;
const MAX_LOG = 300;
let plaintextMode = true;
const PLAINTEXT_PREFIX = 'ВАЖНО: Отвечай ТОЛЬКО простым текстом прямо в чат. НЕ создавай артефакты, canvas, документы, code blocks или вложения. Весь ответ должен быть обычным текстом в сообщении.\n\n';

// Защита от зацикливания авторутинга: taskId → Set имён агентов в цепочке
const routeHistory = {};
const MAX_ROUTE_DEPTH = 5;

const pipeLogs = {};
const orchLogs = {};
const loopLogs = {};

// ── Load persisted state ──────────────────────────────────────────
chrome.storage.local.get(['ai_orch_plaintext_mode', 'ai_orch_msglog', 'ai_orch_results'], r => {
  if (r.ai_orch_plaintext_mode !== undefined) plaintextMode = r.ai_orch_plaintext_mode;
  if (Array.isArray(r.ai_orch_msglog)) { messageLog.push(...r.ai_orch_msglog); mid = messageLog.length; }
  if (Array.isArray(r.ai_orch_results)) { results.push(...r.ai_orch_results); }
});

// ══════════════════════════════════════════════════════════════════
// MESSAGE ROUTER
// ══════════════════════════════════════════════════════════════════
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const tabId = sender.tab?.id;

  if (msg.type === 'AGENT_READY') {
    const saved = agents[tabId] || {};
    agents[tabId] = {
      tabId, platform: msg.platform,
      name: saved.customName || (msg.platform + ' #' + tabId),
      customName: saved.customName || '', role: saved.role || '',
      isOrchestrator: saved.isOrchestrator || false,
      status: 'idle', done: saved.done || 0,
      lastResult: saved.lastResult || null, ts: Date.now()
    };
    chrome.storage.local.get('agent_' + tabId, r => {
      const s = r['agent_' + tabId];
      if (s) {
        agents[tabId].customName     = s.customName || '';
        agents[tabId].role           = s.role || '';
        agents[tabId].roleName       = s.roleName || '';
        agents[tabId].name           = s.customName || (msg.platform + ' #' + tabId);
        agents[tabId].isOrchestrator = s.isOrchestrator || false;
      }
      push({ type: 'AGENTS', list: agentList() });
    });
    sendResponse({ ok: true });
  }

  if (msg.type === 'AGENT_STATUS') {
    if (agents[tabId]) { agents[tabId].status = msg.status; agents[tabId].ts = Date.now(); }
    push({ type: 'AGENTS', list: agentList() });
    sendResponse({ ok: true });
  }

  if (msg.type === 'AGENT_RESULT') {
    const a = agents[tabId];
    if (a) { a.status='idle'; a.lastResult=msg.text; a.done++; a.ts=Date.now(); }
    const t = queue.find(t => t.id === msg.taskId);
    if (t) { t.status='done'; t.result=msg.text; }

    const entry = {
      type:'RESULT', tabId, taskId:msg.taskId,
      agentName: a?.customName||a?.name, platform: a?.platform, text: msg.text,
      orchId:t?.orchId, isSynthesis:t?.isSynthesis,
      pipeId:t?.pipeId, pipeStep:t?.pipeStep,
      loopId:t?.loopId, loopRound:t?.loopRound,
      ts: Date.now()
    };
    results.unshift(entry);
    if (results.length > 200) results.length = 200;
    push(entry);
    logMessage('received', msg.taskId, a?.customName||a?.name||'Agent#'+tabId, msg.text, t);
    saveMessageLog();
    saveResults();
    push({ type:'AGENTS', list:agentList() });
    push({ type:'QUEUE',  list:queueList() });

    if      (t?.loopId)                          handleLoopResult(t.loopId, tabId, msg.text, t);
    else if (t?.orchId && !t?.isSynthesis)        collectOrchResult(t.orchId, a?.customName||a?.name||'Agent#'+tabId, msg.text);
    else if (t?.orchId && t?.isSynthesis)         finalizeOrch(t.orchId, a, msg.text);
    else if (t?.pipeId)                           collectPipeResult(t.pipeId, t.pipeStep, a?.customName||a?.name||'Agent#'+tabId, msg.text, tabId);
    else if (t?.chainId)                          advanceChain(msg.taskId, msg.text);

    // ── Авторутинг: парсим последние строки ответа ──────────────
    // Ищем паттерн "Передать: Агент-X" или "Поручить: Агент-X"
    if (!t?.pipeId && !t?.orchId && !t?.loopId && !t?.chainId) {
      autoRoute(msg.text, a?.customName||a?.name, msg.taskId);
    }

    setTimeout(pump, 300);
    sendResponse({ ok: true });
  }

  if (msg.type === 'GET_STATE') {
    sendResponse({ agents:agentList(), queue:queueList(), chains:chainList(),
      orchestrations:orchList(), pipelines:pipeList(), loops:loopList(),
      results, pipeLogs, orchLogs, loopLogs, messageLog, plaintextMode });
  }

  if (msg.type === 'SEND_TASK') {
    const task = { id:'T'+(++tid), text:msg.text, role:msg.role||'', target:msg.target, status:'pending', created:Date.now() };
    queue.push(task);
    push({ type:'QUEUE', list:queueList() });
    pump();
    sendResponse({ ok:true, taskId:task.id });
  }

  // ── Agentic Loop ─────────────────────────────────────────────
  if (msg.type === 'START_LOOP') {
    const loopId = 'L' + (++lid);
    const { architectTabId, workerTabIds, goal, maxRounds } = msg;
    const workerNames = workerTabIds.map(id => ({
      tabId: id,
      name: agents[id]?.customName || agents[id]?.name || ('Agent#'+id),
      platform: agents[id]?.platform || '',
      role: agents[id]?.role || ''
    }));
    agentLoops[loopId] = {
      id:loopId, architectTabId, workerTabIds, workerNames, goal,
      maxRounds: maxRounds||10, round:0, history:[],
      pendingWorkers:{}, status:'running', finalAnswer:null, created:Date.now()
    };
    loopLogs[loopId] = [];
    push({ type:'LOOPS', list:loopList() });
    addLoopLog(loopId, `Запущен. Цель: ${goal.slice(0,60)}...`);
    startLoopRound(loopId);
    sendResponse({ loopId });
  }

  if (msg.type === 'CANCEL_LOOP') {
    const l = agentLoops[msg.loopId];
    if (l) { l.status='cancelled'; push({ type:'LOOPS', list:loopList() }); }
    sendResponse({ ok:true });
  }

  // ── Pipeline ─────────────────────────────────────────────────
  if (msg.type === 'START_PIPELINE') {
    const pipeId = 'P'+(++pid);
    pipelines[pipeId] = { id:pipeId, steps:msg.steps, currentStep:0, history:[],
      stepResults:{}, stepPending:{}, initialText:msg.initialText,
      lastStepIsOrch:msg.lastStepIsOrch, status:'running', created:Date.now() };
    pipeLogs[pipeId] = [];
    push({ type:'PIPELINES', list:pipeList() });
    runPipeStep(pipeId, 0, msg.initialText);
    sendResponse({ pipeId });
  }

  if (msg.type === 'CANCEL_PIPELINE') {
    const p = pipelines[msg.pipeId];
    if (p) { p.status='cancelled'; push({ type:'PIPELINES', list:pipeList() }); }
    sendResponse({ ok:true });
  }

  // ── Orchestration ─────────────────────────────────────────────
  if (msg.type === 'START_ORCHESTRATION') {
    const orchId = 'O'+(++oid);
    const { orchestratorTabId, workerTabIds, question, workerInstruction } = msg;
    orchestrations[orchId] = { id:orchId, orchestratorTabId, workerTabIds, question,
      workerInstruction, workerResults:{}, pendingCount:workerTabIds.length,
      status:'collecting', finalAnswer:null, created:Date.now() };
    orchLogs[orchId] = [];
    push({ type:'ORCHESTRATIONS', list:orchList() });
    for (const wId of workerTabIds) {
      const txt = workerInstruction ? `${workerInstruction}\n\n${question}` : question;
      queue.push({ id:'T'+(++tid), text:txt, role:agents[wId]?.role||'', target:String(wId), status:'pending', created:Date.now(), orchId, isSynthesis:false });
    }
    push({ type:'QUEUE', list:queueList() });
    pump();
    sendResponse({ orchId });
  }

  if (msg.type === 'CANCEL_ORCHESTRATION') {
    const o = orchestrations[msg.orchId];
    if (o) { o.status='cancelled'; push({ type:'ORCHESTRATIONS', list:orchList() }); }
    sendResponse({ ok:true });
  }

  // ── Chain ─────────────────────────────────────────────────────
  if (msg.type === 'START_CHAIN') {
    const chainId = 'C'+(++cid);
    chains[chainId] = { id:chainId, steps:msg.steps, prefixes:msg.prefixes,
      stepIdx:0, initialText:msg.text, status:'running', created:Date.now() };
    runChainStep(chainId, msg.text);
    push({ type:'CHAINS', list:chainList() });
    sendResponse({ chainId });
  }

  // ── Misc ──────────────────────────────────────────────────────
  if (msg.type === 'LAUNCH_ALL') {
    const urls = msg.urls;
    if (Array.isArray(urls) && urls.length) {
      chrome.windows.create({ url: urls, focused: true }, win => {
        sendResponse({ windowId: win?.id });
      });
    } else { sendResponse({ error: 'No URLs' }); }
    return true;
  }
  if (msg.type === 'OPEN_TAB')    { chrome.tabs.create({url:msg.url,active:true},t=>sendResponse({tabId:t.id})); return true; }
  if (msg.type === 'FOCUS_TAB')   { chrome.tabs.get(msg.tabId,t=>{if(t){chrome.tabs.update(msg.tabId,{active:true});chrome.windows.update(t.windowId,{focused:true});}}); sendResponse({ok:true}); }
  if (msg.type === 'SET_AGENT') {
    const a = agents[msg.tabId];
    if (a) {
      if (msg.customName!==undefined){a.customName=msg.customName;a.name=msg.customName||a.platform+' #'+msg.tabId;}
      if (msg.role!==undefined) a.role=msg.role;
      if (msg.roleName!==undefined) a.roleName=msg.roleName;
      if (msg.isOrchestrator!==undefined) a.isOrchestrator=msg.isOrchestrator;
      chrome.storage.local.set({['agent_'+msg.tabId]:{customName:a.customName,role:a.role,roleName:a.roleName||'',isOrchestrator:a.isOrchestrator}});
    }
    push({ type:'AGENTS', list:agentList() });
    sendResponse({ ok:true });
  }
  if (msg.type === 'CLOSE_AGENT')   { chrome.tabs.remove(msg.tabId); sendResponse({ok:true}); }
  if (msg.type === 'CLEAR_QUEUE')   { queue.splice(0); push({type:'QUEUE',list:[]}); sendResponse({ok:true}); }
  if (msg.type === 'CLEAR_RESULTS') { results.length=0; push({type:'RESULTS_CLEARED'}); sendResponse({ok:true}); }
  if (msg.type === 'SET_PLAINTEXT_MODE') { plaintextMode = !!msg.enabled; chrome.storage.local.set({ai_orch_plaintext_mode: plaintextMode}); sendResponse({ok:true}); }
  if (msg.type === 'CLEAR_LOG') { messageLog.length=0; mid=0; chrome.storage.local.remove('ai_orch_msglog'); push({type:'LOG_CLEARED'}); sendResponse({ok:true}); }
  if (msg.type === 'RETRY_PENDING') { queue.filter(t=>t.status==='pending'||t.status==='error').forEach(t=>{t.status='pending';}); pump(); sendResponse({ok:true}); }

  return true;
});

// ══════════════════════════════════════════════════════════════════
// AGENTIC LOOP ENGINE  (Архитект планирует через чат → браузерные агенты делают)
// ══════════════════════════════════════════════════════════════════
function startLoopRound(loopId) {
  const loop = agentLoops[loopId];
  if (!loop || loop.status !== 'running') return;
  loop.round++;
  push({ type:'LOOPS', list:loopList() });

  if (loop.round > loop.maxRounds) {
    loop.status = 'done';
    loop.finalAnswer = `[Достигнут лимит раундов: ${loop.maxRounds}]`;
    push({ type:'LOOPS', list:loopList() });
    push({ type:'LOOP_FINAL', loopId, text: loop.finalAnswer });
    addLoopLog(loopId, `⛔ Лимит раундов`);
    return;
  }

  const archName = agents[loop.architectTabId]?.customName || agents[loop.architectTabId]?.name || 'Архитектор';
  addLoopLog(loopId, `🧠 Раунд ${loop.round}/${loop.maxRounds} — ${archName} планирует...`);

  const systemPrompt = buildArchitectSystemPrompt(loop);
  const userMessage  = buildArchitectUserMessage(loop);
  const fullText = systemPrompt + '\n\n' + userMessage;

  // Отправляем задачу архитектору через чат (как обычную задачу)
  const taskId = 'T' + (++tid);
  loop.pendingArchitectTask = taskId;
  queue.push({
    id: taskId, text: fullText,
    role: '', // промпт уже содержит инструкции
    target: String(loop.architectTabId),
    status: 'pending', created: Date.now(),
    loopId, loopRound: loop.round, isArchitectTurn: true
  });
  push({ type:'QUEUE', list:queueList() });
  pump();
}

function handleArchitectDirective(loopId, rawText) {
  const loop = agentLoops[loopId];
  if (!loop || loop.status !== 'running') return;

  // Парсим JSON из ответа архитектора (ищем первый {...} блок)
  let directive;
  try {
    const jsonMatch = rawText.match(/\{[\s\S]*\}/);
    if (!jsonMatch) throw new Error('JSON не найден в ответе');
    directive = JSON.parse(jsonMatch[0]);
  } catch (e) {
    addLoopLog(loopId, `⚠ Не удалось распарсить ответ архитектора: ${e.message}`);
    addLoopLog(loopId, `↩ Пробую переспросить...`);
    // Переспрашиваем архитектора с просьбой дать чистый JSON
    const retryText = `Твой предыдущий ответ не содержал валидный JSON. Пожалуйста, ответь СТРОГО в формате JSON без лишнего текста:\n\nЕсли нужно продолжить: {"done":false,"thoughts":"анализ","tasks":[{"agent":"имя","instruction":"задача"}]}\nЕсли цель достигнута: {"done":true,"answer":"финальный ответ"}\n\nТвой предыдущий ответ (перефразируй в JSON):\n${rawText.slice(0, 1500)}`;
    const taskId = 'T' + (++tid);
    loop.pendingArchitectTask = taskId;
    loop.retryCount = (loop.retryCount || 0) + 1;
    if (loop.retryCount > 2) {
      addLoopLog(loopId, `❌ Архитектор не отвечает в формате JSON после ${loop.retryCount} попыток`);
      loop.status = 'error';
      loop.finalAnswer = `Архитектор не вернул валидный JSON. Последний ответ:\n${rawText.slice(0, 500)}`;
      push({ type:'LOOPS', list:loopList() });
      push({ type:'LOOP_FINAL', loopId, text: loop.finalAnswer });
      return;
    }
    queue.push({
      id: taskId, text: retryText, role: '',
      target: String(loop.architectTabId),
      status: 'pending', created: Date.now(),
      loopId, loopRound: loop.round, isArchitectTurn: true
    });
    push({ type:'QUEUE', list:queueList() });
    pump();
    return;
  }

  loop.retryCount = 0; // сброс счётчика ретраев

  // Сохраняем решение архитектора в историю
  loop.history.push({ round: loop.round, role: 'architect', text: JSON.stringify(directive) });

  // ── Цель достигнута ──
  if (directive.done === true) {
    loop.status = 'done';
    loop.finalAnswer = directive.answer || 'Готово';
    const archName = agents[loop.architectTabId]?.customName || agents[loop.architectTabId]?.name || 'Архитектор';
    addLoopLog(loopId, `🎯 ${archName} завершил задачу`);
    push({ type:'LOOPS', list:loopList() });
    push({ type:'LOOP_FINAL', loopId, text: loop.finalAnswer });
    return;
  }

  // ── Раздаём задачи агентам ──
  const tasks = directive.tasks || [];
  if (!tasks.length) {
    addLoopLog(loopId, `⚠ Архитектор не дал задач → завершаю`);
    loop.status = 'done';
    loop.finalAnswer = directive.thoughts || 'Нет задач';
    push({ type:'LOOPS', list:loopList() });
    push({ type:'LOOP_FINAL', loopId, text: loop.finalAnswer });
    return;
  }

  if (directive.thoughts) addLoopLog(loopId, `💭 ${directive.thoughts.slice(0,100)}`);

  loop.pendingWorkers = {};

  for (const t of tasks) {
    const target = findAgentByName(t.agent, loop.workerNames);
    if (!target) {
      addLoopLog(loopId, `⚠ Агент "${t.agent}" не найден, пропускаю`);
      continue;
    }
    const taskId = 'T' + (++tid);
    loop.pendingWorkers[taskId] = { tabId: target.tabId, name: target.name };
    queue.push({
      id: taskId, text: t.instruction,
      role: agents[target.tabId]?.role || '',
      target: String(target.tabId),
      status: 'pending', created: Date.now(),
      loopId, loopRound: loop.round, isArchitectTurn: false
    });
    addLoopLog(loopId, `→ [${target.name}]: ${t.instruction.slice(0, 60)}...`);
  }

  if (!Object.keys(loop.pendingWorkers).length) {
    addLoopLog(loopId, `⛔ Ни один агент не найден`);
    loop.status = 'done';
    loop.finalAnswer = directive.thoughts || 'Агенты не найдены';
    push({ type:'LOOPS', list:loopList() });
    push({ type:'LOOP_FINAL', loopId, text: loop.finalAnswer });
    return;
  }

  push({ type:'QUEUE', list:queueList() });
  push({ type:'LOOPS', list:loopList() });
  pump();
}

function handleLoopResult(loopId, tabId, text, task) {
  const loop = agentLoops[loopId];
  if (!loop || loop.status !== 'running') return;

  // ── Ответ от архитектора — парсим как директиву ──
  if (task.isArchitectTurn) {
    delete loop.pendingArchitectTask;
    const archName = agents[tabId]?.customName || agents[tabId]?.name || 'Архитектор';
    addLoopLog(loopId, `📋 ${archName} ответил → разбираю план...`);
    handleArchitectDirective(loopId, text);
    return;
  }

  // ── Ответ от рабочего агента ──
  const agentName = agents[tabId]?.customName || agents[tabId]?.name || ('Agent#'+tabId);
  loop.history.push({ round: loop.round, role: 'worker', agentName, text });
  delete loop.pendingWorkers[task.id];
  addLoopLog(loopId, `✅ [${agentName}] ответил (осталось: ${Object.keys(loop.pendingWorkers).length})`);

  if (Object.keys(loop.pendingWorkers).length === 0) {
    addLoopLog(loopId, `✓ Раунд ${loop.round} завершён → следующий`);
    setTimeout(() => startLoopRound(loopId), 600);
  }
}

// ── Системный промпт для архитектора ──────────────────────────────
function buildArchitectSystemPrompt(loop) {
  const workers = loop.workerNames
    .map(w => `- "${w.name}" (${w.platform}${w.role ? ', роль: '+w.role.split('\n')[0].slice(0,80) : ''})`)
    .join('\n');

  return `Ты — AI-оркестратор. Управляешь командой AI-агентов для достижения цели пользователя.

ДОСТУПНЫЕ АГЕНТЫ:
${workers}

ПРАВИЛА ПЛАНИРОВАНИЯ:
1. Анализируй историю работы и решай что делать дальше
2. Давай агентам КОНКРЕТНЫЕ, САМОДОСТАТОЧНЫЕ инструкции (агент не видит историю разговора)
3. Имя агента в "agent" ТОЧНО совпадает со списком выше
4. Можешь давать задачи нескольким агентам параллельно
5. Если агент дал слабый или неполный ответ — перефразируй задачу или поручи другому
6. Не давай одному агенту одну и ту же задачу дважды подряд

КОГДА ЗАВЕРШАТЬ (done: true):
- Цель пользователя полностью выполнена
- Собрана вся необходимая информация
- Готов финальный ответ для пользователя

КОГДА ПРОДОЛЖАТЬ (done: false):
- Ответы агентов неполные или противоречивые
- Нужна доработка, проверка или синтез результатов
- Цель выполнена лишь частично

ФОРМАТ ОТВЕТА — всегда строгий JSON:

Если нужно продолжить работу:
{"done":false,"thoughts":"краткий анализ ситуации и план","tasks":[{"agent":"имя агента","instruction":"полная самодостаточная инструкция для агента"}]}

Если цель достигнута:
{"done":true,"answer":"развёрнутый финальный ответ пользователю с результатами работы команды"}`;
}

// ── Пользовательское сообщение для архитектора ───────────────────
function buildArchitectUserMessage(loop) {
  const historyText = loop.history.length === 0
    ? '[Первый раунд, история пуста]'
    : loop.history.map(h => {
        if (h.role === 'architect') {
          const d = JSON.parse(h.text);
          return `[Раунд ${h.round}][ПЛАН]: ${d.thoughts || ''}${(d.tasks||[]).map(t=>`\n  → ${t.agent}: ${t.instruction.slice(0,100)}`).join('')}`;
        }
        return `[Раунд ${h.round}][${h.agentName}]: ${h.text.slice(0,600)}${h.text.length>600?'...':''}`;
      }).join('\n\n');

  return `ЦЕЛЬ ПОЛЬЗОВАТЕЛЯ: ${loop.goal}

ИСТОРИЯ РАБОТЫ:
${historyText}

Раунд ${loop.round} из ${loop.maxRounds}. Что делаем дальше?`;
}

function findAgentByName(q, list) {
  if (!q) return null;
  const ql = q.toLowerCase();
  return list.find(w => w.name.toLowerCase() === ql)
      || list.find(w => w.name.toLowerCase().includes(ql) || ql.includes(w.name.toLowerCase()))
      || list.find(w => w.platform.toLowerCase().includes(ql))
      || null;
}

function addLoopLog(loopId, text) {
  if (!loopLogs[loopId]) loopLogs[loopId] = [];
  loopLogs[loopId].push(text);
  push({ type:'LOOP_LOG_LINE', loopId, text });
}

function loopList() {
  return Object.values(agentLoops).map(l => ({
    id: l.id, status: l.status, round: l.round, maxRounds: l.maxRounds,
    goal: l.goal.slice(0, 100),
    architectName: agents[l.architectTabId]?.customName || agents[l.architectTabId]?.name || 'Архитектор',
    workerNames: l.workerNames.map(w => w.name),
    pendingCount: Object.keys(l.pendingWorkers).length,
    finalAnswer: l.finalAnswer, created: l.created
  }));
}


// ══════════════════════════════════════════════════════════════════
// PIPELINE ENGINE
// ══════════════════════════════════════════════════════════════════
function runPipeStep(pipeId, stepIdx, inputText) {
  const pipe = pipelines[pipeId];
  if (!pipe||stepIdx>=pipe.steps.length) { if(pipe){pipe.status='done';push({type:'PIPELINES',list:pipeList()});}return; }
  const step = pipe.steps[stepIdx];
  pipe.currentStep=stepIdx; pipe.stepResults[stepIdx]={}; pipe.stepPending[stepIdx]=step.agentTabIds.length;
  push({type:'PIPELINES',list:pipeList()});
  addPipeLog(pipeId, `Шаг ${stepIdx+1}: ${step.agentTabIds.length} агент(ов)`);
  for (const id of step.agentTabIds) {
    const text = step.instruction ? `${step.instruction}\n\n${inputText}` : inputText;
    queue.push({id:'T'+(++tid),text,role:step.role||agents[id]?.role||'',target:String(id),status:'pending',created:Date.now(),pipeId,pipeStep:stepIdx});
  }
  push({type:'QUEUE',list:queueList()});
  pump();
}

function collectPipeResult(pipeId, stepIdx, agentName, text, tabId) {
  const pipe = pipelines[pipeId];
  if (!pipe||pipe.status!=='running') return;
  pipe.stepResults[stepIdx][agentName]=text;
  pipe.history.push({step:stepIdx,agentName,text,ts:Date.now()});
  pipe.stepPending[stepIdx]--;
  addPipeLog(pipeId, `  ✓ Шаг ${stepIdx+1}: ${agentName}`);
  push({type:'PIPELINES',list:pipeList()});
  if (pipe.stepPending[stepIdx]>0) return;
  const next=stepIdx+1;
  if (next>=pipe.steps.length) {
    pipe.status='done';
    const finalText=pipe.history.map(h=>`[Шаг ${h.step+1} — ${h.agentName}]: ${h.text}`).join('\n\n');
    push({type:'PIPELINES',list:pipeList()});
    push({type:'PIPE_DONE',pipeId,finalText});
    addPipeLog(pipeId,`Пайплайн завершён`);
    return;
  }
  const nextCfg=pipe.steps[next];
  let nextInput;
  if (pipe.lastStepIsOrch&&next===pipe.steps.length-1) { nextInput=buildArchitectPipePrompt(pipe,next); }
  else if (nextCfg.getsAllHistory) { nextInput=buildAllHistoryPrompt(pipe,next); }
  else {
    const r=pipe.stepResults[stepIdx];
    nextInput=Object.keys(r).length===1?Object.values(r)[0]:Object.entries(r).map(([n,t])=>`[${n}]: ${t}`).join('\n\n---\n\n');
  }
  setTimeout(()=>runPipeStep(pipeId,next,nextInput),500);
}

function buildArchitectPipePrompt(pipe,finalStepIdx) {
  const sep='═'.repeat(50);
  const lines=[`Ты — Главный Архитектор. Агенты пайплайна выполнили работу.`,``,`ИСХОДНАЯ ЗАДАЧА:`,pipe.initialText,``,sep];
  pipe.steps.slice(0,finalStepIdx).forEach((s,si)=>{
    const r=pipe.stepResults[si];if(!r)return;
    lines.push(``,`ШАГ ${si+1}:`);
    Object.entries(r).forEach(([n,t])=>lines.push(`  [${n}]:`,`  ${t}`,``));
    lines.push(sep);
  });
  lines.push(``,`Проанализируй работу агентов, составь финальный ответ.`);
  return lines.join('\n');
}

function buildAllHistoryPrompt(pipe,upToStep) {
  const sep='─'.repeat(40);
  const lines=[`КОНТЕКСТ ПРЕДЫДУЩИХ ШАГОВ:`,sep];
  pipe.steps.slice(0,upToStep).forEach((s,si)=>{
    const r=pipe.stepResults[si];if(!r)return;
    lines.push(`ШАГ ${si+1}:`);
    Object.entries(r).forEach(([n,t])=>lines.push(`  [${n}]: ${t}`));
    lines.push(sep);
  });
  return lines.join('\n');
}

function addPipeLog(pipeId,text){if(!pipeLogs[pipeId])pipeLogs[pipeId]=[];pipeLogs[pipeId].push(text);push({type:'PIPE_LOG',pipeId,text});}
function pipeList(){return Object.values(pipelines).map(p=>({id:p.id,status:p.status,currentStep:p.currentStep,totalSteps:p.steps.length,lastStepIsOrch:p.lastStepIsOrch,stepNames:p.steps.map(s=>s.agentTabIds.map(id=>agents[id]?.customName||agents[id]?.name||('A#'+id)).join('+')),stepPending:p.stepPending,history:p.history,created:p.created}));}

// ══════════════════════════════════════════════════════════════════
// ORCHESTRATION ENGINE
// ══════════════════════════════════════════════════════════════════
function collectOrchResult(orchId,agentName,resultText){
  const o=orchestrations[orchId];if(!o||o.status!=='collecting')return;
  o.workerResults[agentName]=resultText;o.pendingCount--;
  addOrchLog(orchId,`✓ ${agentName} (осталось: ${o.pendingCount})`);
  push({type:'ORCHESTRATIONS',list:orchList()});
  if(o.pendingCount<=0){
    o.status='synthesizing';push({type:'ORCHESTRATIONS',list:orchList()});
    const arch=agents[o.orchestratorTabId];
    addOrchLog(orchId,`${arch?.customName||arch?.name} анализирует...`);
    queue.push({id:'T'+(++tid),text:buildSummaryPrompt(o),role:arch?.role||'',target:String(o.orchestratorTabId),status:'pending',created:Date.now(),orchId,isSynthesis:true});
    push({type:'QUEUE',list:queueList()});pump();
  }
}
function finalizeOrch(orchId,agent,text){
  const o=orchestrations[orchId];if(!o)return;
  o.status='done';o.finalAnswer=text;
  addOrchLog(orchId,`Финальный ответ готов`);
  push({type:'ORCHESTRATIONS',list:orchList()});
  push({type:'ORCH_FINAL',orchId,text,orchestratorName:agent?.customName||agent?.name});
}
function buildSummaryPrompt(o){
  const sep='═'.repeat(50);
  const block=Object.entries(o.workerResults).map(([n,t])=>`### ${n}\n${t}`).join('\n\n'+sep+'\n\n');
  return [
    `Ты — главный оркестратор. Синтезируй ответы AI-агентов в единый качественный результат.`,``,
    `ИСХОДНАЯ ЗАДАЧА ПОЛЬЗОВАТЕЛЯ:`,o.question,``,
    sep,`ОТВЕТЫ АГЕНТОВ:`,sep,``,block,``,sep,``,
    `ИНСТРУКЦИЯ ПО СИНТЕЗУ:`,
    `1. Сравни ответы агентов — найди совпадения (высокая уверенность) и расхождения`,
    `2. Выбери лучшие идеи из каждого ответа, не дублируй`,
    `3. Если агенты противоречат друг другу — укажи оба мнения с аргументами`,
    `4. Добавь свой анализ: что упущено, какой ответ сильнее и почему`,``,
    `ФОРМАТ ФИНАЛЬНОГО ОТВЕТА:`,
    `## Результат`,
    `[Объединённый структурированный ответ на задачу]`,``,
    `## Источники решений`,
    `[Кратко: какой агент какой вклад внёс]`,``,
    `## Нерешённые вопросы`,
    `[Что требует дополнительной проработки, если есть]`
  ].join('\n');
}
function addOrchLog(orchId,text){if(!orchLogs[orchId])orchLogs[orchId]=[];orchLogs[orchId].push(text);push({type:'ORCH_LOG',orchId,text});}
function orchList(){return Object.values(orchestrations).map(o=>({id:o.id,status:o.status,pendingCount:o.pendingCount,totalWorkers:o.workerTabIds.length,orchestratorName:agents[o.orchestratorTabId]?.customName||agents[o.orchestratorTabId]?.name||'Оркестратор',orchestratorPlatform:agents[o.orchestratorTabId]?.platform||'',workerNames:o.workerTabIds.map(id=>{const a=agents[id];const name=a?.customName||a?.name||'Agent#'+id;return{name,platform:a?.platform||'',done:!!o.workerResults[name]};}),workerResults:o.workerResults,finalAnswer:o.finalAnswer,question:o.question.slice(0,100),created:o.created}));}

// ══════════════════════════════════════════════════════════════════
// CHAIN ENGINE
// ══════════════════════════════════════════════════════════════════
function runChainStep(chainId,inputText){
  const c=chains[chainId];if(!c||c.stepIdx>=c.steps.length){if(c){c.status='done';push({type:'CHAINS',list:chainList()});}return;}
  const tabId=c.steps[c.stepIdx];const prefix=c.prefixes?.[c.stepIdx]||'';const text=prefix?`${prefix}\n\n${inputText}`:inputText;
  queue.push({id:'T'+(++tid),text,role:agents[tabId]?.role||'',target:String(tabId),status:'pending',created:Date.now(),chainId,chainStep:c.stepIdx});
  push({type:'QUEUE',list:queueList()});push({type:'CHAIN_STEP',chainId,step:c.stepIdx,agentName:agents[tabId]?.name});pump();
}
function advanceChain(taskId,resultText){
  const t=queue.find(t=>t.id===taskId);if(!t?.chainId)return;
  const c=chains[t.chainId];if(!c)return;
  c.stepIdx++;push({type:'CHAINS',list:chainList()});
  if(c.stepIdx<c.steps.length)setTimeout(()=>runChainStep(t.chainId,resultText),500);
  else{c.status='done';push({type:'CHAINS',list:chainList()});}
}
function chainList(){return Object.values(chains).map(c=>({id:c.id,stepIdx:c.stepIdx,total:c.steps.length,steps:c.steps.map(id=>agents[id]?.name||id),status:c.status,created:c.created}));}

// ══════════════════════════════════════════════════════════════════
// DISPATCHER
// ══════════════════════════════════════════════════════════════════
function pump(){
  for(const t of queue.filter(t=>t.status==='pending')){
    if(t.target==='ALL')Object.values(agents).filter(a=>a.status==='idle').forEach(a=>dispatch(a.tabId,t));
    else if(t.target==='ANY'){const f=Object.values(agents).find(a=>a.status==='idle');if(f)dispatch(f.tabId,t);}
    else{const a=agents[parseInt(t.target)];if(a?.status==='idle')dispatch(a.tabId,t);}
  }
}
function dispatch(tabId, task) {
  task.status='running'; task.assignedTo=tabId;
  if (agents[tabId]) agents[tabId].status='busy';

  const role = task.role || agents[tabId]?.role || '';

  // Список активных коллег (все агенты кроме самого получателя)
  const colleagues = Object.values(agents)
    .filter(a => a.tabId !== tabId)
    .map(a => a.customName || a.name);

  // Вставляем список коллег в промт если он есть
  let fullRole = role;
  if (role && colleagues.length > 0) {
    const colleaguesList = colleagues.join(', ');
    if (role.includes('{{коллеги}}')) {
      fullRole = role.replaceAll('{{коллеги}}', colleaguesList);
    } else {
      fullRole = role + `\n\nДоступные коллеги для передачи: ${colleaguesList}.`;
    }
  }

  let text = fullRole ? `[Роль: ${fullRole}]\n\n${task.text}` : task.text;

  // Anti-artifact: plaintext prefix (кроме архитектора в agentic loop)
  if (plaintextMode && !task.isArchitectTurn) {
    text = PLAINTEXT_PREFIX + text;
  }

  // Log sent message
  logMessage('sent', task.id, agents[tabId]?.customName || agents[tabId]?.name || 'Agent#'+tabId, text, task);

  chrome.tabs.sendMessage(tabId, {type:'DO_TASK', taskId:task.id, text}, r => {
    if (chrome.runtime.lastError || !r?.ok) {
      task.status='error'; if(agents[tabId]) agents[tabId].status='error';
      push({type:'AGENTS',list:agentList()}); push({type:'QUEUE',list:queueList()});
      setTimeout(()=>{ if(task.status==='error'){task.status='pending';task.assignedTo=null;if(agents[tabId])agents[tabId].status='idle';pump();} },4000);
    }
  });
  push({type:'AGENTS',list:agentList()}); push({type:'QUEUE',list:queueList()});
}

// ══════════════════════════════════════════════════════════════════
// TAB LIFECYCLE
// ══════════════════════════════════════════════════════════════════
chrome.tabs.onRemoved.addListener(tabId=>{if(agents[tabId]){delete agents[tabId];push({type:'AGENTS',list:agentList()});}});
chrome.tabs.onUpdated.addListener((tabId,ci)=>{
  if(ci.status==='loading'&&agents[tabId]){
    agents[tabId].status='reloading';push({type:'AGENTS',list:agentList()});
    setTimeout(()=>{if(agents[tabId]?.status==='reloading'){delete agents[tabId];push({type:'AGENTS',list:agentList()});}},10000);
  }
});

// ══════════════════════════════════════════════════════════════════
// AUTOROUTING — парсинг последних строк ответа агента
// Агент пишет в конце: "Передать: Агент-X" или "Поручить: Аналитик: задача"
// Ищем по имени агента ИЛИ по названию должности
// ══════════════════════════════════════════════════════════════════
function autoRoute(text, fromAgentName, originTaskId) {
  if (!text) return;
  const lines = text.split('\n').map(l=>l.trim()).filter(Boolean);
  const tail = lines.slice(-7);
  const patterns = [
    // стандартные ключевые слова (с опциональными markdown-символами)
    /^[*_]*(?:передать|поручить|следующий|направить|для|кому|next|to)[*_]*\s*(?:результат|задачу|работу)?\s*:?\s*(.+)/i,
    // стрелки →, ➡, ▸, >, ->, =>
    /^(?:→|➡|▸|►|->|=>)\s*[*_]*(?:поручить|передать)?[*_]*:?\s*(.+)/i,
    // маркированный список с ключевыми словами
    /^[-*]\s+[*_]*(?:передать|поручить)[*_]*\s*:?\s*(.+)/i,
    // "рекомендую/следует/нужно передать/поручить"
    /(?:рекомендую|следует|далее|нужно)\s+(?:передать|поручить)\s*:?\s*(.+)/i,
  ];
  for (const line of tail) {
    for (const pat of patterns) {
      const m = line.match(pat);
      if (!m) continue;
      const target = m[1].trim();
      const [agentPart, ...instrParts] = target.split(':');
      // стрипаем markdown перед матчингом имени
      const agentName = agentPart.trim().replace(/[*_`]/g, '');
      const extraInstr = instrParts.join(':').trim();

      // 1. Ищем по имени агента
      let targetAgent = findAgentByNameFuzzy(agentName);

      // 2. Если не нашли по имени — ищем по названию должности
      if (!targetAgent) {
        targetAgent = findAgentByRoleName(agentName);
      }

      // 3. Если не нашли вообще — открываем новую вкладку и назначаем должность
      if (!targetAgent) {
        openAgentWithRole(agentName, extraInstr||text, fromAgentName);
        return;
      }

      const targetName = targetAgent.customName || targetAgent.name;
      if (targetName === fromAgentName) continue;

      // ── Защита от зацикливания ──────────────────────────────────
      const chainKey = originTaskId || 'root';
      const history = routeHistory[chainKey] || new Set();
      if (history.has(targetName) || history.size >= MAX_ROUTE_DEPTH) {
        push({ type:'AUTO_ROUTE_BLOCKED', from:fromAgentName, to:targetName, reason: history.has(targetName)?'loop':'depth' });
        return;
      }
      const newHistory = new Set(history);
      newHistory.add(fromAgentName);
      newHistory.add(targetName);

      const taskText = extraInstr
        ? `${extraInstr}\n\n[Контекст от ${fromAgentName}]:\n${text}`
        : `[Передано от ${fromAgentName}]:\n${text}`;
      const taskId = 'T' + (++tid);
      routeHistory[taskId] = newHistory;
      // Защита от утечки памяти: держим не более 300 записей
      const rhKeys = Object.keys(routeHistory);
      if (rhKeys.length > 300) rhKeys.slice(0, rhKeys.length - 300).forEach(k => delete routeHistory[k]);
      const task = { id:taskId, text:taskText, role:targetAgent.role||'', target:String(targetAgent.tabId), status:'pending', created:Date.now(), autoRouted:true, routedFrom:fromAgentName };
      queue.push(task);
      push({ type:'QUEUE', list:queueList() });
      push({ type:'AUTO_ROUTE', from:fromAgentName, to:targetName, preview:taskText.slice(0,80) });
      pump();
      return;
    }
  }
}

// Ищем агента у которого должность совпадает с названием (нечётко)
function findAgentByRoleName(roleName) {
  if (!roleName) return null;
  const needle = roleName.toLowerCase()
    .replace(/[\u{1F300}-\u{1F9FF}]|[\u{2600}-\u{26FF}]/gu, '')
    .replace(/\s+/g, ' ').trim();
  return Object.values(agents).find(a => {
    // 1. Матчинг по сохранённому короткому имени роли (roleName)
    if (a.roleName) {
      const rn = a.roleName.toLowerCase()
        .replace(/[\u{1F300}-\u{1F9FF}]|[\u{2600}-\u{26FF}]/gu, '')
        .replace(/\s+/g, ' ').trim();
      if (rn.includes(needle) || needle.includes(rn)) return true;
    }
    // 2. Матчинг по первой строке промпта (до 200 символов)
    if (!a.role) return false;
    const roleFirst = a.role.split('\n')[0].toLowerCase().slice(0, 200);
    return roleFirst.includes(needle) || needle.split(' ').every(w => w.length > 2 && roleFirst.includes(w));
  }) || null;
}

// Нет агента с этой должностью — берём свободного и назначаем роль из библиотеки,
// или открываем новую вкладку DeepSeek
function openAgentWithRole(roleName, taskText, fromAgentName) {
  chrome.storage.local.get('ai_orch_roles', r => {
    const roles = r['ai_orch_roles'] || [];
    const needle = roleName.toLowerCase().replace(/[\u{1F300}-\u{1F9FF}]|[\u{2600}-\u{26FF}]/gu,'').trim();
    const matched = roles.find(role => {
      const rn = role.name.toLowerCase().replace(/[\u{1F300}-\u{1F9FF}]|[\u{2600}-\u{26FF}]/gu,'').trim();
      return rn === needle || rn.includes(needle) || needle.includes(rn);
    });
    const rolePrompt  = matched?.prompt || `Ты — ${roleName}. Выполни задание качественно и подробно. В конце последнего предложения укажи кому передать результат.`;
    const displayName = matched?.name  || roleName;

    // Ищем свободного агента (не того кто отправил)
    const freeAgent = Object.values(agents).find(a =>
      a.status === 'idle' && (a.customName||a.name) !== fromAgentName
    );

    if (freeAgent) {
      // Назначаем должность и отправляем задачу
      freeAgent.role = rolePrompt;
      chrome.storage.local.set({ ['agent_'+freeAgent.tabId]: { customName: freeAgent.customName||'', role: rolePrompt, isOrchestrator: false }});
      push({ type:'AGENTS', list:agentList() });
      const fullTask = `[Передано от ${fromAgentName}]:\n${taskText}`;
      queue.push({ id:'T'+(++tid), text:fullTask, role:rolePrompt, target:String(freeAgent.tabId), status:'pending', created:Date.now(), autoRouted:true, routedFrom:fromAgentName });
      push({ type:'QUEUE', list:queueList() });
      push({ type:'AUTO_ROUTE', from:fromAgentName, to:displayName, preview:fullTask.slice(0,80) });
      pump();
    } else {
      // Открываем новую вкладку DeepSeek
      chrome.tabs.create({ url:'https://chat.deepseek.com/', active:false }, newTab => {
        if (!newTab) return;
        const newTabId = newTab.id;
        push({ type:'AUTO_ROUTE', from:fromAgentName, to:`${displayName} (новая вкладка)`, preview:taskText.slice(0,80) });
        // Ждём регистрации агента
        let tries = 0;
        const iv = setInterval(() => {
          tries++;
          const a = agents[newTabId];
          if (a && a.status === 'idle') {
            clearInterval(iv);
            a.role = rolePrompt;
            chrome.storage.local.set({ ['agent_'+newTabId]: { customName:'', role:rolePrompt, isOrchestrator:false }});
            push({ type:'AGENTS', list:agentList() });
            const fullTask = `[Передано от ${fromAgentName}]:\n${taskText}`;
            queue.push({ id:'T'+(++tid), text:fullTask, role:rolePrompt, target:String(newTabId), status:'pending', created:Date.now(), autoRouted:true, routedFrom:fromAgentName });
            push({ type:'QUEUE', list:queueList() });
            pump();
          } else if (tries >= 30) clearInterval(iv);
        }, 2000);
      });
    }
  });
}

function findAgentByNameFuzzy(name) {
  if (!name) return null;
  const n = name.toLowerCase().replace(/[^а-яёa-z0-9]/gi, '');
  let found = Object.values(agents).find(a => {
    const cn = (a.customName||'').toLowerCase().replace(/[^а-яёa-z0-9]/gi,'');
    return cn && cn === n;
  });
  if (found) return found;
  found = Object.values(agents).find(a => {
    const an = (a.name||'').toLowerCase().replace(/[^а-яёa-z0-9]/gi,'');
    return an && an === n;
  });
  if (found) return found;
  found = Object.values(agents).find(a => {
    const cn = (a.customName||a.name||'').toLowerCase().replace(/[^а-яёa-z0-9]/gi,'');
    return cn && (cn.includes(n) || n.includes(cn));
  });
  return found || null;
}

function agentList(){return Object.values(agents);}
function queueList(){return queue.slice(-50).map(t=>({id:t.id,text:t.text.slice(0,80),status:t.status,target:t.target,assignedTo:t.assignedTo,chainId:t.chainId,orchId:t.orchId,isSynthesis:t.isSynthesis,pipeId:t.pipeId,pipeStep:t.pipeStep,loopId:t.loopId,loopRound:t.loopRound,isArchitectTurn:t.isArchitectTurn}));}

// ══════════════════════════════════════════════════════════════════
// MESSAGE LOG + PERSISTENCE
// ══════════════════════════════════════════════════════════════════
function logMessage(direction, taskId, agentName, text, task) {
  const entry = {
    id: 'M' + (++mid), direction, taskId, agentName, text,
    loopId: task?.loopId, loopRound: task?.loopRound,
    pipeId: task?.pipeId, pipeStep: task?.pipeStep,
    orchId: task?.orchId, ts: Date.now()
  };
  messageLog.push(entry);
  if (messageLog.length > MAX_LOG) messageLog.splice(0, messageLog.length - MAX_LOG);
  push({ type: 'MSG_LOG_ENTRY', entry });
}

let _saveLogTimer = null;
function saveMessageLog() {
  clearTimeout(_saveLogTimer);
  _saveLogTimer = setTimeout(() => {
    const trimmed = messageLog.map(m => ({ ...m, text: (m.text || '').slice(0, 2000) }));
    chrome.storage.local.set({ ai_orch_msglog: trimmed });
  }, 2000);
}

let _saveResultsTimer = null;
function saveResults() {
  clearTimeout(_saveResultsTimer);
  _saveResultsTimer = setTimeout(() => {
    const trimmed = results.map(r => ({ ...r, text: (r.text || '').slice(0, 2000) }));
    chrome.storage.local.set({ ai_orch_results: trimmed });
  }, 2000);
}

function push(msg) {
  chrome.runtime.sendMessage(msg).catch(()=>{});
}
