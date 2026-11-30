import React, { useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, StoreSelect, Table, money, severityTone, useApi, useApp } from "../ui.jsx";

const TYPES = [["", "All"], ["expired", "Expired"], ["near_expiry", "Near expiry"], ["low_stock", "Low stock"], ["stockout", "Stock-out"], ["expiry_risk", "Expiry risk"]];
const LABEL = Object.fromEntries(TYPES.filter(([k]) => k));

export default function Alerts() {
  const [store, setStore] = useState("");
  const [type, setType] = useState("");
  const [sev, setSev] = useState("");
  const { version } = useApp();
  const res = useApi(() => api.alerts({ store_id: store, type }), [store, type, version]);

  return (
    <>
      <div className="page-head"><div><h1>Alerts</h1><p>Expiry and low-stock warnings, ranked by severity and money at stake.</p></div></div>
      <Card>
        <div className="filters" style={{ marginBottom: 12 }}>
          <StoreSelect value={store} onChange={setStore} />
          <div className="field"><span>Type</span><div className="chips">
            {TYPES.map(([k, l]) => <button key={k} className={"chip " + (type === k ? "on" : "")} onClick={() => setType(k)}>{l}</button>)}</div></div>
          <div className="field"><span>Severity</span><div className="chips">
            {[["", "All"], ["critical", "Critical"], ["high", "High"], ["medium", "Medium"]].map(([k, l]) =>
              <button key={k} className={"chip " + (sev === k ? "on" : "")} onClick={() => setSev(k)}>{l}</button>)}</div></div>
        </div>
        <Async res={res}>{(d) => {
          const rows = d.alerts.filter((a) => !sev || a.severity === sev);
          return (<><div className="note" style={{ marginTop: 0, marginBottom: 8 }}>{rows.length} alerts</div>
            <Table rows={rows} empty="No alerts match these filters." columns={[
              { key: "severity", label: "Severity", render: (a) => <Badge tone={severityTone[a.severity]}>{a.severity}</Badge> },
              { key: "type", label: "Type", render: (a) => <Badge tone="blue">{LABEL[a.type] || a.type}</Badge> },
              { key: "store", label: "Store", render: (a) => a.store_name.replace("PharmaMesh ", "") },
              { key: "med", label: "Medicine", render: (a) => <strong>{a.medicine_name}</strong> },
              { key: "batch", label: "Batch", render: (a) => a.batch_no || "-" },
              { key: "message", label: "What is happening" },
              { key: "value", label: "Value", align: "right", render: (a) => (a.value != null ? money(a.value) : "-") },
            ]} /></>);
        }}</Async>
      </Card>
    </>
  );
}
