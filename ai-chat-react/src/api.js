// 与后端 /chat/ask/stream 对接的 SSE 流式客户端。
//
// 为什么不用浏览器原生的 EventSource？
// 因为 EventSource 只能发 GET 请求，而我们的接口是 POST（需要带 JSON body）。
// 所以这里用 fetch + ReadableStream 手动按 SSE 协议解析：
//   后端每行推送形如  "data: {json}\n\n"
//   我们读取流、按 \n 切分、解析 data 里的 JSON，回调出去。

const ENDPOINT = "/api/chat/ask/stream";

// 把任意值清洗成有限数字；空串/非数字回退默认值（避免把非法值发给后端导致 422）。
function cleanNum(v, def) {
    const n = Number(v);
    return Number.isFinite(n) ? n : def;
}

/**
 * 发起一次流式问答。
 * @param {Array<{role:string, content:string}>} messages 完整对话历史（含本轮用户提问）
 * @param {object} params 控制参数：system_prompt / temperature / max_tokens / top_p / presence_penalty / frequency_penalty
 * @param {(event:{type:string, content?:string, message?:string})=>void} onEvent 每收到一个 SSE 事件时的回调
 * @param {AbortSignal} [signal] 用于「停止回答」：传入后调用 signal.abort() 即可中断流
 * @returns {Promise<void>}
 */
export async function streamChat(messages, params, onEvent, signal) {
  const body = {
    messages,
    // 关键：把选中的模型供应商（provider）一起发给后端，否则后端会回退到 default_provider。
    // provider 为空串 "" 时表示"用后端默认"，后端用 `req.provider or default_provider` 处理。
    provider: params.provider || undefined,
    // 会话 ID：带上后本轮问答会写入该会话（历史记录）；空串表示不持久化。
    conversation_id: params.conversation_id || undefined,
    system_prompt: params.system_prompt || undefined,
    // 数值参数清洗：空/非数字回退默认；max_tokens 必须 >0、top_p 必须 >0（否则后端校验 422）。
    temperature: cleanNum(params.temperature, 0.7),
    max_tokens: Math.max(1, cleanNum(params.max_tokens, 2048)),
    top_p: (() => { const n = cleanNum(params.top_p, 1.0); return n > 0 ? n : 1.0; })(),
    presence_penalty: cleanNum(params.presence_penalty, 0.0),
    frequency_penalty: cleanNum(params.frequency_penalty, 0.0),
    // 续写：在已停止/中断的部分答案基础上接着生成（前端「继续」按钮触发）。
    continue_last: params.continue_last || undefined,
  };

  let response;
  try {
    response = await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal, // 支持「停止回答」：中断后 fetch 会抛 AbortError，下方捕获并正常结束
    });
  } catch (e) {
    // 在拿到响应前就被中断（如极早点击停止）：按正常结束处理，不报错。
    if (signal?.aborted || e?.name === "AbortError") return;
    throw e;
  }

  if (!response.ok || !response.body) {
    // 非 2xx（如 422 校验失败、400 安全护栏拦截、502 上游错误）直接抛错，由调用方提示。
    let detail = `请求失败（HTTP ${response.status}）`;
    try {
      const errJson = await response.json();
      // 兼容两种错误体：HTTPException 用 detail，业务异常 AppError 用 message。
      detail = errJson?.detail || errJson?.message || detail;
    } catch {
      /* 忽略解析失败，用默认文案 */
    }
    throw new Error(detail);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");

  let buffer = ""; // 跨 chunk 的未处理文本（SSE 帧可能在中途被截断）

  // 解析当前 buffer 中所有「以 \n\n 分隔的完整 SSE 帧」，逐个回调。
  const drain = () => {
    let cut;
    while ((cut = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const line = raw.trim();
      if (!line.startsWith("data:")) continue;
      const data = line.slice("data:".length).trim();
      if (!data) continue;
      try {
        onEvent(JSON.parse(data)); // {type:'delta'|'done'|'error', ...}
      } catch {
        // 个别脏数据忽略，不中断整体流。
      }
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      drain();
    }
  } catch (e) {
    // 用户主动「停止回答」触发 signal.abort()：中断读取并正常收尾（不算错误）。
    if (signal?.aborted || e?.name === "AbortError") {
      try {
        await reader.cancel();
      } catch {
        /* 忽略取消时的异常 */
      }
      return;
    }
    throw e;
  }

  // 兜底：流结束时若 buffer 还残留一个「没有尾随空行」的事件（如被代理截断时的最后一个 done），
  // 也尽量解析出来，避免尾部事件丢失导致前端一直停在流式状态。
  if (buffer.trim()) {
    const line = buffer.trim();
    if (line.startsWith("data:")) {
      const data = line.slice("data:".length).trim();
      if (data) {
        try {
          onEvent(JSON.parse(data));
        } catch {
          /* 残留帧不完整则忽略 */
        }
      }
    }
  }
}

// ============================================================
// 会话管理接口（无数据库，后端落本地 JSON）
// 路径前缀统一走 vite 代理 /api -> 后端
// ============================================================
const CONV_BASE = "/api/chat/conversations";

async function jsonFetch(url, options) {
  const res = await fetch(url, options);
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* 非 JSON 响应（如空 body）忽略 */
  }
  if (!res.ok) {
    const msg = (data && data.detail) || `请求失败（HTTP ${res.status}）`;
    throw new Error(msg);
  }
  return data;
}

// 新建会话，返回 {id,title,...}
export function createConversation(title, provider) {
  return jsonFetch(CONV_BASE, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: title || undefined, provider: provider || "" }),
  });
}

// 列出会话概览（不含完整消息）
export function listConversations() {
  return jsonFetch(CONV_BASE, { method: "GET" });
}

// 取单个会话（含完整 messages）
export function getConversation(id) {
  return jsonFetch(`${CONV_BASE}/${id}`, { method: "GET" });
}

// 重命名会话标题
export function renameConversation(id, title) {
  return jsonFetch(`${CONV_BASE}/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
}

// 删除整个会话
export function deleteConversation(id) {
  return jsonFetch(`${CONV_BASE}/${id}`, { method: "DELETE" });
}

// 删除会话里某条消息（index 为消息下标）
export function deleteConversationMessage(id, index) {
  return jsonFetch(`${CONV_BASE}/${id}/messages/${index}`, { method: "DELETE" });
}
