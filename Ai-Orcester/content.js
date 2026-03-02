// content.js v3 — Надёжная вставка текста: Clipboard API + fallbacks

const ADAPTERS = {
  'chat.deepseek.com': {
    name: 'DeepSeek', color: '#4f8ef7',
    input:   () => findEl(['#chat-input', 'textarea[placeholder]', 'div[contenteditable="true"].ds-textarea', 'div[contenteditable="true"]']),
    send:    () => findEl(['button[type="submit"]', 'button[aria-label*="Send"]', 'button[aria-label*="send"]', '.send-button']),
    last:    () => lastEl(['.ds-markdown', '.markdown-body', '[class*="message-content"]']),
    stop:    () => findEl(['button[aria-label*="Stop"]', '[class*="stop-button"]', 'button.stop']),
  },
  'chatgpt.com': {
    name: 'ChatGPT', color: '#10a37f',
    input:   () => findEl(['#prompt-textarea', 'div[contenteditable="true"][data-id]', 'textarea']),
    send:    () => findEl(['button[data-testid="send-button"]', 'button[aria-label*="Send"]']),
    last:    () => lastEl(['.markdown.prose', '[data-message-author-role="assistant"] .markdown']),
    stop:    () => findEl(['button[data-testid="stop-button"]', 'button[aria-label*="Stop"]']),
  },
  'chat.openai.com': {
    name: 'ChatGPT', color: '#10a37f',
    input:   () => findEl(['#prompt-textarea', 'textarea', 'div[contenteditable="true"]']),
    send:    () => findEl(['button[data-testid="send-button"]', 'button[aria-label*="Send"]']),
    last:    () => lastEl(['.markdown.prose', '[data-message-author-role="assistant"] .markdown']),
    stop:    () => findEl(['button[data-testid="stop-button"]']),
  },
  'claude.ai': {
    name: 'Claude', color: '#d4730a',
    input:   () => findEl(['.ProseMirror', 'div[contenteditable="true"][data-placeholder]', 'div[contenteditable="true"]']),
    send:    () => findEl(['button[aria-label*="Send"]', 'button[aria-label*="Отправить"]', 'button[type="submit"]']),
    last:    () => lastEl(['.font-claude-message', '[data-testid="bot-message"] .prose', '.prose']),
    stop:    () => findEl(['button[aria-label*="Stop"]']),
    useClipboard: true, // ProseMirror requires clipboard approach
  },
  'gemini.google.com': {
    name: 'Gemini', color: '#4285f4',
    input:   () => findEl(['div.ql-editor[contenteditable="true"]', 'rich-textarea div[contenteditable]', 'div[contenteditable="true"]']),
    send:    () => findEl(['button[aria-label*="Send"]', 'button.send-button', 'button[data-mat-icon-name="send"]', 'button[aria-label*="Отправить"]']),
    last:    () => lastEl(['.model-response-text', 'message-content .markdown', '.response-content']),
    stop:    () => findEl(['button[aria-label*="Stop"]']),
  },
  'grok.com': {
    name: 'Grok', color: '#1da1f2',
    input:   () => findEl([
      'textarea[data-testid="grok-input"]',
      'textarea[placeholder*="Ask"]',
      'textarea[placeholder*="Grok"]',
      'textarea[placeholder*="Message"]',
      'textarea[class*="input"]',
      'div[contenteditable="true"][data-lexical-editor]',
      'div[contenteditable="true"]',
      'textarea',
    ]),
    send:    () => findEl([
      'button[data-testid="send-button"]',
      'button[aria-label*="Send"]',
      'button[aria-label*="send"]',
      'button[type="submit"]',
      'button[class*="send"]',
      'button[class*="Send"]',
    ]),
    last:    () => lastEl([
      '[data-testid="message-bubble"] .prose',
      '[data-testid="message-bubble"]',
      '[class*="message-bubble"]',
      '[class*="MessageBubble"]',
      '[class*="assistant"] [class*="prose"]',
      '[class*="response"] [class*="prose"]',
      '[class*="message"] [class*="prose"]',
      '.prose',
    ]),
    stop:    () => findEl([
      'button[data-testid="stop-button"]',
      'button[aria-label*="Stop"]',
      'button[aria-label*="stop"]',
      'button[class*="stop"]',
    ]),
  },
  'www.bing.com': {
    name: 'Copilot', color: '#0078d4',
    input:   () => findEl(['textarea#searchbox', 'div[contenteditable="true"]']),
    send:    () => findEl(['button#search-btn', 'button[aria-label*="Submit"]', 'button[aria-label*="Send"]']),
    last:    () => lastEl(['.ac-textBlock', '.cib-chat-main-content p']),
    stop:    () => findEl(['button[aria-label*="Stop"]']),
  },
  'poe.com': {
    name: 'Poe', color: '#8b5cf6',
    input:   () => findEl(['textarea[placeholder]', 'div[contenteditable="true"]']),
    send:    () => findEl(['button[class*="send"]', 'button[type="submit"]']),
    last:    () => lastEl(['[class*="Message"] [class*="markup"]', '.prose']),
    stop:    () => findEl(['button[class*="stop"]']),
  },
  'perplexity.ai': {
    name: 'Perplexity', color: '#20b2aa',
    input:   () => findEl(['textarea', 'div[contenteditable="true"]']),
    send:    () => findEl(['button[aria-label*="Submit"]', 'button[type="submit"]']),
    last:    () => lastEl(['.prose', '[class*="answer"]']),
    stop:    () => findEl(['button[aria-label*="Stop"]']),
  },
};

