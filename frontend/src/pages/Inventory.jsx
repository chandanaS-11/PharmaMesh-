import React, { useState } from "react";
import { api } from "../api.js";
import { Async, Card, Field, MedicineSelect, StoreSelect, Table, expiryBadge, money, num, useApi, useApp } from "../ui.jsx";

function ReceiveForm({ onDone }) {
  const { toast, refresh } = useApp();
  const blank = { store_id: "", medicine_id: "", batch_no: "", expiry_date: "", cost_price: "", mrp: "", quantity: "" };
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((s) => ({ ...s, [k]: v }));
  const costPrice = Number(f.cost_price);
  const mrp = Number(f.mrp);
  const quantity = Number(f.quantity);
  const today = new Date();
  const todayString = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  const expiryTime = Date.parse(f.expiry_date);
  const validExpiry = /^\d{4}-\d{2}-\d{2}$/.test(f.expiry_date) &&
    Number.isFinite(expiryTime) &&
    new Date(expiryTime).toISOString().slice(0, 10) === f.expiry_date &&
    f.expiry_date > todayString;
  const valid = f.store_id !== "" &&
    f.medicine_id !== "" &&
    f.batch_no.trim() !== "" &&
    validExpiry &&
    Number.isFinite(costPrice) && costPrice > 0 &&
    Number.isFinite(mrp) && mrp > 0 && mrp >= costPrice &&
    Number.isInteger(quantity) && quantity > 0;

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await api.receiveStock({ ...f, store_id: +f.store_id, medicine_id: +f.medicine_id, cost_price: +f.cost_price, mrp: +f.mrp, quantity: +f.quantity });
      toast(`Received. Batch ${r.batch_no} now holds ${r.quantity_now} units.`, "success");
      setF(blank); refresh(); onDone && onDone();
    } catch (err) { toast(err.message, "error"); }
    setBusy(false);
  }
  return (
    <form onSubmit={submit} className="filters">
      <StoreSelect all={false} value={f.store_id} onChange={set("store_id")} />
      <MedicineSelect value={f.medicine_id} onChange={set("medicine_id")} />
      <Field label="Batch number"><input value={f.batch_no} onChange={(e) => set("batch_no")(e.target.value)} placeholder="e.g. B2611A" /></Field>
      <Field label="Expiry date"><input type="date" value={f.expiry_date} onChange={(e) => set("expiry_date")(e.target.value)} /></Field>
      <Field label="Cost price"><input type="number" min="0" step="0.01" value={f.cost_price} onChange={(e) => set("cost_price")(e.target.value)} style={{ minWidth: 90, width: 90 }} /></Field>
      <Field label="MRP"><input type="number" min="0" step="0.01" value={f.mrp} onChange={(e) => set("mrp")(e.target.value)} style={{ minWidth: 90, width: 90 }} /></Field>
      <Field label="Quantity"><input type="number" min="1" value={f.quantity} onChange={(e) => set("quantity")(e.target.value)} style={{ minWidth: 90, width: 90 }} /></Field>
      <button className="btn" disabled={!valid || busy}>{busy ? "Saving..." : "Receive stock"}</button>
    </form>
  );
}

export default function Inventory() {
  const [store, setStore] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("all");
  const [showForm, setShowForm] = useState(false);
  const { version } = useApp();
  const res = useApi(() => api.inventory({ store_id: store }), [store, version]);

  const filter = (rows) => rows.filter((r) =>
    (!q || r.medicine_name.toLowerCase().includes(q.toLowerCase()) || r.batch_no.toLowerCase().includes(q.toLowerCase())) &&
    (status === "all" || (status === "expired" && r.expired) || (status === "near" && !r.expired && r.days_to_expiry <= 60) || (status === "ok" && r.days_to_expiry > 60)));

  const columns = [
    { key: "store_name", label: "Store", render: (r) => r.store_name.replace("PharmaMesh ", "") },
    { key: "medicine_name", label: "Medicine", render: (r) => <strong>{r.medicine_name}</strong> },
    { key: "batch_no", label: "Batch" },
    { key: "expiry_date", label: "Expiry" },
    { key: "days", label: "Shelf life", render: (r) => expiryBadge(r.days_to_expiry) },
    { key: "quantity", label: "Units", align: "right", render: (r) => num(r.quantity) },
    { key: "value", label: "Value (cost)", align: "right", render: (r) => money(r.value_at_cost) },
  ];

  return (
    <>
      <div className="page-head">
        <div><h1>Batch-wise inventory</h1><p>Every medicine is tracked by batch and expiry date. Sorted by store, medicine, then earliest expiry (the FEFO order).</p></div>
        <button className="btn" onClick={() => setShowForm((s) => !s)}>{showForm ? "Close" : "+ Receive stock"}</button>
      </div>
      {showForm && <Card title="Receive a new batch"><ReceiveForm onDone={res.reload} /></Card>}
      <Card>
        <div className="filters" style={{ marginBottom: 12 }}>
          <StoreSelect value={store} onChange={setStore} />
          <Field label="Search medicine or batch"><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type to filter..." /></Field>
          <div className="field"><span>Shelf life</span>
            <div className="chips">
              {[["all", "All"], ["ok", "Over 60 days"], ["near", "Expiring soon"], ["expired", "Expired"]].map(([k, l]) =>
                <button key={k} type="button" className={"chip " + (status === k ? "on" : "")} onClick={() => setStatus(k)}>{l}</button>)}
            </div>
          </div>
        </div>
        <Async res={res}>{(rows) => {
          const shown = filter(rows);
          return (<><div className="note" style={{ marginTop: 0, marginBottom: 8 }}>{shown.length} of {rows.length} batch lines</div>
            <Table columns={columns} rows={shown} rowKey={(r) => r.store_id + "-" + r.batch_id} empty="No batches match your filters." /></>);
        }}</Async>
      </Card>
    </>
  );
}
