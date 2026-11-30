import React, { useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, Empty, Kpi, Table, money, useApi, useApp } from "../ui.jsx";

const STATUS_TONE = { pending: "yellow", approved: "green", rejected: "grey" };
const short = (n) => n.replace("PharmaMesh ", "");

export default function Mesh() {
  const { toast, refresh } = useApp();
  const recs = useApi(() => api.meshRecommendations(), []);
  const transfers = useApi(() => api.transfers({}), []);
  const [busy, setBusy] = useState(null);

  const reloadAll = () => { recs.reload(); transfers.reload(); refresh(); };

  async function request(r, approveNow) {
    setBusy(r.batch_id + "-" + r.to_store_id);
    try {
      const t = await api.createTransfer({ from_store_id: r.from_store_id, to_store_id: r.to_store_id, batch_id: r.batch_id, quantity: r.quantity, note: r.reason });
      if (approveNow) { await api.approveTransfer(t.id); toast(`Transfer approved: ${r.quantity} x ${r.medicine_name} moved.`, "success"); }
      else toast("Transfer request created. Approve it in the list below.", "success");
      reloadAll();
    } catch (e) { toast(e.message, "error"); }
    setBusy(null);
  }
  async function decide(t, approve) {
    try {
      approve ? await api.approveTransfer(t.id) : await api.rejectTransfer(t.id);
      toast(approve ? "Approved. Stock has moved between the stores." : "Transfer rejected.", approve ? "success" : "info");
      reloadAll();
    } catch (e) { toast(e.message, "error"); }
  }

  return (
    <>
      <div className="page-head"><div><h1>Mesh: inter-pharmacy stock transfers</h1><p>Stock that would expire unsold in one store is matched with a store that will run short. A manager approves every move.</p></div></div>
      <Card title="Recommended transfers">
        <Async res={recs}>{(d) => (
          <>
            <div className="grid kpis" style={{ marginBottom: 12 }}>
              <Kpi label="Recommendations" value={d.recommendations.length} />
              <Kpi label="Stock value that can be saved" value={money(d.total_value_saved)} tone="green" hint="simulated, at cost" />
              <Kpi label="Rules" value={`${d.rules.min_shelf_days_to_transfer}d / ${d.rules.target_cover_days}d`} hint="min shelf life / target cover" />
            </div>
            {d.recommendations.length === 0 ? <Empty>No transfers recommended. Every store is balanced.</Empty> :
              d.recommendations.map((r) => {
                const key = r.batch_id + "-" + r.to_store_id;
                return (
                  <div className="rec" key={key}>
                    <div className="rec-top">
                      <div className="route">{short(r.from_store_name)}<span className="arrow">{"\u2192"}</span>{short(r.to_store_name)}</div>
                      <div><Badge tone="green">Saves {money(r.value_saved)}</Badge></div>
                    </div>
                    <div><strong>{r.quantity} units of {r.medicine_name}</strong> (batch {r.batch_no})</div>
                    <div className="reason">{r.reason}</div>
                    <div className="meta">
                      <span>Expires <b>{r.expiry_date}</b> ({r.days_to_expiry}d)</span><span>Distance <b>{r.distance_km} km</b></span>
                      <span>Receiver cover <b>{r.receiver_days_of_cover} days</b></span>
                    </div>
                    <button className="btn secondary" disabled={busy === key} onClick={() => request(r, false)}>Create request</button>
                    <button className="btn success small" style={{ marginLeft: 8, padding: "9px 16px", fontSize: 14 }} disabled={busy === key} onClick={() => request(r, true)}>Approve now</button>
                  </div>);
              })}
          </>)}</Async>
      </Card>
      <Card title="Transfer requests">
        <Async res={transfers}>{(rows) => (
          <Table rows={rows} rowKey={(t) => t.id} empty="No transfers yet. Create one from a recommendation above." columns={[
            { key: "id", label: "#" },
            { key: "s", label: "Status", render: (t) => <Badge tone={STATUS_TONE[t.status]}>{t.status}</Badge> },
            { key: "m", label: "Medicine", render: (t) => <strong>{t.medicine_name}</strong> },
            { key: "r", label: "Route", render: (t) => `${short(t.from_store_name)} \u2192 ${short(t.to_store_name)}` },
            { key: "b", label: "Batch", render: (t) => `${t.batch_no} (exp ${t.expiry_date})` },
            { key: "q", label: "Qty", align: "right", render: (t) => t.quantity },
            { key: "c", label: "Created", render: (t) => t.created_at.replace("T", " ").slice(0, 16) },
            { key: "a", label: "Action", render: (t) => t.status === "pending" ? (
              <><button className="btn small success" onClick={() => decide(t, true)}>Approve</button><button className="btn small danger" onClick={() => decide(t, false)}>Reject</button></>) : "-" },
          ]} />)}</Async>
      </Card>
    </>
  );
}