const host = location.hostname;
const A = ADAPTERS[host];
if (!A) { /* unknown platform */ }

let registered = false;
let currentTaskId = null;
let aborted = false;

function tryRegister() {
  if (!A || registered) return;
  // Проверяем что контекст расширения ещё живой
  if (!chrome.runtime?.id) return;
  const inp = A.input();
  if (!inp) return;
  registered = true;
  chrome.runtime.sendMessage({ type: 'AGENT_READY', platform: A.name }, r => {
    if (chrome.runtime.lastError) {
      registered = false;
      return;
    }
    if (r?.ok) injectBadge();
  });
}

// Heartbeat every 15s — следим за живостью контекста
setInterval(() => {
  if (!A) return;
  // Если контекст расширения умер — тихо останавливаемся
  if (!chrome.runtime?.id) {
    if (badge) { badge.remove(); badge = null; }
    return;
  }
  if (!registered) { tryRegister(); return; }
  chrome.runtime.sendMessage({ type: 'AGENT_READY', platform: A.name }, r => {
    if (chrome.runtime.lastError || !r) {
      registered = false;
      if (badge) updateBadge('🔴 Переподключение...');
      setTimeout(tryRegister, 1000);
    }
  });
}, 15000);

const domObs = new MutationObserver(tryRegister);
domObs.observe(document.body, { childList: true, subtree: true });
setTimeout(tryRegister, 1500);
setTimeout(tryRegister, 4000);

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  // Контекст мог умереть — проверяем
  if (!chrome.runtime?.id) return;

  if (msg.type === 'DO_TASK') {
    aborted = false;
    currentTaskId = msg.taskId;
    doTask(msg.taskId, msg.text)
      .then(() => sendResponse({ ok: true }))
      .catch(e => {
        // Не логируем ошибку инвалидного контекста — это не баг
        if (e.message?.includes('Extension context invalidated')) return;
        console.error('[AI-Orch]', e);
        sendResponse({ ok: false, err: e.message });
      });
    return true;
  }
  if (msg.type === 'ABORT_TASK') {
    aborted = true;
    const stopBtn = A?.stop();
    if (stopBtn && stopBtn.offsetParent !== null) stopBtn.click();
    updateBadge('⛔ Отменено');
    sendResponse({ ok: true });
  }
});

// ── Response extraction (anti-artifact) ──────────────────────────
function extractFullResponse() {
  const el = A.last();
  if (!el) return '[ответ не найден]';
  const base = el.innerText?.trim() || '';

  // Platform-specific artifact extraction
  if (host === 'claude.ai') {
    const extra = extractClaudeWithArtifacts();
    if (extra) return base ? base + '\n\n--- Артефакт ---\n\n' + extra : extra;
  }
  if (host === 'chatgpt.com' || host === 'chat.openai.com') {
    const extra = extractChatGPTFull();
    if (extra) return base ? base + '\n\n--- Артефакт ---\n\n' + extra : extra;
  }

  return base || '[ответ не найден]';
}

function extractClaudeWithArtifacts() {
  const sels = [
    '[data-testid="artifact-content"]',
    '.code-block__code',
    'pre code',
    '[class*="artifact"] pre',
    '[class*="artifact"] .prose',
  ];
  const parts = [];
  for (const sel of sels) {
    document.querySelectorAll(sel).forEach(el => {
      const txt = el.innerText?.trim();
      if (txt && txt.length > 20) parts.push(txt);
    });
    if (parts.length) break;
  }
  return parts.length ? parts.join('\n\n') : '';
}

function extractChatGPTFull() {
  const sels = [
    '[data-testid="canvas-content"]',
    '.canvas-content',
    '[class*="canvas"] pre code',
    '[class*="canvas"] .prose',
  ];
  const parts = [];
  for (const sel of sels) {
    document.querySelectorAll(sel).forEach(el => {
      const txt = el.innerText?.trim();
      if (txt && txt.length > 20) parts.push(txt);
    });
    if (parts.length) break;
  }
  return parts.length ? parts.join('\n\n') : '';
}

