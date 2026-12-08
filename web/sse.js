// Shared browser/CommonJS parser; independent of DOM and application state.
(function (root) {
  async function readSSE(response, onEvent) {
    if (!response.ok) {
      let payload = {};
      try { payload = await response.json(); } catch {}
      const detail = payload.detail;
      const error = new Error(typeof detail === "string" ? detail : detail?.message || "请求失败");
      error.code = typeof detail === "object" ? detail?.code : null;
      error.status = response.status;
      throw error;
    }
    if (!response.body) throw new Error("服务未返回响应流");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    let terminal = false;
    function dispatch(block) {
      const data = block.split(/\r?\n/).filter(line => line.startsWith("data:"))
        .map(line => line.slice(5).replace(/^ /, "")).join("\n");
      if (!data) return;
      const event = JSON.parse(data);
      if (["answer", "approval", "result", "error"].includes(event.stage)) terminal = true;
      onEvent(event);
    }
    function consume() {
      let separator;
      while ((separator = /\r?\n\r?\n/.exec(pending))) {
        dispatch(pending.slice(0, separator.index));
        pending = pending.slice(separator.index + separator[0].length);
      }
    }
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        pending += decoder.decode(value, { stream: true });
        consume();
      }
      pending += decoder.decode();
      consume();
      // A final event may be cut before its blank delimiter. Do not accept it.
      if (!terminal || pending.trim()) throw new Error("响应连接提前结束，请重新提交；审批操作不会自动重试。");
    } finally {
      try { await reader.cancel(); } finally { reader.releaseLock(); }
    }
  }
  root.readSSE = readSSE;
  if (typeof module !== "undefined") module.exports = { readSSE };
})(globalThis);
