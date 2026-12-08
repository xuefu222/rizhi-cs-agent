// Run with: node --test tests/session_frontend.test.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function page(chatResponse) {
  const elements = new Map();
  function element() {
    return { value: '', textContent: '', options: [], children: [], classList: {
      add() {}, remove() {}, toggle() {},
    }, append(child) { this.children.push(child); }, prepend(child) { this.children.unshift(child); } };
  }
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    createElement: element,
    querySelectorAll: () => [],
  };
  const calls = [];
  let issued = 0;
  const fetch = async (url, options = {}) => {
    calls.push({ url, ...options });
    const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
    if (url === '/sessions') return json({ session_token: `session-${++issued}` });
    if (url === '/policy') return json({ version: 0, price_protection_days: 7 });
    if (url === '/demo/status') return json({ public_mode: false });
    if (url === '/chat') return chatResponse();
    if (url === '/approve') return json({ answer: 'approval done' });
    throw new Error(`Unexpected endpoint ${url}`);
  };
  const context = vm.createContext({ document, fetch, TextDecoder, console, readSSE: require("../web/sse.js").readSSE });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8'), context);
  return { document, calls, ready: () => new Promise(resolve => setImmediate(resolve)) };
}

test('chat and approval carry application token in JSON without overriding platform authorization', async () => {
  const p = page(() => new Response('data: {"stage":"answer","answer":"ok"}\n\n'));
  await p.ready();
  p.document.getElementById('question').value = 'SKU-001';
  await p.document.getElementById('send').onclick();
  await p.document.getElementById('approve').onclick();
  for (const url of ['/chat', '/approve']) {
    const request = p.calls.find(call => call.url === url);
    assert.equal(JSON.parse(request.body).session_token, 'session-1');
    assert.equal(request.headers['X-Session-Token'], 'session-1');
    assert.equal(request.headers.Authorization, undefined);
  }
});

test('expired session is renewed once without silently resending chat or approval', async () => {
  const p = page(() => new Response(JSON.stringify({ detail: {
    code: 'session_expired', message: 'expired',
  } }), { status: 401 }));
  await p.ready();
  p.document.getElementById('question').value = 'test';
  await p.document.getElementById('send').onclick();
  assert.equal(p.calls.filter(call => call.url === '/sessions').length, 2);
  assert.equal(p.calls.filter(call => call.url === '/chat').length, 1);
  assert.equal(p.calls.filter(call => call.url === '/approve').length, 0);
  assert.ok(p.document.getElementById('messages').children.some(node => node.textContent.includes('请重新发送问题')));
});
