import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { App as AntdApp, Modal } from "antd";
import { streamChat } from "./api.js";
import {
    createConversation,
    listConversations,
    getConversation,
    deleteConversation,
    deleteConversationMessage,
} from "./api.js";
import { renderMarkdown } from "./markdown.js";

// 默认控制参数（与后端 core/config 默认值保持一致；用户可在设置面板里修改）。
const DEFAULT_SETTINGS = {
    system_prompt:
        "你是一个乐于助人的中文 AI 助手。请用简洁、准确、友好的中文回答问题；如果不确定答案，请如实说明，不要编造。",
    temperature: 0.7,
    max_tokens: 2048,
    top_p: 1.0,
    presence_penalty: 0.0,
    frequency_penalty: 0.0,
};

export default function App() {
    // ---- 会话状态 ----
    const [conversations, setConversations] = useState([]); // 侧边栏列表
    const [currentConvId, setCurrentConvId] = useState(null); // 当前打开的会话 ID

    // ---- 对话消息（当前会话）----
    // 每条：{role, content, streaming?, model?}
    const [messages, setMessages] = useState([]);
    // 流式过程中模型「停顿思考」的间隙标记：超过阈值没收到新增量就显示「思考中…」，避免像卡死。
    const [genPaused, setGenPaused] = useState(false);
    const pauseTimerRef = useRef(null);
    const [input, setInput] = useState("");
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    // antd 轻量提示（复制成功等），替代原生 alert / 自定义 toast。
    const { message } = AntdApp.useApp();

    // ---- 设置面板 / 供应商 ----
    const [showSettings, setShowSettings] = useState(false);
    const [settings, setSettings] = useState(DEFAULT_SETTINGS);
    const [providers, setProviders] = useState([]);
    const [provider, setProvider] = useState("");

    // ---- 主题（亮色/暗色），持久化到 localStorage，默认亮色 ----
    const [theme, setTheme] = useState(() => localStorage.getItem("theme") || "light");
    useEffect(() => {
        document.documentElement.setAttribute("data-theme", theme);
        localStorage.setItem("theme", theme);
    }, [theme]);

    // 挂载时拉取：供应商列表 + 会话历史
    useEffect(() => {
        fetch("/api/chat/providers")
            .then((r) => r.json())
            .then((data) => {
                setProviders(data.providers || []);
                setProvider(data.default || "");
            })
            .catch(() => { });
        refreshConversations();
    }, []);

    const refreshConversations = () => {
        listConversations()
            .then((list) => setConversations(list || []))
            .catch(() => { });
    };

    const messagesContainerRef = useRef(null);
    const assistantIndexRef = useRef(null);
    // 用户是否贴近底部：贴底时新消息自动跟随；上滚看历史时不打断。
    const atBottomRef = useRef(true);
    // 标记是否为「我们自己的自动滚动」，避免程序化 scrollTop 触发 scroll 事件又把 atBottom 误置为 false。
    const isAutoScrolling = useRef(false);

    // 流式增量缓冲：把高频 delta 攒到下一帧统一写入，避免逐字 setState 卡顿。
    const streamBufferRef = useRef("");
    const rafRef = useRef(null);
    // 「停止回答」相关：AbortController 控制流中断；stoppedRef 标记是否主动停止。
    const abortControllerRef = useRef(null);
    const stoppedRef = useRef(false);
    // 流请求序号：每次发起新流（发送 / 续写）自增；用于让旧的收尾逻辑在「停止 / 续写」后失效，避免污染新流。
    const requestSeqRef = useRef(0);
    const activeSeqRef = useRef(0);

    // 立即把容器滚动到底部（贴底跟随）。用 isAutoScrolling 屏蔽由此产生的 scroll 反馈。
    const handleMessagesScroll = () => {
        if (isAutoScrolling.current) return;
        const el = messagesContainerRef.current;
        if (!el) return;
        const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
        atBottomRef.current = distance < 80;
    };

    // 消息变化（新消息 / 流式增量 / 流式结束切 markdown）时，贴底则自动跟随到底部。
    // 用 useLayoutEffect 在绘制前滚动，避免「先看到没滚到底」的闪烁。
    useLayoutEffect(() => {
        const el = messagesContainerRef.current;
        if (!el || !atBottomRef.current) return;
        // 屏蔽本次程序化滚动触发的 scroll 事件，避免把 atBottom 误置为 false。
        isAutoScrolling.current = true;
        el.scrollTop = el.scrollHeight;
        requestAnimationFrame(() => {
            isAutoScrolling.current = false;
        });
    }, [messages]);

    // 在消息数组里找到「最后一条正在流式」的助手消息下标。
    // 用扫描替代 assistantIndexRef，避免 ref 在竞态下失效导致状态更新空操作（光标卡住闪烁）。
    const findStreamingIdx = (list) => {
        for (let i = list.length - 1; i >= 0; i--) {
            if (list[i].role === "assistant" && list[i].streaming) return i;
        }
        return -1;
    };

    // 把缓冲的增量在下一动画帧一次性写入（每帧最多一次 setState），消除逐字闪烁/卡顿。
    const flushStream = () => {
        rafRef.current = null;
        const delta = streamBufferRef.current;
        if (!delta) return;
        streamBufferRef.current = "";
        setMessages((prev) => {
            const idx = findStreamingIdx(prev);
            if (idx === -1) return prev;
            const next = [...prev];
            next[idx] = { ...next[idx], content: next[idx].content + delta };
            return next;
        });
    };

    // 立即把缓冲增量落盘（stop / done 前调用，避免丢最后一段）。
    const flushStreamNow = () => {
        if (rafRef.current != null) {
            cancelAnimationFrame(rafRef.current);
            rafRef.current = null;
        }
        flushStream();
    };

    const appendToAssistant = (delta) => {
        streamBufferRef.current += delta;
        // 收到增量即视为「正在输出」：清除停顿标记，并重启停顿计时（超过阈值仍无新增量则视为模型在思考）。
        setGenPaused(false);
        if (pauseTimerRef.current) clearTimeout(pauseTimerRef.current);
        pauseTimerRef.current = setTimeout(() => setGenPaused(true), 900);
        if (rafRef.current == null) {
            rafRef.current = requestAnimationFrame(flushStream);
        }
    };

    const finishAssistant = (patch = {}) => {
        if (pauseTimerRef.current) { clearTimeout(pauseTimerRef.current); pauseTimerRef.current = null; }
        setGenPaused(false);
        setMessages((prev) => {
            const idx = findStreamingIdx(prev);
            if (idx === -1) return prev;
            const next = [...prev];
            next[idx] = { ...next[idx], streaming: false, ...patch };
            return next;
        });
    };

    // ---- 会话操作 ----
    const handleNewChat = async () => {
        try {
            const conv = await createConversation("", provider);
            atBottomRef.current = true;
            setCurrentConvId(conv.id);
            setMessages([]);
            refreshConversations();
        } catch (e) {
            setError(e.message);
        }
    };

    const handleSelectConv = async (id) => {
        if (loading) return;
        try {
            const conv = await getConversation(id);
            // 把后端存储的 messages（{role,content,model}）映射成展示格式（非流式）。
            setMessages(
                (conv.messages || []).map((m) => ({
                    role: m.role,
                    content: m.content,
                    model: m.model || undefined,
                    streaming: false,
                }))
            );
            atBottomRef.current = true;
            setCurrentConvId(id);
            setError(null);
        } catch (e) {
            setError(e.message);
        }
    };

    const handleDeleteConv = async (id) => {
        try {
            await deleteConversation(id);
            if (currentConvId === id) {
                setCurrentConvId(null);
                setMessages([]);
            }
            refreshConversations();
        } catch (e) {
            setError(e.message);
        }
    };

    // 删除会话里某条消息（用户消息或 AI 消息都可）。
    const handleDeleteMessage = async (index) => {
        if (!currentConvId || loading) return;
        Modal.confirm({
            title: "删除消息",
            content: "确定删除这条消息吗？",
            okText: "删除",
            okButtonProps: { danger: true },
            cancelText: "取消",
            onOk: async () => {
                try {
                    await deleteConversationMessage(currentConvId, index);
                    setMessages((prev) => prev.filter((_, i) => i !== index));
                    refreshConversations();
                } catch (e) {
                    message.error(e.message);
                }
            },
        });
    };

    // ---- 流式事件统一处理（发送 / 续写共用）----
    const onStreamEvent = (event) => {
        // 先确保之前缓冲的增量已落盘，再处理当前事件，避免顺序错乱/丢字。
        flushStreamNow();
        if (event.type === "delta") {
            appendToAssistant(event.content ?? "");
        } else if (event.type === "done") {
            finishAssistant({
                model: event.model,
                provider: event.provider,
                redacted: event.redacted || false,
                stopped: false, // 续写完成后清除「已停止」标记
            });
            if (event.redacted) {
                setError("⚠️ 本次回答含隐私信息，已自动脱敏处理。");
            }
            refreshConversations();
        } else if (event.type === "output_redacted") {
            // 后置护栏：输出含 PII，用脱敏后的安全文本替换已渲染内容。
            setMessages((prev) => {
                const idx = findStreamingIdx(prev);
                if (idx === -1) return prev;
                const next = [...prev];
                next[idx] = { ...next[idx], content: event.content ?? next[idx].content };
                return next;
            });
            setError("⚠️ 回答含隐私信息，已自动脱敏。");
        } else if (event.type === "output_blocked") {
            // 后置护栏：输出命中安全策略，整条回答被拦截。
            setMessages((prev) => {
                const idx = findStreamingIdx(prev);
                if (idx === -1) return prev;
                const next = [...prev];
                next[idx] = {
                    ...next[idx],
                    content: "⛔ 该回答因安全策略被拦截：" + (event.message || ""),
                    streaming: false,
                };
                return next;
            });
            setError(event.message || "回答被安全策略拦截");
        } else if (event.type === "error") {
            setError(event.message || "服务返回错误");
            finishAssistant();
        }
    };

    // 流结束兜底收尾：区分「用户主动停止」与「连接中断」，统一结束流式状态。
    // seq 用于判断本次收尾是否仍是「当前有效流」——若用户中途点了停止或又触发了续写，
    // activeSeqRef 已被改写，旧的收尾应直接忽略，避免污染新流。
    const finalizeStream = (seq) => {
        if (seq !== activeSeqRef.current) return; // 已被停止 / 续写取代，忽略旧收尾
        if (pauseTimerRef.current) { clearTimeout(pauseTimerRef.current); pauseTimerRef.current = null; }
        setGenPaused(false);
        setLoading(false);
        abortControllerRef.current = null;
        setMessages((prev) => {
            const idx = findStreamingIdx(prev);
            if (idx === -1 || !prev[idx] || !prev[idx].streaming) return prev;
            const m = prev[idx];
            const next = [...prev];
            if (stoppedRef.current) {
                // 用户主动停止：保留已生成的全部内容，仅结束流式。
                next[idx] = { ...m, streaming: false, stopped: true };
            } else {
                const tail = m.content
                    ? "\n\n_（回答可能因连接中断而不完整，可重新发送获取完整回复）_"
                    : "⚠️ 回答中断，请重试。";
                next[idx] = { ...m, content: m.content + tail, streaming: false };
            }
            return next;
        });
        assistantIndexRef.current = null;
        activeSeqRef.current = -1;
        stoppedRef.current = false;
    };

    // ---- 发送 ----
    const handleSend = async () => {
        const text = input.trim();
        if (!text || loading) return;

        setError(null);
        if (pauseTimerRef.current) { clearTimeout(pauseTimerRef.current); pauseTimerRef.current = null; }
        setGenPaused(false);
        atBottomRef.current = true; // 发送新问题后强制跟随到底部（标准聊天行为）
        // 若还没打开任何会话，先自动新建一个（用当前选中的供应商）。
        let convId = currentConvId;
        if (!convId) {
            try {
                const conv = await createConversation("", provider);
                convId = conv.id;
                setCurrentConvId(convId);
                refreshConversations();
            } catch (e) {
                setError(e.message);
                return;
            }
        }

        const userMsg = { role: "user", content: text };
        const assistantMsg = { role: "assistant", content: "", streaming: true };

        setMessages((prev) => {
            const next = [...prev, userMsg, assistantMsg];
            assistantIndexRef.current = next.length - 1;
            return next;
        });
        setInput("");
        setLoading(true);

        // 完整对话历史（不含当前空 assistant），发给模型做上下文。
        // 过滤掉 content 为空的消息（如被拦截/清空的 assistant），否则后端 content 需 >=1 字符会 422。
        const history = [...messages, userMsg]
            .filter((m) => m && (m.content ?? "").trim() !== "")
            .map((m) => ({ role: m.role, content: m.content }));

        const ac = new AbortController();
        abortControllerRef.current = ac;
        const seq = ++requestSeqRef.current;
        activeSeqRef.current = seq;
        try {
            await streamChat(
                history,
                { ...settings, provider, conversation_id: convId },
                onStreamEvent,
                ac.signal
            );
        } catch (err) {
            setError(err.message);
            setMessages((prev) => {
                const idx = findStreamingIdx(prev);
                if (idx === -1) return prev;
                const next = [...prev];
                next[idx] = {
                    ...next[idx],
                    content: next[idx].content || `请求失败：${err.message}`,
                    streaming: false,
                };
                return next;
            });
        } finally {
            finalizeStream(seq);
        }
    };

    // ---- 续写：在已停止/中断的部分答案基础上，让模型接着生成 ----
    const handleContinue = async (index) => {
        if (loading) return;
        const target = messages[index];
        if (!target || target.role !== "assistant" || !target.stopped) return;
        // 续写必须基于已有会话（部分答案保存在后端按会话维度）。
        if (!currentConvId) {
            setError("该回答尚未关联会话，无法续写");
            return;
        }
        setError(null);
        if (pauseTimerRef.current) { clearTimeout(pauseTimerRef.current); pauseTimerRef.current = null; }
        setGenPaused(false);
        atBottomRef.current = true; // 续写后继续跟随到底部

        // 把该条重置为流式状态，准备在其已有内容上继续追加。
        setMessages((prev) => {
            const next = [...prev];
            next[index] = { ...next[index], streaming: true, stopped: false };
            return next;
        });
        assistantIndexRef.current = index;
        setLoading(true);

        // 续写上下文：取到该条之前的所有消息（含原始提问），不含被中断的部分答案。
        // （后端按会话从已落库记录重建上下文，req.messages 仅用于护栏扫描末条 user。）
        const contHistory = messages
            .slice(0, index)
            .filter((m) => m && (m.content ?? "").trim() !== "")
            .map((m) => ({ role: m.role, content: m.content }));

        const ac = new AbortController();
        abortControllerRef.current = ac;
        const seq = ++requestSeqRef.current;
        activeSeqRef.current = seq;
        try {
            await streamChat(
                contHistory,
                { ...settings, provider, conversation_id: currentConvId, continue_last: true },
                onStreamEvent,
                ac.signal
            );
        } catch (err) {
            setError(err.message);
            setMessages((prev) => {
                const idx = findStreamingIdx(prev);
                if (idx === -1) return prev;
                const next = [...prev];
                next[idx] = {
                    ...next[idx],
                    content: next[idx].content || `请求失败：${err.message}`,
                    streaming: false,
                    stopped: true,
                };
                return next;
            });
        } finally {
            finalizeStream(seq);
        }
    };

    const handleClear = () => {
        atBottomRef.current = true;
        setMessages([]);
        setError(null);
    };

    const onKeyDown = (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            handleSend();
        }
    };

    // 轻量提示：用 antd message 替代原生 alert / 自定义 toast。type 默认 success。
    const showToast = (msg, type = "success") => {
        message.open({ type, content: msg });
    };

    // 停止当前回答：立即在前端结束流式态（不等网络流 settle），再中断网络请求。
    // 这样即使后端流在个别环境下 abort 后迟迟不返回，UI 也不会卡在「正在生成 / 光标闪烁」。
    const handleStop = () => {
        if (!loading) return;
        stoppedRef.current = true;
        flushStreamNow(); // 先把缓冲的增量落盘，避免丢最后一段
        // 立即把「最后一条正在流式」的助手消息标记为已停止：结束流式、停止光标闪烁、出现「继续 / 删除」按钮。
        // 不依赖 assistantIndexRef，改为扫描数组，避免竞态导致 ref 失效而整条 setMessages 空操作。
        setMessages((prev) => {
            const next = [...prev];
            for (let i = next.length - 1; i >= 0; i--) {
                if (next[i].role === "assistant" && next[i].streaming) {
                    next[i] = { ...next[i], streaming: false, stopped: true };
                    break;
                }
            }
            return next;
        });
        setLoading(false);
        // 让旧的收尾（finally 里的 finalizeStream）失效，避免它之后再把这条消息改回流式或追加尾巴。
        assistantIndexRef.current = null;
        activeSeqRef.current = -1;
        abortControllerRef.current?.abort();
        abortControllerRef.current = null;
        stoppedRef.current = false;
    };

    const handleCopy = async (text) => {
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(text);
            } else {
                const ta = document.createElement("textarea");
                ta.value = text;
                document.body.appendChild(ta);
                ta.select();
                document.execCommand("copy");
                document.body.removeChild(ta);
            }
            showToast("已复制到剪贴板");
        } catch {
            showToast("复制失败，请手动选择文本复制", "error");
        }
    };

    return (
        <div className="layout">
            {/* 侧边栏：会话历史管理 */}
            <aside className="sidebar">
                <div className="sidebar-head">
                    <span className="logo">🤖</span>
                    <span className="brand">AI 问答</span>
                </div>
                <button className="new-chat" onClick={handleNewChat}>
                    ＋ 新对话
                </button>
                <div className="conv-list">
                    {conversations.length === 0 && (
                        <div className="conv-empty">还没有会话，点上面新建一个吧</div>
                    )}
                    {conversations.map((c) => (
                        <div
                            key={c.id}
                            className={`conv-item ${c.id === currentConvId ? "active" : ""}`}
                            onClick={() => handleSelectConv(c.id)}
                        >
                            <div className="conv-item-main">
                                <div className="conv-title">{c.title || "新对话"}</div>
                                <div className="conv-meta">
                                    {c.provider && <span className="conv-prov">{c.provider}</span>}
                                    <span>{c.message_count} 条</span>
                                </div>
                            </div>
                            <button
                                className="conv-del"
                                title="删除会话"
                                onClick={(e) => {
                                    e.stopPropagation();
                                    Modal.confirm({
                                        title: "删除会话",
                                        content: `删除会话「${c.title || "新对话"}」？`,
                                        okText: "删除",
                                        okButtonProps: { danger: true },
                                        cancelText: "取消",
                                        onOk: () => handleDeleteConv(c.id),
                                    });
                                }}
                            >
                                🗑
                            </button>
                        </div>
                    ))}
                </div>
            </aside>

            {/* 主聊天区 */}
            <div className="app">
                <div className="bg-glow" aria-hidden="true" />
                <header className="header">
                    <div className="title">
                        <div>
                            <h1>多模型流式问答</h1>
                            <p>打字机效果 · 会话持久化（MySQL）</p>
                        </div>
                    </div>
                    <div className="header-actions">
                        <button
                            className="btn"
                            onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
                            title="切换亮色 / 暗色主题"
                        >
                            {theme === "light" ? "🌙 " : "☀️ "}
                        </button>
                        <select
                            className="btn select"
                            value={provider}
                            onChange={(e) => setProvider(e.target.value)}
                            title="选择模型供应商"
                        >
                            <option value="">默认模型</option>
                            {providers.map((p) => (
                                <option key={p.id} value={p.id}>
                                    {p.id}（{p.model}）
                                </option>
                            ))}
                        </select>
                        <button className="btn" onClick={() => setShowSettings((v) => !v)}>
                            ⚙️ 设置
                        </button>
                        {currentConvId && (
                            <button className="btn ghost" onClick={handleClear}>
                                清空
                            </button>
                        )}
                    </div>
                </header>

                {error && (
                    <div className="error-bar">
                        ⚠️ {error}
                        <button className="close" onClick={() => setError(null)}>
                            ×
                        </button>
                    </div>
                )}

                {showSettings && <SettingsPanel settings={settings} setSettings={setSettings} />}

                <main className="messages" ref={messagesContainerRef} onScroll={handleMessagesScroll}>
                    {messages.length === 0 && (
                        <div className="empty">
                            <div className="empty-orb">✦</div>
                            开始和 AI 对话吧 👋
                            <br />
                            在下方输入问题，回答会逐字"打字"显示出来。
                        </div>
                    )}

                    {messages.map((m, i) => (
                        <div key={i} className={`msg ${m.role}`}>
                            <div className="avatar">{m.role === "user" ? "🧑" : "🤖"}</div>
                            <div className="bubble-wrap">
                                <div className="bubble">
                                    {m.role === "assistant" ? (
                                        m.streaming ? (
                                            m.content === "" ? (
                                                <span className="thinking">
                                                    <span className="spinner" aria-hidden="true" />
                                                    思考中…
                                                </span>
                                            ) : (
                                                <>
                                                    {/* 流式进行中也用 markdown 渲染，让代码块/列表实时排版（不再当纯文本） */}
                                                    <div
                                                        className="md streaming-md"
                                                        dangerouslySetInnerHTML={{
                                                            __html: renderMarkdown(m.content, false),
                                                        }}
                                                    />
                                                    {genPaused && (
                                                        <span className="thinking">
                                                            <span className="spinner" aria-hidden="true" />
                                                            思考中…
                                                        </span>
                                                    )}
                                                </>
                                            )
                                        ) : (
                                            <div
                                                className="md"
                                                dangerouslySetInnerHTML={{ __html: renderMarkdown(m.content) }}
                                            />
                                        )
                                    ) : (
                                        <span className="text">{m.content}</span>
                                    )}
                                    {m.streaming && m.content !== "" && (
                                        <span className="cursor blink">▍</span>
                                    )}
                                </div>

                                {/* 回答/问题下方：模型标签 + 复制按钮（用户问题也可复制） */}
                                {!m.streaming && m.content && (
                                    <div className="msg-actions">
                                        {m.role === "assistant" && m.model && (
                                            <span className="model-tag">由 {m.model} 生成</span>
                                        )}
                                        {m.stopped && <span className="model-tag stopped">已停止</span>}
                                        {m.stopped && i === messages.length - 1 && (
                                            <button
                                                className="copy-btn continue"
                                                onClick={() => handleContinue(i)}
                                                title="从停止处继续生成"
                                            >
                                                ⏵ 继续
                                            </button>
                                        )}
                                        <button
                                            className="copy-btn"
                                            onClick={() => handleCopy(m.content)}
                                            title="复制内容"
                                        >
                                            📋 复制
                                        </button>
                                    </div>
                                )}
                            </div>

                            {/* 每条消息悬停时出现删除按钮 */}
                            {!m.streaming && (
                                <button
                                    className="msg-del"
                                    title="删除这条消息"
                                    onClick={() => handleDeleteMessage(i)}
                                >
                                    🗑
                                </button>
                            )}
                        </div>
                    ))}
                </main>

                <footer className="composer">
                    <textarea
                        className="input"
                        placeholder="输入你的问题，Enter 发送，Shift+Enter 换行…"
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        onKeyDown={onKeyDown}
                        rows={2}
                    />
                    {loading ? (
                        <button className="btn primary stop" onClick={handleStop}>
                            ⏹ 停止回答
                        </button>
                    ) : (
                        <button
                            className="btn primary send"
                            onClick={handleSend}
                            disabled={!input.trim()}
                        >
                            发送
                        </button>
                    )}
                </footer>
            </div>
        </div>
    );
}

