import { useCallback, useEffect, useState } from "react";
import { getJson, send } from "../api.js";
import { RATINGS, stepName } from "../chat/Message.jsx";
import { day, dollars, number, time } from "../format.jsx";
import { Bars, Days } from "./Charts.jsx";
import Conversation from "./Conversation.jsx";
import "./dashboard.css";

const RANGES = [[1, "24 hours"], [7, "7 days"], [30, "30 days"], [90, "90 days"]];
const HUMAN = "#008069";
const AI = "#6a4ce2";
const compact = (v) => new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(v);
const seconds = (ms) => `${(ms / 1000).toFixed(1)}s`;

const sentimentRows = (rows) =>
  RATINGS.map(([value, face, label]) => ({ label: `${face} ${label}`, count: rows.find((r) => r.label === value)?.count ?? 0 }));

/** The API leaves out days with no activity. Add them back so gaps are visible. */
function everyDay(rows, days) {
  const byDay = new Map(rows.map((r) => [r.day, r]));
  return Array.from({ length: days + 1 }, (_, i) => {
    const key = new Date(Date.now() - (days - i) * 86400000).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    return byDay.get(key) ?? { day: key, tokens: 0, cost_usd: 0 };
  });
}

function Login({ onDone }) {
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setProblem("");
    try {
      await send("POST", "/admin/login", { password });
      onDone();
    } catch (error) {
      setProblem(error.message);
      setBusy(false);
    }
  }

  return (
    <div className="dash login">
      <form onSubmit={submit}>
        <h1>Assistant dashboard</h1>
        <p>For the Alumnx team. Sign in to see questions, feedback and costs.</p>
        <label htmlFor="password">Password</label>
        <input id="password" type="password" autoComplete="current-password" required autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
        {problem && <p className="problem" role="alert">{problem}</p>}
        <button className="solid" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <a href="/">Back to the chat</a>
      </form>
    </div>
  );
}

