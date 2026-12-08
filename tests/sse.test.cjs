const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readSSE } = require('../web/sse.js');

function response(text) {
  const bytes = new TextEncoder().encode(text);
  return new Response(new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  }));
}

test('SSE handles CRLF, comments, Chinese UTF-8 chunks and multiline data', async () => {
  const events = [];
  await readSSE(response(': ping\r\n\r\ndata: {"stage":"answer",\r\ndata: "answer":"中文回答"}\r\n\r\n'), e => events.push(e));
  assert.equal(events[0].answer, '中文回答');
});

test('disconnect before terminal event is a failure', async () => {
  await assert.rejects(readSSE(response('data: {"stage":"accepted"}\n\n'), () => {}), /提前结束/);
  await assert.rejects(readSSE(response('data: {"stage":"answer"}'), () => {}), /提前结束/);
});

test('auth error code survives JSON response parsing', async () => {
  await assert.rejects(readSSE(new Response(JSON.stringify({detail:{code:'session_expired',message:'expired'}}), {status:401}), () => {}),
    error => error.code === 'session_expired' && error.status === 401);
});
