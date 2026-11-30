import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

// ---------- data loading hook
export function useApi(fn, deps = []) {
  const [state, setState] = useState({ data: null, loading: true, error: null });
  const alive = useRef(true);
  const run = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: null }));
    fn()
      .then((data) => alive.current && setState({ data, loading: false, error: null }))
      .catch((error) => alive.current && setState({ data: null, loading: false, error }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    alive.current = true;
    run();
    return () => { alive.current = false; };
  }, [run]);
  return { ...state, reload: run };
}

// ---------- formatting
export const money = (v) => (v == null ? "-" : "\u20B9" + Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 }));
export const num = (v) => (v == null ? "-" : Number(v).toLocaleString("en-IN"));

// ---------- shared app data (stores + medicines) and toasts
const AppCtx = createContext({ stores: [], medicines: [], toast: () => {} });
export const useApp = () => useContext(AppCtx);
export { AppCtx };

// ---------- small components
export function Card({ title, right, children, className = "" }) {
  return (
    <section className={"card " + className}>
      {(title || right) && (
        <header className="card-head">
          <h3>{title}</h3>
          <div>{right}</div>
        </header>
      )}
      {children}
    </section>
  );
}

export function Kpi({ label, value, hint, tone = "" }) {
  return (
    <div className={"kpi " + tone}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {hint && <div className="kpi-hint">{hint}</div>}
    </div>
  );
}

export function Badge({ tone = "grey", children }) {
  return <span className={"badge " + tone}>{children}</span>;
}

export const severityTone = { critical: "red", high: "orange", medium: "yellow", low: "grey" };

export function expiryBadge(days) {
  if (days < 0) return <Badge tone="red">Expired {-days}d ago</Badge>;
  if (days <= 30) return <Badge tone="orange">{days}d left</Badge>;
  if (days <= 60) return <Badge tone="yellow">{days}d left</Badge>;
  return <Badge tone="green">{days}d left</Badge>;
}

export function Loading({ text = "Loading..." }) {
  return <div className="state loading"><span className="spinner" /> {text}</div>;
}

export function ErrorBox({ error, onRetry }) {
  return (
    <div className="state error" role="alert">
      <strong>Something went wrong.</strong> {error?.message || String(error)}
      {onRetry && <button className="btn small" onClick={onRetry}>Try again</button>}
    </div>
  );
}

export function Empty({ children }) {
  return <div className="state empty">{children}</div>;
}

export function Async({ res, children }) {
  if (res.loading && !res.data) return <Loading />;
  if (res.error) return <ErrorBox error={res.error} onRetry={res.reload} />;
  return children(res.data);
}

export function Select({ label, value, onChange, children, ...rest }) {
  return (
    <label className="field">
      {label && <span>{label}</span>}
      <select value={value} onChange={(e) => onChange(e.target.value)} {...rest}>{children}</select>
    </label>
  );
}

export function Field({ label, children }) {
  return <label className="field">{label && <span>{label}</span>}{children}</label>;
}

export function StoreSelect({ value, onChange, all = true, label = "Store" }) {
  const { stores } = useApp();
  return (
    <Select label={label} value={value} onChange={onChange} aria-label={label}>
      {all && <option value="">All stores</option>}
      {stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
    </Select>
  );
}

export function MedicineSelect({ value, onChange, label = "Medicine", options }) {
  const { medicines } = useApp();
  const list = options || medicines;
  return (
    <Select label={label} value={value} onChange={onChange} aria-label={label}>
      <option value="">Select medicine</option>
      {list.map((m) => <option key={m.id} value={m.id}>{m.name}{m.extra ? ` (${m.extra})` : ""}</option>)}
    </Select>
  );
}

export function Table({ columns, rows, empty = "Nothing to show.", rowKey }) {
  if (!rows || rows.length === 0) return <Empty>{empty}</Empty>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{columns.map((c) => <th key={c.key} className={c.align || ""}>{c.label}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={rowKey ? rowKey(r) : i}>
              {columns.map((c) => <td key={c.key} className={c.align || ""}>{c.render ? c.render(r) : r[c.key]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function downloadCsv(filename, rows) {
  if (!rows.length) return;
  const keys = Object.keys(rows[0]);
  const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const csv = [keys.join(","), ...rows.map((r) => keys.map((k) => esc(r[k])).join(","))].join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}