function Totals({ totals }) {
  const perQuestion = totals.queries ? totals.cost_usd / totals.queries : 0;
  const items = [
    ["Conversations", number(totals.conversations)],
    ["Questions", number(totals.queries)],
    ["Tokens in", compact(totals.input_tokens)],
    ["Tokens out", compact(totals.output_tokens)],
    ["Total cost", dollars(totals.cost_usd)],
    ["Cost per question", dollars(perQuestion)],
    ["Failed steps", number(totals.errors)],
  ];
  return (
    <dl className="totals">
      {items.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
    </dl>
  );
}

function Sentiment({ data }) {
  const { both_known: both, same } = data.agreement;
  return (
    <section>
      <h2>How people feel about the replies</h2>
      <div className="split">
        <div>
          <h3><i className="key" style={{ background: HUMAN }} />Human feedback</h3>
          <p className="note">Rated by the person in the chat.</p>
          <Bars rows={sentimentRows(data.human)} color={HUMAN} empty="Nobody has rated a reply in this period." />
        </div>
        <div>
          <h3><i className="key" style={{ background: AI }} />AI-evaluated</h3>
          <p className="note">Estimated by the model, only for replies nobody rated.</p>
          <Bars rows={sentimentRows(data.ai)} color={AI} empty="No unrated replies in this period." />
        </div>
      </div>
      {both > 0 && <p className="note">The AI estimate agreed with the person on {same} of {both} rated {both === 1 ? "reply" : "replies"}.</p>}
    </section>
  );
}

function Steps({ steps }) {
  return (
    <div className="scroll">
      <table className="data">
        <thead>
          <tr><th>Step</th><th>Runs</th><th>Tokens</th><th>Cost</th><th>Typical time</th><th>Slowest 5%</th><th>Failed</th></tr>
        </thead>
        <tbody>
          {steps.map((s) => (
            <tr key={s.step}>
              <td>{stepName(s.step)}</td>
              <td>{number(s.calls)}</td>
              <td>{s.tokens ? number(s.tokens) : "–"}</td>
              <td>{s.cost_usd ? dollars(s.cost_usd) : "–"}</td>
              <td>{seconds(s.median_ms)}</td>
              <td>{seconds(s.p95_ms)}</td>
              <td>{s.errors || "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Conversations({ rows }) {
  if (!rows.length) return <p className="empty">No conversations in this period.</p>;
  return (
    <div className="scroll">
      <table className="data">
        <thead>
          <tr><th>Conversation</th><th>Last active</th><th>Questions</th><th>Tokens in</th><th>Tokens out</th><th>Cost</th><th className="left">Sentiment</th></tr>
        </thead>
        <tbody>
          {rows.map((c) => {
            const rating = RATINGS.find(([value]) => value === c.sentiment);
            return (
              <tr key={c.id}>
                <td className="title"><a href={`#${c.id}`}>{c.title}</a></td>
                <td>{day(c.updated_at)}, {time(c.updated_at)}</td>
                <td>{number(c.queries)}</td>
                <td>{number(c.input_tokens)}</td>
                <td>{number(c.output_tokens)}</td>
                <td>{dollars(c.cost_usd)}</td>
                <td className="left">
                  {rating ? <>{rating[1]} {rating[2]} <span className={`by ${c.source}`}>{c.source === "human" ? "Human" : "AI"}</span></> : "–"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Overview({ data, days }) {
  const daily = everyDay(data.daily, days);
  return (
    <>
      <Totals totals={data.totals} />
      <Sentiment data={data} />
      <div className="pair">
        <section>
          <h2>What people ask about</h2>
          <Bars rows={data.question_types} color={AI} empty="No questions in this period." />
          <p className="note">Question types are assigned by the model.</p>
        </section>
        <section>
          <h2>Questions we couldn't answer</h2>
          {data.unanswered.length ? (
            <ul className="gaps">
              {data.unanswered.map((q) => <li key={q.id}><span>{q.question}</span><small>{day(q.created_at)}</small></li>)}
            </ul>
          ) : (
            <p className="empty">Every question in this period had an answer.</p>
          )}
          <p className="note">Add these to the Knowledge Base to close the gap.</p>
        </section>
      </div>
      <section>
        <h2>Usage by day</h2>
        <div className="split">
          <Days title="Tokens" rows={daily} field="tokens" format={number} axis={compact} />
          <Days title="Cost" rows={daily} field="cost_usd" format={dollars} axis={(v) => `$${+v.toPrecision(2)}`} />
        </div>
        <details>
          <summary>Show as a table</summary>
          <div className="scroll">
            <table className="data">
              <thead><tr><th>Day</th><th>Tokens</th><th>Cost</th></tr></thead>
              <tbody>{data.daily.map((d) => <tr key={d.day}><td>{day(`${d.day}T00:00:00`)}</td><td>{number(d.tokens)}</td><td>{dollars(d.cost_usd)}</td></tr>)}</tbody>
            </table>
          </div>
        </details>
      </section>
      <section>
        <h2>Where the time and money go</h2>
        <Steps steps={data.steps} />
      </section>
      <section>
        <h2>Conversations</h2>
        <Conversations rows={data.conversations} />
        {data.conversations.length === 50 && <p className="note">Showing the latest 50.</p>}
      </section>
    </>
  );
}

const openChat = () => location.hash.slice(1);

export default function Dashboard() {
  const [days, setDays] = useState(7);
  const [data, setData] = useState(null); // { days, ...summary }
  const [signedOut, setSignedOut] = useState(false);
  const [busy, setBusy] = useState(true);
  const [problem, setProblem] = useState("");
  const [chat, setChat] = useState(openChat);

  const load = useCallback(async (range) => {
    setBusy(true);
    setProblem("");
    try {
      setData({ days: range, ...(await getJson(`/admin/summary?days=${range}`)) });
      setSignedOut(false);
    } catch (e) {
      if (e.status === 401) setSignedOut(true);
      else setProblem(e.message);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => { load(days); }, [days, load]);
  useEffect(() => {
    document.title = "Assistant dashboard | Alumnx AI Labs";
    const onHash = () => { setChat(openChat()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  async function signOut() {
    try {
      await send("POST", "/admin/logout");
      setData(null);
      setSignedOut(true);
    } catch (e) {
      setProblem(e.message);
    }
  }

  if (signedOut) return <Login onDone={() => load(days)} />;
  return (
    <div className="dash">
      <div className="bar">
        <h1>Assistant dashboard</h1>
        <a href="/">Open chat</a>
        <button onClick={signOut}>Sign out</button>
      </div>
      <div className="page">
        {problem && <p className="problem" role="alert">{problem}</p>}
        {chat ? (
          <Conversation key={chat} id={chat} onSignedOut={() => setSignedOut(true)} />
        ) : (
          <>
            <div className="filters">
              <div role="group" aria-label="Period">
                {RANGES.map(([value, label]) => <button key={value} aria-pressed={days === value} onClick={() => setDays(value)}>{label}</button>)}
              </div>
              <button onClick={() => load(days)} disabled={busy}>{busy ? "Loading…" : "Refresh"}</button>
            </div>
            {data && <div className={busy ? "content stale" : "content"} aria-busy={busy}><Overview data={data} days={data.days} /></div>}
            {!data && busy && <p className="empty">Loading the latest numbers. New replies are being labelled first, so this can take a few seconds.</p>}
          </>
        )}
      </div>
    </div>
  );
}
