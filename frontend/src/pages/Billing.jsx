import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, Field, MedicineSelect, StoreSelect, Table, money, useApi, useApp } from "../ui.jsx";

export default function Billing() {
  const { medicines, stores, toast, refresh, version } = useApp();
  const [store, setStore] = useState(stores[0] ? String(stores[0].id) : "");
  const [cart, setCart] = useState([]);
  const [med, setMed] = useState("");
  const [qty, setQty] = useState(1);
  const [receipt, setReceipt] = useState(null);
  const [problem, setProblem] = useState(null);
  const [busy, setBusy] = useState(false);

  const stock = useApi(() => (store ? api.inventory({ store_id: store, include_expired: false }) : Promise.resolve([])), [store, version]);
  const recent = useApi(() => api.recentSales({ store_id: store, limit: 8 }), [store, version]);

  const available = useMemo(() => {
    const m = {};
    (stock.data || []).forEach((r) => { m[r.medicine_id] = (m[r.medicine_id] || 0) + r.quantity; });
    return m;
  }, [stock.data]);
  const medOptions = medicines.map((m) => ({ ...m, extra: (available[m.id] || 0) + " in stock" }));
  const nameOf = (id) => medicines.find((m) => m.id === +id)?.name;

  function addLine() {
    if (!med || qty < 1) return;
    setCart((c) => {
      const i = c.findIndex((l) => l.medicine_id === +med);
      if (i >= 0) { const n = [...c]; n[i] = { ...n[i], quantity: n[i].quantity + +qty }; return n; }
      return [...c, { medicine_id: +med, quantity: +qty }];
    });
    setMed(""); setQty(1); setProblem(null);
  }

  async function checkout() {
    setBusy(true); setProblem(null); setReceipt(null);
    try {
      const r = await api.sell({ store_id: +store, items: cart });
      setReceipt(r); setCart([]); refresh();
      toast(`Sale billed: ${money(r.total)}`, "success");
    } catch (err) {
      setProblem(err);
      toast(err.message, "error");
    }
    setBusy(false);
  }

  return (
    <>
      <div className="page-head"><div><h1>Billing (FEFO)</h1><p>Each sale takes stock from the batch that expires first. Expired stock is never sold. A bill is all-or-nothing.</p></div></div>
      <div className="grid two">
        <Card title="New sale">
          <div className="filters" style={{ marginBottom: 14 }}><StoreSelect all={false} value={store} onChange={(v) => { setStore(v); setCart([]); setReceipt(null); setProblem(null); }} label="Billing at" /></div>
          <div className="cart-row">
            <MedicineSelect value={med} onChange={setMed} options={medOptions} />
            <Field label="Quantity"><input type="number" min="1" value={qty} onChange={(e) => setQty(e.target.value)} style={{ minWidth: 0, width: "100%" }} /></Field>
            <button className="btn secondary" onClick={addLine} disabled={!med}>Add</button>
          </div>
          {cart.length === 0 ? <div className="note">Add medicines to start a bill.</div> : (
            <Table columns={[
              { key: "m", label: "Medicine", render: (l) => nameOf(l.medicine_id) },
              { key: "a", label: "In stock", align: "right", render: (l) => <Badge tone={(available[l.medicine_id] || 0) >= l.quantity ? "green" : "red"}>{available[l.medicine_id] || 0}</Badge> },
              { key: "q", label: "Qty", align: "right", render: (l) => l.quantity },
              { key: "x", label: "", render: (l) => <button className="btn small danger" onClick={() => setCart((c) => c.filter((x) => x !== l))}>Remove</button> },
            ]} rows={cart} rowKey={(l) => l.medicine_id} />)}
          {problem && <div className="state error" style={{ marginTop: 10 }} role="alert">
            <strong>Bill not completed.</strong> {problem.message}
            {problem.data?.available != null && <> Requested {problem.data.requested}, only {problem.data.available} sellable. Nothing was deducted.</>}
          </div>}
          <div style={{ marginTop: 12 }}><button className="btn" disabled={!cart.length || busy} onClick={checkout}>{busy ? "Billing..." : "Complete sale"}</button></div>
        </Card>
        <Card title="Receipt">
          {!receipt ? <div className="state empty">The receipt will show exactly which batches were used.</div> : (
            <div className="receipt">
              <Table columns={[
                { key: "m", label: "Medicine", render: (l) => nameOf(l.medicine_id) },
                { key: "b", label: "Batch used", render: (l) => <strong>{l.batch_no}</strong> },
                { key: "e", label: "Expires", render: (l) => l.expiry_date },
                { key: "q", label: "Qty", align: "right", render: (l) => l.quantity },
                { key: "t", label: "Total", align: "right", render: (l) => money(l.line_total) },
              ]} rows={receipt.lines} rowKey={(l) => l.batch_id} />
              <p style={{ margin: "10px 0 0" }}><strong>Total: {money(receipt.total)}</strong></p>
              <div className="note">FEFO: earliest-expiry batches are used first. A quantity split across two batches shows two lines.</div>
            </div>)}
          <h3 style={{ margin: "18px 0 8px", fontSize: 14 }}>Recent sales at this store</h3>
          <Async res={recent}>{(rows) => <Table columns={[
            { key: "sold_at", label: "Time", render: (r) => r.sold_at.replace("T", " ").slice(0, 16) },
            { key: "m", label: "Medicine", render: (r) => nameOf(r.medicine_id) },
            { key: "batch_id", label: "Batch id" },
            { key: "quantity", label: "Qty", align: "right" },
          ]} rows={rows} empty="No live sales yet at this store." />}</Async>
        </Card>
      </div>
    </>
  );
}
