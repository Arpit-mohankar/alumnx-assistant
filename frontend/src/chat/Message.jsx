import { useState } from "react";
import { getJson, send } from "../api.js";
import { dollars, number, RichText, time } from "../format.jsx";
import Icon from "./Icon.jsx";

export const RATINGS = [
  ["happy", "😊", "Happy"],
  ["neutral", "😐", "Neutral"],
  ["not_happy", "🙁", "Not happy"],
];

function JobCard({ job }) {
  const facts = [job.locations.join(" · ") || "Location not stated", job.experience, job.mode].filter(Boolean);
  return (
    <li className="job">
      <div className="job-title">
        <Icon name="job" size={18} />
        <div>
          <strong>{job.title}</strong>
          {job.company && <span>{job.company}</span>}
        </div>
      </div>
      <p className="job-facts">{facts.join(" | ")}</p>
      {job.reason && <p>{job.reason}</p>}
      {job.missing_skills.length > 0 && <p className="job-gap">To strengthen: {job.missing_skills.join(", ")}</p>}
      <a href={job.url} target="_blank" rel="noreferrer">
        View job<span className="hidden">: {job.title}</span>
      </a>
    </li>
  );
}

const STEP_NAMES = {
  agent_decide: "Understand question",
  agent_answer: "Write answer",
  embed_query: "Prepare search",
  search_kb: "Search Knowledge Base",
  jobs_portal: "Search Alumnx Jobs",
  filter_jobs: "Filter jobs",
  rank_jobs: "Rank jobs",
  read_resume: "Read resume",
  check_reply: "Check reply",
  classify: "Label for analytics",
  find_private: "Find personal details to hide",
  embed_kb: "Load Knowledge Base",
};
export const stepName = (step) => STEP_NAMES[step] ?? step;

export function Steps({ steps, showTime = true, describe }) {
  return (
    <div className="steps">
      <table>
        <thead>
          <tr>
            <th>Step</th>
            {showTime && <th>Time</th>}
            <th>In</th>
            <th>Out</th>
            <th>Cost</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((s, i) => (
            <tr key={i}>
              <td>
                {stepName(s.step)}
                {s.error && " (failed)"}
                {describe && <small>{describe(s)}</small>}
              </td>
              {showTime && <td>{(s.duration_ms / 1000).toFixed(1)}s</td>}
              <td>{s.model ? number(s.input_tokens) : "–"}</td>
              <td>{s.model ? number(s.output_tokens + s.thinking_tokens) : "–"}</td>
              <td>{s.model ? dollars(s.cost_usd) : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ReplyFooter({ message }) {
  const [rating, setRating] = useState(message.rating);
  const [steps, setSteps] = useState(null);
  const [problem, setProblem] = useState("");

  async function rate(value) {
    const before = rating;
    setRating(value);
    setProblem("");
    try {
      await send("PUT", `/messages/${message.id}/feedback`, { rating: value });
    } catch (e) {
      setRating(before);
      setProblem(e.message);
    }
  }

  async function toggleSteps() {
    setProblem("");
    if (steps) return setSteps(null);
    try {
      setSteps(await getJson(`/messages/${message.id}/trace`));
    } catch (e) {
      setProblem(e.message);
    }
  }

  return (
    <>
      <div className="reply-footer">
        <div role="group" aria-label="How was this reply?" className="ratings">
          {RATINGS.map(([value, face, label]) => (
            <button key={value} aria-pressed={rating === value} aria-label={label} title={label} onClick={() => rate(value)}>
              {face}
            </button>
          ))}
        </div>
        <button className="usage-link" aria-expanded={Boolean(steps)} onClick={toggleSteps}>
          {number(message.tokens)} tokens · {dollars(message.cost_usd)}
        </button>
      </div>
      {steps && <Steps steps={steps} />}
      {problem && <p className="problem" role="alert">{problem}</p>}
    </>
  );
}

/** `footer` replaces the rating buttons, so the dashboard can show a chat without changing it. */
export default function Message({ message, footer }) {
  const fromUser = message.role === "user";
  return (
    <article className={fromUser ? "bubble user" : "bubble"} aria-label={fromUser ? "You" : "Assistant"}>
      {fromUser ? <p className="plain">{message.content}</p> : <RichText text={message.content} />}
      {message.jobs?.length > 0 && <ul className="jobs">{message.jobs.map((job) => <JobCard key={job.id} job={job} />)}</ul>}
      {message.citations?.length > 0 && (
        <details className="sources">
          <summary>{message.citations.length === 1 ? "1 source" : `${message.citations.length} sources`}</summary>
          <ol>
            {message.citations.map((c) => (
              <li key={c.id}>{c.title}</li>
            ))}
          </ol>
        </details>
      )}
      <span className="time">
        {time(message.created_at)}
        {fromUser && message.id && <Icon name="ticks" size={16} />}
      </span>
      {!fromUser && (footer ?? <ReplyFooter message={message} />)}
    </article>
  );
}
