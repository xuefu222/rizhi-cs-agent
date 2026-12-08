function apiError(payload, status) {
  const detail = payload?.detail;
  const error = new Error(typeof detail === "string" ? detail : detail?.message || "请求失败");
  error.code = typeof detail === "object" ? detail?.code : null;
  error.status = status;
  return error;
}

async function readSSE(response, onEvent) {
  if (!response.ok) {
    let payload = {};
    try { payload = await response.json(); } catch {}
    throw apiError(payload, response.status);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    pending += decoder.decode(value, { stream: true });
    let end;
    while ((end = pending.indexOf("\n\n")) >= 0) {
      const block = pending.slice(0, end);
      pending = pending.slice(end + 2);
      const text = block.split("\n").filter(x => x.startsWith("data: ")).map(x => x.slice(6)).join("\n");
      if (text) onEvent(JSON.parse(text));
    }
  }
}

const $ = id => document.getElementById(id);
function node(tag, text, cls) {
  const n = document.createElement(tag);
  n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function logEvent(data) {
  const e = node("div", data.stage + " · " + new Date().toLocaleTimeString(), "event");
  $("events").prepend(e);
  $("raw").textContent = JSON.stringify(data, null, 2);
}
function message(text, role = "assistant") {
  $("messages").append(node("div", text, "message " + role));
  $("messages").scrollTop = $("messages").scrollHeight;
}

let token = null;
let policyVersion = 0;
let demoStatus = null;

async function newSession() {
  const response = await fetch("/sessions", { method: "POST", cache: "no-store" });
  const data = await response.json();
  if (!response.ok) throw apiError(data, response.status);
  if (typeof data.session_token !== "string" || !data.session_token) {
    throw new Error("服务未返回有效会话，请稍后重试");
  }
  token = data.session_token;
}

async function showRequestError(error) {
  if (["session_expired", "session_missing", "session_conflict"].includes(error.code)) {
    token = null;
    $("approval").classList.add("hidden");
    try {
      await newSession();
      message("已重新建立会话。请重新发送问题；旧会话中的审批不会自动提交。", "error");
    } catch (sessionError) {
      message("会话恢复失败，请重新打开页面：" + sessionError.message, "error");
    }
    return;
  }
  message(error.message, "error");
}

function authPayload() {
  const payload = {};
  const code = ($("access-code")?.value || "").trim();
  if (code) payload.access_code = code;
  const key = ($("byok-key")?.value || "").trim();
  if (key) {
    payload.provider = {
      base_url: ($("byok-url")?.value || "").trim(),
      api_key: key,
      model: ($("byok-model")?.value || "").trim() || "qwen-plus",
    };
  }
  return payload;
}

async function refreshStatus() {
  const r = await fetch("/demo/status");
  if (!r.ok) return;
  demoStatus = await r.json();
  const pill = $("quota-pill");
  if (demoStatus.public_mode) {
    $("access-bar").classList.remove("hidden");
    pill.textContent = `今日共享额度 ${demoStatus.remaining} / ${demoStatus.limit}`;
    pill.classList.toggle("pill-warn", demoStatus.remaining === 0);
    $("access-hint").textContent = demoStatus.code_required
      ? "请输入简历附带的体验口令即可开始提问、体验人工审批与规则热更新；也可展开下方填写自己的 API Key。"
      : "当前已开启公网演示模式，可直接体验；今日共享额度按北京时间自然日统计。";
    const select = $("byok-url");
    if (select && select.options.length === 0) {
      for (const url of demoStatus.allowed_base_urls || []) {
        const opt = node("option", url);
        opt.value = url;
        select.append(opt);
      }
    }
    if (!demoStatus.server_available) {
      $("access-hint").textContent = "共享模型密钥未配置，请展开下方填写您自己的官方 HTTPS 模型接口。";
    }
  } else {
    pill.textContent = "本机运行模式";
  }
}

async function init() {
  await newSession();
  const p = await (await fetch("/policy")).json();
  policyVersion = p.version;
  $("price-days").value = p.price_protection_days;
  $("policy-status").textContent = "当前规则版本 v" + p.version;
  await refreshStatus();
}

document.querySelectorAll("[data-q]").forEach(b => {
  b.onclick = () => { $("question").value = b.dataset.q; };
});

if ($("byok-clear")) {
  $("byok-clear").onclick = () => {
    $("byok-key").value = "";
    $("byok-state").textContent = "已清除当前页面中的自备 API Key。";
  };
}

$("send").onclick = async () => {
  const q = $("question").value.trim();
  if (!q || !token) return;
  $("send").disabled = true;
  message(q, "user");
  $("approval").classList.add("hidden");
  try {
    const r = await fetch("/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": token,
      },
      body: JSON.stringify({ question: q, session_token: token, ...authPayload() }),
    });
    await readSSE(r, e => {
      logEvent(e);
      if (e.stage === "answer") {
        message(e.answer + (e.cache_hit ? "\n（命中当前规则版本的缓存）" : ""));
      }
      if (e.stage === "approval") {
        $("approval").classList.remove("hidden");
        $("approval-text").textContent = JSON.stringify(e.payload, null, 2);
      }
      if (e.stage === "error") message(e.message, "error");
    });
  } catch (e) {
    await showRequestError(e);
  } finally {
    $("send").disabled = false;
    refreshStatus().catch(() => {});
  }
};

async function approve(approved) {
  try {
    const r = await fetch("/approve", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": token,
        "X-Admin-Token": $("admin").value,
      },
      body: JSON.stringify({ approved, session_token: token, ...authPayload() }),
    });
    const data = await r.json();
    if (!r.ok) throw apiError(data, r.status);
    $("approval").classList.add("hidden");
    message(data.answer || "申请已处理");
    $("raw").textContent = JSON.stringify(data, null, 2);
  } catch (e) {
    await showRequestError(e);
  }
}
$("approve").onclick = () => approve(true);
$("reject").onclick = () => approve(false);

$("save-policy").onclick = async () => {
  const r = await fetch("/policy", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Admin-Token": $("admin").value,
    },
    body: JSON.stringify({
      changes: { price_protection_days: Number($("price-days").value) },
      expected_version: policyVersion,
      ...authPayload(),
    }),
  });
  const d = await r.json();
  if (r.ok) {
    policyVersion = d.version;
    $("policy-status").textContent = "已更新到 v" + d.version + "；旧版本缓存不再命中";
  } else {
    $("policy-status").textContent = d.detail || "更新失败";
  }
};

message("你好，可以咨询商品和政策、查询本人订单（如 O-01011），或申请退款/催发工单。触发敏感写操作时，系统会先暂停等待审批。");
init().catch(e => message("服务尚未就绪：" + e.message, "error"));