// ── Main task execution ──────────────────────────────────────────
async function doTask(taskId, text) {
  chrome.runtime.sendMessage({ type: 'AGENT_STATUS', status: 'busy' });
  updateBadge('🟠 Ввожу текст...');

  const input = await waitFor(() => A.input(), 10000);
  if (!input) throw new Error('Поле ввода не найдено');

  // Clear existing content first
  await clearInput(input);
  await sleep(200);

  // Insert text using best available method
  const inserted = await insertText(input, text);
  if (!inserted) throw new Error('Не удалось вставить текст');
  await sleep(500);

  // Verify text was actually inserted
  const content = getInputContent(input);
  if (!content || content.trim().length < Math.min(text.length * 0.5, 10)) {
    console.warn('[AI-Orch] Text insertion verification failed, retrying with clipboard...');
    await clearInput(input);
    await sleep(200);
    await insertViaClipboard(input, text);
    await sleep(400);
  }

  updateBadge('🟠 Отправляю...');
  const sent = await trySend(input);
  if (!sent) throw new Error('Не удалось отправить');

  await sleep(2000);
  updateBadge('⏳ Жду ответа...');

  await waitForDone(10 * 60 * 1000);

  if (aborted) {
    updateBadge('⛔ Отменено');
    chrome.runtime.sendMessage({ type: 'AGENT_STATUS', status: 'idle' });
    return;
  }

  const result = extractFullResponse();
  chrome.runtime.sendMessage({ type: 'AGENT_RESULT', taskId, text: result });
  updateBadge('✅ Готово');
  setTimeout(() => updateBadge('🟢 Свободен'), 3000);
  chrome.runtime.sendMessage({ type: 'AGENT_STATUS', status: 'idle' });
}

function getInputContent(el) {
  if (el.isContentEditable) return el.innerText || el.textContent || '';
  return el.value || '';
}

async function clearInput(el) {
  el.focus();
  await sleep(100);
  if (el.isContentEditable) {
    // Select all and delete
    document.execCommand('selectAll');
    document.execCommand('delete');
    if (el.innerText.trim()) {
      el.innerHTML = '';
      el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'deleteContentBackward' }));
    }
  } else {
    const nativeSetter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
    if (nativeSetter) nativeSetter.call(el, '');
    else el.value = '';
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }
}

// ── Text insertion — ordered by reliability ──────────────────────
async function insertText(el, text) {
  // Method 1: Clipboard API (most reliable for ProseMirror / contenteditable)
  if (A.useClipboard || el.isContentEditable) {
    const ok = await insertViaClipboard(el, text);
    if (ok) return true;
  }

  // Method 2: Textarea native setter + React forceUpdate
  if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
    const nativeSetter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
    if (nativeSetter) {
      nativeSetter.call(el, text);
      // Форсируем React synthetic events (нужно для Grok и других React-приложений)
      el.dispatchEvent(new Event('input',  { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      // Дополнительно — keyboard event чтобы React понял что есть ввод
      el.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: 'a' }));
      el.dispatchEvent(new KeyboardEvent('keyup',   { bubbles: true, key: 'a' }));
      await sleep(100);
      if (el.value === text) return true;
    }
    // Fallback без нативного setter
    el.value = text;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    await sleep(100);
    return el.value.length > 0;
  }

  // Method 3: execCommand for contenteditable
  if (el.isContentEditable) {
    el.focus();
    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(el);
    sel.removeAllRanges();
    sel.addRange(range);
    const ok = document.execCommand('insertText', false, text);
    if (ok && el.innerText.trim()) return true;

    // Fallback: direct innerText
    el.innerText = text;
    // Move cursor to end
    const r2 = document.createRange();
    r2.selectNodeContents(el);
    r2.collapse(false);
    sel.removeAllRanges();
    sel.addRange(r2);
    el.dispatchEvent(new InputEvent('input', { bubbles: true, data: text, inputType: 'insertText' }));
    return el.innerText.trim().length > 0;
  }

  return false;
}

