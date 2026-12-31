import { useEffect, useState } from "react";
import { getJson } from "../api.js";
import Message, { RATINGS, stepName, Steps } from "../chat/Message.jsx";
import { dollars, number } from "../format.jsx";

const ratingText = (value) => {
  const found = RATINGS.find(([v]) => v === value);
  return found ? `${found[1]} ${found[2]}` : null;
};

/** What a step did, in words: which sections were found, how many jobs were left, and so on. */
function describe({ detail: d, error }) {
  const parts = [];
  if (error) parts.push(error);
  if (d.query) parts.push(`“${d.query}”`);
  if (d.chunks) parts.push(d.chunks.join(", "));
  if (d.searches) parts.push(d.searches.join(", "));
  if (d.found !== undefined) parts.push(`${d.found} jobs found`);
  if (d.before !== undefined) parts.push(`${d.before} jobs in, ${d.after} kept`);
  if (d.citations_kept !== undefined) parts.push(`${d.citations_kept} sources kept, ${d.citations_dropped} dropped`);
  if (d.batch_size) parts.push(`shared across ${d.batch_size} replies`);
  if (d.retries) parts.push(`${d.retries} retries`);
  if (d.tokens_estimated) parts.push("tokens estimated");
  return parts.join(" · ");
}

function ReviewFooter({ message }) {
  const [steps, setSteps] = useState(null);
  const [problem, setProblem] = useState("");
  const label = message.analysis;

  async function toggle() {
    if (steps) return setSteps(null);
    setProblem("");
    try {
      setSteps(await getJson(`/messages/${message.id}/trace`));
    } catch (e) {
      setProblem(e.message);
    }
  }

  return (
    <>
      <ul className="labels">
        <li><span className="by human">Human</span> {ratingText(message.rating) ?? "Not rated"}</li>
        <li><span className="by ai">AI</span> {label ? ratingText(label.sentiment) : "Not labelled yet"}</li>
        {label && <li>{label.question_type}</li>}
        {label?.unanswered && <li className="gap">No answer in the Knowledge Base</li>}
      </ul>
      <button className="usage-link" aria-expanded={Boolean(steps)} onClick={toggle}>
        {number(message.tokens)} tokens · {dollars(message.cost_usd)} · {steps ? "hide steps" : "show steps"}
      </button>
      {steps && <Steps steps={steps} describe={describe} />}
      {problem && <p className="problem" role="alert">{problem}</p>}
    </>
  );
}

export default function Conversation({ id, onSignedOut }) {
  const [chat, setChat] = useState(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let current = true;
    getJson(`/admin/conversations/${encodeURIComponent(id)}`)
      .then((c) => current && setChat(c))
      .catch((e) => current && (e.status === 401 ? onSignedOut() : setProblem(e.message)));
    return () => { current = false; };
  }, [id]);

  const total = chat?.usage.reduce((sum, u) => sum + u.cost_usd, 0);
  return (
    <>
      <a className="up" href="#">← All conversations</a>
      {problem && <p className="problem" role="alert">{problem}</p>}
      {!chat && !problem && <p className="empty">Loading the conversation…</p>}
      {chat && (
        <div className="review">
          <section>
            <h2>{chat.title}</h2>
            <div className="transcript">
              {chat.messages.map((m) => <Message key={m.id} message={m} footer={<ReviewFooter message={m} />} />)}
            </div>
          </section>
          <section>
            <h2>Cost of this conversation</h2>
            <p className="big">{dollars(total)}</p>
            <table className="data">
              <thead><tr><th>Step</th><th>In</th><th>Out</th><th>Cost</th></tr></thead>
              <tbody>
                {chat.usage.map((u, i) => (
                  <tr key={i}>
                    <td>{stepName(u.step)}</td>
                    <td>{number(u.input_tokens)}</td>
                    <td>{number(u.output_tokens + (u.thinking_tokens ?? 0))}</td>
                    <td>{dollars(u.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      )}
    </>
  );
}
