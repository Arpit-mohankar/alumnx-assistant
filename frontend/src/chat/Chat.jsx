import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { getJson, send, stream } from "../api.js";
import { day, dollars, number } from "../format.jsx";
import Icon from "./Icon.jsx";
import Message, { Steps } from "./Message.jsx";
import "./chat.css";

const STARTERS = [
  "What programs do you offer?",
  "When does the next cohort start?",
  "What does a Forward Deployed Engineer do?",
  "Find AI engineer jobs in India",
];
const chatInUrl = () => location.hash.slice(1) || null;

export default function Chat() {
  const [chats, setChats] = useState([]);
  const [resume, setResume] = useState(null);
  const [chatId, setChatId] = useState(chatInUrl);
  const [messages, setMessages] = useState([]);
  const [status, setStatus] = useState(""); // what the assistant is doing; empty when idle
  const [problem, setProblem] = useState("");
  const [text, setText] = useState("");
  const [showList, setShowList] = useState(false); // phones show the list or the chat, not both
  const [usage, setUsage] = useState(null);
  const end = useRef(null);
  const input = useRef(null);
  const file = useRef(null);
  const uploadDialog = useRef(null);
  const usageDialog = useRef(null);
  const deleteDialog = useRef(null);
  const shownChat = useRef(null); // the chat whose messages are on screen

  const refresh = useCallback(async () => {
    const me = await getJson("/me");
    setChats(me.conversations);
    setResume(me.resume);
  }, []);

  useEffect(() => {
    refresh().catch((e) => setProblem(e.message));
    const onHash = () => setChatId(chatInUrl());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, [refresh]);

  useEffect(() => {
    if (chatId === shownChat.current) return;
    shownChat.current = chatId;
    setMessages([]);
    setProblem("");
    if (!chatId) return;
    getJson(`/conversations/${chatId}`)
      .then((chat) => shownChat.current === chatId && setMessages(chat.messages))
      .catch((e) => {
        if (shownChat.current !== chatId) return;
        if (e.status === 404 || e.status === 401 || e.status === 422) open(null);
        else setProblem(e.message);
      });
  }, [chatId]);

  useEffect(() => {
    // Show the start of a long reply, such as a list of jobs. Otherwise stay at the newest message.
    const list = end.current.parentElement;
    const last = [...list.querySelectorAll(".bubble")].at(-1);
    const isLong = !status && last && last.offsetHeight > list.clientHeight;
    (isLong ? last : end.current).scrollIntoView({ block: isLong ? "start" : "end" });
  }, [messages, status, problem]);

  function open(id) {
    history.replaceState(null, "", id ? `#${id}` : location.pathname);
    setChatId(id);
    setShowList(false);
  }

  async function run(path, body, draft, onRejected) {
    setMessages((list) => [...list, { role: "user", content: draft, created_at: new Date().toISOString() }]);
    setProblem("");
    setStatus("typing…");
    let accepted = false;
    try {
      await stream(path, body, (kind, data) => {
        if (kind === "start") {
          accepted = true;
          shownChat.current = data.conversation_id;
          open(data.conversation_id);
          setMessages((list) => [...list.slice(0, -1), data.message]);
        } else if (kind === "status") setStatus(data);
        else if (kind === "reply") {
          setMessages((list) => [...list, data]);
          setStatus("");
        } else if (kind === "error") setProblem(data);
      });
    } catch (e) {
      setProblem(e.message);
      if (!accepted) {
        setMessages((list) => list.slice(0, -1));
        onRejected?.();
      }
    }
    setStatus("");
    refresh().catch(() => {});
  }

  function ask(question) {
    const trimmed = question.trim();
    if (!trimmed || status) return;
    setText("");
    run("/chat", { text: trimmed, conversation_id: chatId }, trimmed, () => setText(trimmed));
    input.current?.focus();
  }

  function upload(event) {
    const [chosen] = event.target.files;
    event.target.value = "";
    if (!chosen) return;
    if (chosen.size > 4 * 1024 * 1024) return setProblem("That file is over 4 MB. Please choose a smaller PDF or Word file.");
    const form = new FormData();
    form.append("file", chosen);
    if (chatId) form.append("conversation_id", chatId);
    run("/resume", form, "📄 Resume uploaded");
  }

  async function showUsage() {
    try {
      setUsage(await getJson(`/conversations/${chatId}/usage`));
      usageDialog.current.showModal();
    } catch (e) {
      setProblem(e.message);
    }
  }

  async function remove(path) {
    deleteDialog.current.close();
    try {
      await send("DELETE", path);
      open(null);
      await refresh();
    } catch (e) {
      setProblem(e.message);
    }
  }

  const closeMenu = (event) => event.currentTarget.closest("details").removeAttribute("open");
  const total = usage?.reduce((sum, s) => ({ tokens: sum.tokens + s.input_tokens + s.output_tokens + s.thinking_tokens, cost: sum.cost + s.cost_usd }), { tokens: 0, cost: 0 });

  return (
    <div className={showList ? "app list-open" : "app"}>
      <aside>
        <header>
          <h2>Chats</h2>
          <button className="icon" aria-label="New chat" title="New chat" disabled={Boolean(status)} onClick={() => open(null)}>
            <Icon name="plus" />
          </button>
        </header>
        <nav aria-label="Previous chats">
          {chats.length === 0 && <p className="hint">Your chats will be saved here.</p>}
          {chats.map((chat) => (
            <button key={chat.id} disabled={Boolean(status)} aria-current={chat.id === chatId || undefined} onClick={() => open(chat.id)}>
              <span>{chat.title}</span>
              <small>{day(chat.updated_at)}</small>
            </button>
          ))}
        </nav>
        {resume && (
          <p className="resume-note">
            Resume on file: {resume.title}, {resume.years} yrs
          </p>
        )}
        <a className="dashboard-link" href="/dashboard">
          <Icon name="chart" size={20} />
          <span>Team dashboard</span>
        </a>
      </aside>

      <main>
        <header>
          <button className="icon back" aria-label="Show chats" onClick={() => setShowList(true)}>
            <Icon name="back" />
          </button>
          <span className="avatar" aria-hidden="true">A</span>
          <div className="who">
            <h1>Alumnx AI Labs Assistant</h1>
            <small>{status ? "typing…" : "online"}</small>
          </div>
          <details className="menu">
            <summary aria-label="Menu" className="icon">
              <Icon name="menu" />
            </summary>
            <div>
              <button disabled={!chatId} onClick={(e) => (closeMenu(e), showUsage())}>Tokens and cost</button>
              <button disabled={Boolean(status)} onClick={(e) => (closeMenu(e), deleteDialog.current.showModal())}>Delete…</button>
              <a href="/dashboard">Team dashboard</a>
            </div>
          </details>
        </header>

        <section className="messages" aria-live="polite" aria-label="Messages">
          {messages.length === 0 && !chatId && (
            <div className="welcome">
              <p>Hi! Ask me about Alumnx programs and careers, or attach your resume to find matching jobs.</p>
              {STARTERS.map((q) => (
                <button key={q} disabled={Boolean(status)} onClick={() => ask(q)}>{q}</button>
              ))}
              <small>Chats appear on a public dashboard with personal details hidden. Please don't share private information.</small>
            </div>
          )}
          {messages.map((message, i) => {
            const label = day(message.created_at);
            const isNewDay = i === 0 || day(messages[i - 1].created_at) !== label;
            return (
              <Fragment key={message.id ?? "sending"}>
                {isNewDay && <p className="chip">{label}</p>}
                <Message message={message} />
              </Fragment>
            );
          })}
          {status && (
            <div className="bubble working">
              <i /><i /><i />
              {status !== "typing…" && <span>{status}</span>}
            </div>
          )}
          {problem && <p className="chip problem" role="alert">{problem}</p>}
          <div ref={end} />
        </section>

        <form onSubmit={(e) => (e.preventDefault(), ask(text))}>
          <div className="field">
            <textarea
              ref={input}
              rows={1}
              maxLength={2000}
              value={text}
              placeholder="Type a message"
              aria-label="Message"
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  ask(text);
                }
              }}
            />
            <button type="button" className="icon" aria-label="Attach resume" title="Attach resume" disabled={Boolean(status)} onClick={() => uploadDialog.current.showModal()}>
              <Icon name="attach" />
            </button>
          </div>
          <button className="send" aria-label="Send" disabled={!text.trim() || Boolean(status)}>
            <Icon name="send" />
          </button>
        </form>
      </main>

      <input ref={file} type="file" hidden accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={upload} />

      <dialog ref={uploadDialog} aria-labelledby="upload-title">
        <h2 id="upload-title">Upload your resume</h2>
        <ul>
          <li>PDF or Word (.docx), up to 4 MB.</li>
          <li>The file is not saved. We keep a short profile: skills, experience, education and location.</li>
          <li>We remove your email, phone number, links and name where we can find them before AI reads the rest.</li>
          <li>Your job matches appear on a public dashboard, without your name or contact details.</li>
          <li>The hunt organisers can see the text sent to the AI, so please use a sample resume if yours is confidential.</li>
        </ul>
        <div className="actions">
          <button onClick={() => uploadDialog.current.close()}>Cancel</button>
          <button className="primary" onClick={() => (uploadDialog.current.close(), file.current.click())}>Choose file</button>
        </div>
      </dialog>

      <dialog ref={usageDialog} aria-labelledby="usage-title">
        <h2 id="usage-title">Tokens and cost for this chat</h2>
        {total && <p>{number(total.tokens)} tokens, about {dollars(total.cost)}</p>}
        {usage && <Steps steps={usage} showTime={false} />}
        <div className="actions">
          <button className="primary" onClick={() => usageDialog.current.close()}>Close</button>
        </div>
      </dialog>

      <dialog ref={deleteDialog} aria-labelledby="delete-title">
        <h2 id="delete-title">What should be deleted?</h2>
        <p>This cannot be undone.</p>
        <div className="actions stacked">
          {chatId && <button className="danger" onClick={() => remove(`/conversations/${chatId}`)}>Delete this chat</button>}
          <button className="danger" onClick={() => remove("/me")}>Delete all my chats and resume profile</button>
          <button onClick={() => deleteDialog.current.close()}>Cancel</button>
        </div>
      </dialog>
    </div>
  );
}
