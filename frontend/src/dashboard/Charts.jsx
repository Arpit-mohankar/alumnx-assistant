import { useState } from "react";
import { number } from "../format.jsx";

/** Horizontal bars with the count and share written beside each one. */
export function Bars({ rows, color, empty }) {
  const total = rows.reduce((sum, r) => sum + r.count, 0);
  if (!total) return <p className="empty">{empty}</p>;
  const largest = Math.max(...rows.map((r) => r.count));
  return (
    <table className="bars">
      <thead className="hidden">
        <tr><th>Name</th><th>Bar</th><th>Count</th><th>Share</th></tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.label}>
            <th scope="row">{r.label}</th>
            <td className="track">
              {r.count > 0 && <i style={{ width: `${(100 * r.count) / largest}%`, background: color }} />}
            </td>
            <td>{number(r.count)}</td>
            <td className="share">{Math.round((100 * r.count) / total)}%</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function niceMax(value) {
  if (value <= 0) return 1;
  const unit = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 4, 5, 10].find((n) => n * unit >= value) * unit;
}

const shortDay = (d) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/** One column per day. Hover, tap or use the arrow keys to read a day. */
export function Days({ title, rows, field, format, axis = format }) {
  const [active, setActive] = useState(null);
  const top = niceMax(Math.max(...rows.map((r) => r[field])));
  const shown = active === null ? null : rows[Math.min(active, rows.length - 1)];
  const total = rows.reduce((sum, r) => sum + r[field], 0);

  function onKeyDown(e) {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    setActive((i) => Math.max(0, Math.min(rows.length - 1, (i ?? rows.length - 1) + step)));
  }

  return (
    <figure className="days">
      <figcaption>
        <h3>{title}</h3>
        <output>
          <strong>{format(shown ? shown[field] : total)}</strong> {shown ? shortDay(shown.day) : "in total"}
        </output>
      </figcaption>
      <div className="plot">
        <div className="scale" aria-hidden="true">
          {[top, top / 2, 0].map((v) => <span key={v}>{v ? axis(v) : "0"}</span>)}
        </div>
        <div
          className="columns"
          tabIndex={0}
          role="group"
          aria-label={`${title}. Use the left and right arrow keys to read each day.`}
          onKeyDown={onKeyDown}
          onFocus={() => setActive((i) => i ?? rows.length - 1)}
          onBlur={() => setActive(null)}
          onPointerLeave={() => setActive(null)}
        >
          {rows.map((r, i) => (
            <div key={r.day} className={i === active ? "on" : undefined} onPointerEnter={() => setActive(i)} onPointerDown={() => setActive(i)}>
              {r[field] > 0 && <i style={{ height: `max(2px, ${(100 * r[field]) / top}%)` }} />}
            </div>
          ))}
        </div>
      </div>
      <div className="ends" aria-hidden="true">
        <span>{shortDay(rows[0].day)}</span>
        <span>{shortDay(rows.at(-1).day)}</span>
      </div>
    </figure>
  );
}
