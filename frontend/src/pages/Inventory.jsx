import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import {
  Async,
  Badge,
  Card,
  ConfirmModal,
  Field,
  MedicineSelect,
  Pagination,
  Select,
  StoreSelect,
  Table,
  downloadCsv,
  expiryBadge,
  money,
  num,
  shortStore,
  useApi,
  useApp,
  usePagination,
} from "../ui.jsx";

function ReceiveForm({ onDone }) {
  const { currentStore, toast, refresh } = useApp();
  const initialStore = currentStore ? String(currentStore.id) : "";
  const blank = { store_id: initialStore, medicine_id: "", batch_no: "", expiry_date: "", cost_price: "", mrp: "", quantity: "" };
  const [f, setF] = useState(blank);
  const [touched, setTouched] = useState({});
  const [busy, setBusy] = useState(false);

  const set = (k) => (v) => {
    setF((s) => ({ ...s, [k]: v }));
    setTouched((t) => ({ ...t, [k]: true }));
  };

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

  const errors = {
    store_id: f.store_id === "" ? "Select a store." : "",
    medicine_id: f.medicine_id === "" ? "Select a medicine." : "",
    batch_no: f.batch_no.trim() === "" ? "Enter a batch number." : "",
    expiry_date: !validExpiry ? "Expiry must be after today." : "",
    cost_price: !(Number.isFinite(costPrice) && costPrice > 0) ? "Enter cost > 0." : "",
    mrp: !(Number.isFinite(mrp) && mrp > 0) ? "Enter MRP > 0." : mrp < costPrice ? "MRP must be >= cost." : "",
    quantity: !(Number.isInteger(quantity) && quantity > 0) ? "Whole units >= 1." : "",
  };
  const valid = Object.values(errors).every((e) => !e);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await api.receiveStock({
        ...f,
        batch_no: f.batch_no.trim(),
        store_id: +f.store_id,
        medicine_id: +f.medicine_id,
        cost_price: +f.cost_price,
        mrp: +f.mrp,
        quantity: +f.quantity,
      });
      toast(`Received. Batch ${r.batch_no} now holds ${r.quantity_now} units.`, "success");
      setF({ ...blank, store_id: currentStore ? String(currentStore.id) : "" });
      setTouched({});
      refresh();
      onDone && onDone();
    } catch (err) {
      toast(err.message, "error");
    }
    setBusy(false);
  }

  return (
    <form onSubmit={submit} className="filters">
      <StoreSelect all={false} value={f.store_id} onChange={set("store_id")} disabled={Boolean(currentStore)} />
      <MedicineSelect value={f.medicine_id} onChange={set("medicine_id")} />
      <Field label="Batch number" error={touched.batch_no ? errors.batch_no : ""}>
        <input value={f.batch_no} onChange={(e) => set("batch_no")(e.target.value)} placeholder="e.g. B2611A" />
      </Field>
      <Field label="Expiry date" error={touched.expiry_date ? errors.expiry_date : ""}>
        <input type="date" value={f.expiry_date} onChange={(e) => set("expiry_date")(e.target.value)} />
      </Field>
      <Field label="Cost price" error={touched.cost_price ? errors.cost_price : ""}>
        <input type="number" min="0" step="0.01" value={f.cost_price} onChange={(e) => set("cost_price")(e.target.value)} style={{ minWidth: 90, width: 95 }} />
      </Field>
      <Field label="MRP" error={touched.mrp ? errors.mrp : ""}>
        <input type="number" min="0" step="0.01" value={f.mrp} onChange={(e) => set("mrp")(e.target.value)} style={{ minWidth: 90, width: 95 }} />
      </Field>
      <Field label="Quantity" error={touched.quantity ? errors.quantity : ""}>
        <input type="number" min="1" step="1" value={f.quantity} onChange={(e) => set("quantity")(e.target.value)} style={{ minWidth: 90, width: 95 }} />
      </Field>
      <button type="submit" className="btn" disabled={!valid || busy}>{busy ? "Saving..." : "Receive stock"}</button>
    </form>
  );
}