async function insertViaClipboard(el, text) {
  try {
    // Save clipboard
    let savedClipboard = '';
    try { savedClipboard = await navigator.clipboard.readText(); } catch (e) {}

    await navigator.clipboard.writeText(text);
    el.focus();
    await sleep(100);

    // For ProseMirror: place cursor at start/end first
    if (el.isContentEditable) {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(el);
      range.collapse(false);
      sel.removeAllRanges();
      sel.addRange(range);
    }

    // Ctrl+V paste
    const pasteEvent = new ClipboardEvent('paste', {
      bubbles: true, cancelable: true,
      clipboardData: new DataTransfer()
    });
    try { pasteEvent.clipboardData.setData('text/plain', text); } catch (e) {}
    el.dispatchEvent(pasteEvent);

    await sleep(150);

    // Verify
    const content = getInputContent(el);
    if (content && content.includes(text.slice(0, Math.min(50, text.length)))) {
      // Restore clipboard
      try { await navigator.clipboard.writeText(savedClipboard); } catch (e) {}
      return true;
    }

    // Fallback: keyboard shortcut Ctrl+V
    document.execCommand('paste');
    await sleep(150);

    const content2 = getInputContent(el);
    try { await navigator.clipboard.writeText(savedClipboard); } catch (e) {}
    return !!(content2 && content2.trim().length > 0);
  } catch (e) {
    console.warn('[AI-Orch] Clipboard insert failed:', e);
    return false;
  }
}

// ── Send ─────────────────────────────────────────────────────────
async function trySend(input) {
  await sleep(300);

  // Try send button
  for (let i = 0; i < 5; i++) {
    const btn = A.send();
    if (btn && !btn.disabled && btn.offsetParent !== null) {
      btn.click();
      await sleep(500);
      // Check if stop button appeared (means sent)
      const stopVisible = A.stop()?.offsetParent !== null;
      if (stopVisible) return true;
    }
    await sleep(300);
  }

  // Try Enter key
  const enterEv = new KeyboardEvent('keydown', {
    key: 'Enter', code: 'Enter', keyCode: 13,
    which: 13, bubbles: true, cancelable: true
  });
  input.dispatchEvent(enterEv);
  input.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', keyCode: 13, bubbles: true }));
  await sleep(800);

  const stopVisible = A.stop()?.offsetParent !== null;
  if (stopVisible) return true;

  // Last resort: Ctrl+Enter
  input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 13, ctrlKey: true, bubbles: true }));
  await sleep(800);

  return A.stop()?.offsetParent !== null;
}

// ── Wait for generation to finish ────────────────────────────────
async function waitForDone(timeout = 60000) {
  const start = Date.now();
  await sleep(2500); // Wait for generation to actually start

  return new Promise(resolve => {
    let stableCount = 0;
    let lastTxt = '';
    let lastLength = 0;
    const STABLE_THRESHOLD = 5; // 5 × 600ms = 3 seconds of stability

    const iv = setInterval(() => {
      if (aborted) { clearInterval(iv); resolve(); return; }

      const stopBtn = A.stop();
      const generating = stopBtn && stopBtn.offsetParent !== null;
      const cur = A.last()?.innerText?.trim() || '';
      const curLen = cur.length;

      if (generating) {
        // Still generating — reset stability counter but keep tracking
        if (curLen !== lastLength) {
          stableCount = 0;
          lastLength = curLen;
          lastTxt = cur;
        }
      } else {
        // Stop button gone — check text stability
        if (cur && cur === lastTxt && curLen === lastLength) {
          stableCount++;
        } else {
          stableCount = 0;
          lastTxt = cur;
          lastLength = curLen;
        }
      }

      const elapsed = Date.now() - start;
      if (stableCount >= STABLE_THRESHOLD || elapsed > timeout) {
        clearInterval(iv);
        resolve();
      }
    }, 600);
  });
}

// ── DOM helpers ──────────────────────────────────────────────────
function findEl(sels) {
  for (const s of sels) { const e = document.querySelector(s); if (e) return e; }
  return null;
}
function lastEl(sels) {
  for (const s of sels) { const all = document.querySelectorAll(s); if (all.length) return all[all.length - 1]; }
  return null;
}
function waitFor(fn, ms = 5000) {
  return new Promise((res, rej) => {
    const t = Date.now();
    const iv = setInterval(() => {
      const v = fn();
      if (v) { clearInterval(iv); res(v); }
      if (Date.now() - t > ms) { clearInterval(iv); rej(new Error('timeout: element not found')); }
    }, 300);
  });
}
function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// ── Badge ─────────────────────────────────────────────────────────
let badge;
function injectBadge() {
  badge = document.createElement('div');
  badge.style.cssText = `
    position:fixed;bottom:14px;right:14px;z-index:2147483647;
    background:${A.color}18;border:1px solid ${A.color}88;
    color:${A.color};font:700 11px/1.4 monospace;padding:5px 10px;
    border-radius:7px;pointer-events:none;
    box-shadow:0 2px 10px ${A.color}33;backdrop-filter:blur(6px);
    transition:opacity .3s;
  `;
  updateBadge('🟢 Свободен');
  document.body.appendChild(badge);
}
function updateBadge(s) { if (badge) badge.textContent = `${A.name} · ${s}`; }