// 设置面板：系统提示词 + 控制参数（temperature / max_tokens / top_p / 惩罚项）。
function SettingsPanel({ settings, setSettings }) {
    const update = (key) => (e) => {
        const v = e.target.value;
        const numKeys = [
            "temperature",
            "max_tokens",
            "top_p",
            "presence_penalty",
            "frequency_penalty",
        ];
        setSettings((prev) => {
            let val;
            if (numKeys.includes(key)) {
                // 清空或非数字 -> 回退到默认值，避免发送 0 触发后端 max_tokens>0 / top_p>0 校验（422）。
                val = v === "" || Number.isNaN(Number(v)) ? DEFAULT_SETTINGS[key] : Number(v);
            } else {
                val = v;
            }
            return { ...prev, [key]: val };
        });
    };

    return (
        <div className="settings">
            <label className="field">
                <span>系统提示词（System Prompt）</span>
                <textarea
                    rows={3}
                    value={settings.system_prompt}
                    onChange={update("system_prompt")}
                    placeholder="定义 AI 的角色与行为边界…"
                />
            </label>

            <div className="grid">
                <label className="field">
                    <span>温度 temperature（0~2）</span>
                    <input type="number" step="0.1" min="0" max="2" value={settings.temperature} onChange={update("temperature")} />
                </label>
                <label className="field">
                    <span>最大 token max_tokens</span>
                    <input type="number" step="1" min="1" max="8192" value={settings.max_tokens} onChange={update("max_tokens")} />
                </label>
                <label className="field">
                    <span>核采样 top_p（0~1）</span>
                    <input type="number" step="0.05" min="0" max="1" value={settings.top_p} onChange={update("top_p")} />
                </label>
                <label className="field">
                    <span>存在惩罚 presence_penalty</span>
                    <input type="number" step="0.1" min="-2" max="2" value={settings.presence_penalty} onChange={update("presence_penalty")} />
                </label>
                <label className="field">
                    <span>频率惩罚 frequency_penalty</span>
                    <input type="number" step="0.1" min="-2" max="2" value={settings.frequency_penalty} onChange={update("frequency_penalty")} />
                </label>
            </div>
            <p className="hint">
                提示：温度越高越发散/有创意，越低越确定；top_p 控制候选词范围。修改后立即对下一次问答生效。
            </p>
        </div>
    );
}