export default function Inventory() {
  const { currentStore, toast, refresh, version } = useApp();
  const [store] = useState(currentStore ? String(currentStore.id) : "");
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("all");
  const [showForm, setShowForm] = useState(false);
  const [disposeTarget, setDisposeTarget] = useState(null);
  const [disposeQty, setDisposeQty] = useState("");
  const [disposeReason, setDisposeReason] = useState("Expired batch write-off");
  const [disposeBusy, setDisposeBusy] = useState(false);

  const res = useApi(() => api.inventory({ store_id: store }), [store, version]);
  const disposals = useApi(() => (api.disposals ? api.disposals({ store_id: store }) : Promise.resolve([])), [store, version]);

  const categories = useMemo(() => {
    const s = new Set((res.data || []).map((r) => r.category).filter(Boolean));
    return Array.from(s).sort();
  }, [res.data]);

  const shown = useMemo(() => {
    const rows = res.data || [];
    const ql = q.trim().toLowerCase();
    return rows.filter((r) =>
      (!ql || r.medicine_name.toLowerCase().includes(ql) || r.batch_no.toLowerCase().includes(ql)) &&
      (!category || r.category === category) &&
      (status === "all" || (status === "expired" && r.expired) || (status === "near" && !r.expired && r.days_to_expiry <= 60) || (status === "ok" && r.days_to_expiry > 60))
    );
  }, [res.data, q, category, status]);

  const paging = usePagination(shown, 15);

  function openDispose(row) {
    setDisposeTarget(row);
    setDisposeQty(String(row.available_quantity ?? row.quantity));
    setDisposeReason("Expired batch write-off");
  }

  async function confirmDispose() {
    if (!disposeTarget) return;
    const qty = Number(disposeQty);
    if (!Number.isInteger(qty) || qty <= 0) {
      toast("Enter a valid positive whole quantity to dispose.", "error");
      return;
    }
    setDisposeBusy(true);
    try {
      const r = await api.disposeStock({
        store_id: disposeTarget.store_id,
        batch_id: disposeTarget.batch_id,
        quantity: qty,
        reason: disposeReason.trim() || "Expired batch write-off",
      });
      toast(`Disposed ${r.quantity} units of ${r.batch_no}. Audit #${r.id} recorded.`, "success");
      setDisposeTarget(null);
      res.reload();
      disposals.reload();
      refresh();
    } catch (err) {
      toast(err.message, "error");
    }
    setDisposeBusy(false);
  }

  const columns = [
    { key: "store_name", label: "Store", render: (r) => shortStore(r.store_name) },
    {
      key: "medicine_name",
      label: "Medicine",
      render: (r) => (
        <>
          <strong>{r.medicine_name}</strong>
          {r.prescription_only && <> <Badge tone="blue">Rx</Badge></>}
        </>
      ),
    },
    { key: "batch_no", label: "Batch" },
    { key: "expiry_date", label: "Expiry" },
    { key: "days", label: "Shelf life", render: (r) => expiryBadge(r.days_to_expiry) },
    {
      key: "quantity",
      label: "Units",
      align: "right",
      render: (r) => (
        <>
          {num(r.quantity)}
          {r.reserved_quantity > 0 && (
            <div className="muted" style={{ fontSize: 11 }}>{num(r.reserved_quantity)} reserved</div>
          )}
        </>
      ),
    },
    { key: "value", label: "Value (cost)", align: "right", render: (r) => money(r.value_at_cost) },
    {
      key: "action",
      label: "",
      render: (r) => r.expired ? (
        <button type="button" className="btn small danger" onClick={() => openDispose(r)}>Dispose</button>
      ) : null,
    },
  ];

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Batch-wise inventory</h1>
          <p>Sorted by medicine and earliest expiry (FEFO order). Expired batches can be written off with an audit trail.</p>
        </div>
        <div className="filters">
          <button
            type="button"
            className="btn secondary"
            disabled={!shown.length}
            onClick={() => {
              downloadCsv("inventory.csv", shown.map((r) => ({
                store: r.store_name,
                medicine: r.medicine_name,
                batch_no: r.batch_no,
                expiry_date: r.expiry_date,
                days_to_expiry: r.days_to_expiry,
                quantity: r.quantity,
                reserved: r.reserved_quantity ?? 0,
                value_at_cost: r.value_at_cost,
              })));
              toast("Inventory CSV downloaded.", "success");
            }}
          >
            Export CSV
          </button>
          <button type="button" className="btn" onClick={() => setShowForm((s) => !s)}>
            {showForm ? "Close" : "+ Receive stock"}
          </button>
        </div>
      </div>

      {showForm && (
        <Card title="Receive a new batch">
          <ReceiveForm onDone={res.reload} />
        </Card>
      )}

      <Card>
        <div className="filters" style={{ marginBottom: 12 }}>
          <Field label="Search medicine or batch">
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type to filter..." />
          </Field>
          {categories.length > 0 && (
            <Select label="Category" value={category} onChange={setCategory}>
              <option value="">All categories</option>
              {categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </Select>
          )}
          <div className="field">
            <span>Shelf life</span>
            <div className="chips">
              {[["all", "All"], ["ok", "Over 60 days"], ["near", "Expiring soon"], ["expired", "Expired"]].map(([k, l]) => (
                <button key={k} type="button" className={"chip " + (status === k ? "on" : "")} onClick={() => setStatus(k)}>{l}</button>
              ))}
            </div>
          </div>
        </div>

        <Async res={res}>
          {(rows) => (
            <>
              <div className="note" style={{ marginTop: 0, marginBottom: 8 }}>{shown.length} of {rows.length} batch lines</div>
              <Table columns={columns} rows={paging.paged} rowKey={(r) => `${r.store_id}-${r.batch_id}`} empty="No batches match your filters." />
              <Pagination page={paging.page} totalPages={paging.totalPages} total={paging.total} onPageChange={paging.setPage} />
            </>
          )}
        </Async>
      </Card>

      {currentStore && (
        <Card title="Expired Stock Disposal Audit Log">
          <Async res={disposals}>
            {(logs) => (
              <Table
                rows={logs}
                rowKey={(d) => d.id}
                empty="No expired stock disposals recorded yet for this store."
                columns={[
                  { key: "id", label: "#", render: (d) => `#${d.id}` },
                  { key: "medicine_name", label: "Medicine", render: (d) => <strong>{d.medicine_name}</strong> },
                  { key: "batch_no", label: "Batch", render: (d) => `${d.batch_no} (exp ${d.expiry_date})` },
                  { key: "quantity", label: "Qty", align: "right", render: (d) => num(d.quantity) },
                  { key: "cost_value", label: "Write-off value", align: "right", render: (d) => money(d.cost_value) },
                  { key: "reason", label: "Reason" },
                  { key: "disposed_by", label: "By" },
                  { key: "disposed_at", label: "Date", render: (d) => d.disposed_at.replace("T", " ").slice(0, 16) },
                ]}
              />
            )}
          </Async>
        </Card>
      )}

      <ConfirmModal
        open={Boolean(disposeTarget)}
        busy={disposeBusy}
        title={`Dispose expired batch ${disposeTarget?.batch_no || ""}?`}
        confirmLabel="Confirm write-off"
        confirmTone="danger"
        onCancel={() => setDisposeTarget(null)}
        onConfirm={confirmDispose}
      >
        {disposeTarget && (
          <div className="modal-summary">
            <div><strong>Medicine:</strong> {disposeTarget.medicine_name}</div>
            <div><strong>Expired:</strong> {disposeTarget.expiry_date} ({-disposeTarget.days_to_expiry} days ago)</div>
            <div className="filters" style={{ marginTop: 10 }}>
              <Field label="Quantity to dispose">
                <input
                  type="number"
                  min="1"
                  max={disposeTarget.quantity}
                  step="1"
                  value={disposeQty}
                  onChange={(e) => setDisposeQty(e.target.value)}
                />
              </Field>
              <Field label="Disposal reason">
                <input
                  type="text"
                  maxLength={200}
                  value={disposeReason}
                  onChange={(e) => setDisposeReason(e.target.value)}
                />
              </Field>
            </div>
          </div>
        )}
      </ConfirmModal>
    </>
  );
}
