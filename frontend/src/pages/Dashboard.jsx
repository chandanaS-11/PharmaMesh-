import React from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { Async, Badge, Card, Empty, Kpi, money, num, severityTone, useApi, useApp } from "../ui.jsx";

const TYPE_LABEL = { expired: "Expired", near_expiry: "Near expiry", low_stock: "Low stock", stockout: "Stock-out", expiry_risk: "Expiry risk" };

export default function Dashboard() {
  const { version } = useApp();
  const summary = useApi(() => api.summary(), [version]);
  const trend = useApi(() => api.salesTrend(60), [version]);
  const alerts = useApi(() => api.alerts({}), [version]);
  const mesh = useApi(() => api.meshRecommendations(), [version]);

  return (
    <>
      <div className="page-head">
        <div><h1>Dashboard</h1><p>Network health at a glance: stock, expiry, alerts and opportunities.</p></div>
      </div>
      <Async res={summary}>{(s) => (
        <>
          <div className="grid kpis">
            <Kpi label="Stock value (at cost)" value={money(s.stock_value)} hint={`${num(s.total_units)} units, ${s.stores} stores`} />
            <Kpi label="Expiring within 60 days" value={money(s.near_expiry_value)} tone="orange" hint="stock value at risk" />
            <Kpi label="Already expired" value={money(s.expired_value)} tone="red" hint="remove from shelves" />
            <Kpi label="Active alerts" value={num(s.alerts_total)} tone={s.critical_alerts ? "red" : "green"} hint={`${s.critical_alerts} critical`} />
            <Kpi label="Pending transfers" value={num(s.pending_transfers)} hint="awaiting approval" />
            <Kpi label="Sales, last 7 days" value={money(s.sales_last_7_days)} hint={`today ${money(s.sales_today)}`} />
          </div>
          <div className="grid two">
            <Card title="Units sold per day (all stores, last 60 days)">
              <Async res={trend}>{(rows) => (
                <ResponsiveContainer width="100%" height={250}>
                  <LineChart data={rows}><CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" />
                    <XAxis dataKey="date" tickFormatter={(d) => d.slice(5)} minTickGap={24} fontSize={11} />
                    <YAxis fontSize={11} /><Tooltip />
                    <Line type="monotone" dataKey="units" stroke="#1B7A9C" dot={false} strokeWidth={2} name="Units sold" />
                  </LineChart>
                </ResponsiveContainer>)}</Async>
            </Card>
            <Card title="Alerts by type">
              <ResponsiveContainer width="100%" height={250}>
                <BarChart data={Object.entries(s.alerts_by_type).map(([k, v]) => ({ type: TYPE_LABEL[k] || k, count: v }))}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" /><XAxis dataKey="type" fontSize={11} /><YAxis allowDecimals={false} fontSize={11} /><Tooltip />
                  <Bar dataKey="count" fill="#0B3C6D" radius={[4, 4, 0, 0]} name="Alerts" />
                </BarChart>
              </ResponsiveContainer>
            </Card>
            <Card title="Stock value by store">
              <ResponsiveContainer width="100%" height={250}>
                <BarChart data={s.per_store.map((p) => ({ store: p.store_name.replace("PharmaMesh ", ""), "Total stock": p.stock_value, "Expiring in 60 days": p.near_expiry_value }))}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" /><XAxis dataKey="store" fontSize={11} /><YAxis fontSize={11} tickFormatter={(v) => v / 1000 + "k"} />
                  <Tooltip formatter={(v) => money(v)} /><Legend />
                  <Bar dataKey="Total stock" fill="#1B7A9C" radius={[4, 4, 0, 0]} /><Bar dataKey="Expiring in 60 days" fill="#e8892b" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </Card>
            <Card title="Most urgent alerts">
              <Async res={alerts}>{(a) => a.alerts.length === 0 ? <Empty>No alerts. Everything looks healthy.</Empty> :
                a.alerts.slice(0, 6).map((x, i) => (
                  <div className="list-item" key={i}>
                    <Badge tone={severityTone[x.severity]}>{x.severity}</Badge>
                    <div><strong>{x.medicine_name}</strong> <span className="muted">at {x.store_name}</span><div className="muted">{x.message}</div></div>
                  </div>))}</Async>
            </Card>
          </div>
          <Card title="Biggest mesh opportunities" right={<span className="muted">stock that would expire unsold, matched to stores that need it</span>}>
            <Async res={mesh}>{(m) => m.recommendations.length === 0 ? <Empty>No transfer opportunities right now.</Empty> : (
              <>
                <p style={{ marginTop: 0 }}>{m.recommendations.length} recommended transfers could save about <strong>{money(m.total_value_saved)}</strong> of stock (simulated value).</p>
                {m.recommendations.slice(0, 3).map((r, i) => (
                  <div className="list-item" key={i}><Badge tone="green">{money(r.value_saved)}</Badge>
                    <div><strong>{r.quantity} x {r.medicine_name}</strong>: {r.from_store_name.replace("PharmaMesh ", "")} <span className="muted">to</span> {r.to_store_name.replace("PharmaMesh ", "")}</div></div>))}
              </>)}</Async>
          </Card>
        </>)}</Async>
    </>
  );
}
