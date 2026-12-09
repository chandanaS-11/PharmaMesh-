import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, Field, MedicineSelect, StoreSelect, Table, money, num, useApi, useApp } from "../ui.jsx";

export default function Billing() {
  const { currentStore, medicines, stores, toast, refresh, version } = useApp();
  const [store, setStore] = useState(currentStore ? String(currentStore.id) : (stores[0] ? String(stores[0].id) : ""));
  const [cart, setCart] = useState([]);
  const [med, setMed] = useState("");
  const [qty, setQty] = useState("1");
  const [rxVerified, setRxVerified] = useState(false);
  const [rxReference, setRxReference] = useState("");
  const [receipt, setReceipt] = useState(null);
  const [problem, setProblem] = useState(null);
  const [busy, setBusy] = useState(false);

  const stock = useApi(() => (store ? api.inventory({ store_id: store, include_expired: false }) : Promise.resolve([])), [store, version]);
  const recent = useApi(() => (store ? api.recentSales({ store_id: store, limit: 10 }) : Promise.resolve([])), [store, version]);

  const available = useMemo(() => {
    const m = {};
    (stock.data || []).forEach((r) => {
      const sellable = r.available_quantity != null ? r.available_quantity : r.quantity;
      m[r.medicine_id] = (m[r.medicine_id] || 0) + sellable;
    });
    return m;
  }, [stock.data]);

  const medById = useMemo(() => {
    const map = new Map();
    medicines.forEach((m) => map.set(m.id, m));
    return map;
  }, [medicines]);

  const medOptions = medicines.map((m) => ({ ...m, extra: `${available[m.id] || 0} in stock` }));
  const nameOf = (id) => medById.get(+id)?.name || `Medicine #${id}`;
  const isRx = (id) => Boolean(medById.get(+id)?.prescription_only);

  const cartNeedsRx = useMemo(() => cart.some((l) => isRx(l.medicine_id)), [cart, medById]);

  const parsedQty = Number(qty);
  const validQty = Number.isInteger(parsedQty) && parsedQty >= 1;

  function addLine() {
    if (!med || !validQty) {
      toast("Select a medicine and enter a whole number quantity >= 1.", "error");
      return;
    }
    setCart((c) => {
      const i = c.findIndex((l) => l.medicine_id === +med);
      if (i >= 0) {
        const n = [...c];
        n[i] = { ...n[i], quantity: n[i].quantity + parsedQty };
        return n;
      }
      return [...c, { medicine_id: +med, quantity: parsedQty }];
    });
    setMed("");
    setQty("1");
    setProblem(null);
  }

  function updateLineQty(medId, delta) {
    setCart((c) => c.map((l) => (l.medicine_id === medId ? { ...l, quantity: Math.max(1, l.quantity + delta) } : l)));
  }

  const rxValid = !cartNeedsRx || (rxVerified && rxReference.trim().length > 0);

  async function checkout() {
    if (!rxValid) {
      toast("Prescription verification and reference number are required for Rx medicines.", "error");
      return;
    }
    setBusy(true);
    setProblem(null);
    setReceipt(null);
    try {
      const r = await api.sell({
        store_id: +store,
        items: cart,
        rx_verified: cartNeedsRx ? rxVerified : false,
        rx_reference: cartNeedsRx ? rxReference.trim() : null,
      });
      setReceipt(r);
      setCart([]);
      setRxVerified(false);
      setRxReference("");
      refresh();
      toast(`Sale billed: ${money(r.total)}`, "success");
    } catch (err) {
      setProblem(err);
      toast(err.message, "error");
    }
    setBusy(false);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Billing (FEFO)</h1>
          <p>Each sale deducts from the earliest-expiry unreserved batch first. Expired stock is never sold. Bills are all-or-nothing.</p>
        </div>
      </div>

      <div className="grid two">
        <Card title="New sale">
          <div className="filters" style={{ marginBottom: 14 }}>
            <StoreSelect
              all={false}
              value={store}
              disabled={Boolean(currentStore)}
              onChange={(v) => { setStore(v); setCart([]); setReceipt(null); setProblem(null); }}
              label="Billing at"
            />
          </div>

          <div className="cart-row">
            <MedicineSelect value={med} onChange={setMed} options={medOptions} />
            <Field label="Quantity" error={qty !== "" && !validQty ? "Whole >= 1" : ""}>
              <input
                type="number"
                min="1"
                step="1"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                style={{ minWidth: 0, width: "100%" }}
              />
            </Field>
            <button type="button" className="btn secondary" onClick={addLine} disabled={!med || !validQty}>Add</button>
          </div>

          {cart.length === 0 ? <div className="note">Add medicines to start a bill.</div> : (
            <Table
              columns={[
                {
                  key: "m",
                  label: "Medicine",
                  render: (l) => (
                    <>
                      {nameOf(l.medicine_id)}
                      {isRx(l.medicine_id) && <> <Badge tone="blue">Rx</Badge></>}
                    </>
                  ),
                },
                {
                  key: "a",
                  label: "Available",
                  align: "right",
                  render: (l) => <Badge tone={(available[l.medicine_id] || 0) >= l.quantity ? "green" : "red"}>{num(available[l.medicine_id] || 0)}</Badge>,
                },
                {
                  key: "q",
                  label: "Qty",
                  align: "right",
                  render: (l) => (
                    <div className="qty-stepper">
                      <button type="button" className="btn secondary small" aria-label="Decrease quantity" onClick={() => updateLineQty(l.medicine_id, -1)}>-</button>
                      <span>{l.quantity}</span>
                      <button type="button" className="btn secondary small" aria-label="Increase quantity" onClick={() => updateLineQty(l.medicine_id, 1)}>+</button>
                    </div>
                  ),
                },
                { key: "x", label: "", render: (l) => <button type="button" className="btn small danger" onClick={() => setCart((c) => c.filter((x) => x !== l))}>Remove</button> },
              ]}
              rows={cart}
              rowKey={(l) => l.medicine_id}
            />
          )}

          {cartNeedsRx && (
            <div className="rx-box" role="region" aria-label="Prescription verification">
              <strong>Prescription Verification Required</strong>
              <p className="note" style={{ marginTop: 4 }}>
                This bill contains prescription-only (<code>Rx</code>) medicine(s). Confirm pharmacist verification and record a prescription reference.
              </p>
              <label className="rx-check">
                <input
                  type="checkbox"
                  checked={rxVerified}
                  onChange={(e) => setRxVerified(e.target.checked)}
                />
                <span>Valid prescription verified by pharmacist</span>
              </label>
              <Field label="Prescription reference / Rx ID">
                <input
                  type="text"
                  maxLength={80}
                  value={rxReference}
                  onChange={(e) => setRxReference(e.target.value)}
                  placeholder="e.g. RX-2026-1042"
                />
              </Field>
            </div>
          )}

          {problem && (
            <div className="state error" style={{ marginTop: 10 }} role="alert">
              <strong>Bill not completed.</strong> {problem.message}
              {problem.data?.available != null && <> Requested {problem.data.requested}, only {problem.data.available} sellable. Nothing was deducted.</>}
            </div>
          )}

          <div style={{ marginTop: 12 }}>
            <button type="button" className="btn" disabled={!cart.length || !rxValid || busy} onClick={checkout}>
              {busy ? "Billing..." : "Complete sale"}
            </button>
          </div>
        </Card>

        <Card title="Receipt">
          {!receipt ? <div className="state empty">The receipt will show exactly which batches were used.</div> : (
            <div className="receipt">
              {receipt.rx_reference && (
                <div style={{ marginBottom: 8 }}>
                  <Badge tone="blue">Rx Verified: {receipt.rx_reference}</Badge>
                </div>
              )}
              <Table
                columns={[
                  { key: "m", label: "Medicine", render: (l) => nameOf(l.medicine_id) },
                  { key: "b", label: "Batch used", render: (l) => <strong>{l.batch_no}</strong> },
                  { key: "e", label: "Expires", render: (l) => l.expiry_date },
                  { key: "q", label: "Qty", align: "right", render: (l) => num(l.quantity) },
                  { key: "t", label: "Total", align: "right", render: (l) => money(l.line_total) },
                ]}
                rows={receipt.lines}
                rowKey={(l) => l.batch_id}
              />
              <p style={{ margin: "10px 0 0" }}><strong>Total: {money(receipt.total)}</strong></p>
              <div className="note">FEFO: earliest-expiry batches are used first. A quantity split across two batches shows two lines.</div>
            </div>
          )}

          <h3 style={{ margin: "18px 0 8px", fontSize: 14 }}>Recent sales at this store</h3>
          <Async res={recent}>
            {(rows) => (
              <Table
                rows={rows}
                rowKey={(r) => r.id}
                empty="No live sales yet at this store."
                columns={[
                  { key: "sold_at", label: "Time", render: (r) => r.sold_at.replace("T", " ").slice(0, 16) },
                  { key: "m", label: "Medicine", render: (r) => r.medicine_name || nameOf(r.medicine_id) },
                  { key: "batch_no", label: "Batch", render: (r) => r.batch_no || `#${r.batch_id}` },
                  { key: "rx", label: "Rx", render: (r) => r.rx_reference ? <Badge tone="blue">{r.rx_reference}</Badge> : "-" },
                  { key: "quantity", label: "Qty", align: "right", render: (r) => num(r.quantity) },
                  { key: "line_total", label: "Total", align: "right", render: (r) => money(r.line_total ?? r.quantity * r.unit_price) },
                ]}
              />
            )}
          </Async>
        </Card>
      </div>
    </>
  );
}
