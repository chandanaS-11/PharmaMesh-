import React, { useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, Field, Kpi, Table, useApi, useApp } from "../ui.jsx";

const KIND = { spike: ["red", "Sudden spike"], drop: ["orange", "Sudden drop"], zero_streak: ["orange", "Zero-sales streak"] };

export default function Anomalies() {
  const [days, setDays] = useState("90");
  const { version } = useApp();
  const res = useApi(() => api.anomalies(+days), [days, version]);
  return (
    <>
      <div className="page-head"><div><h1>Anomaly detection</h1><p>Unusual sales that may mean a billing error, theft, panic buying or a supply problem.</p></div></div>
      <Card right={<Field label="Look back"><select value={days} onChange={(e) => setDays(e.target.value)}>{[30, 60, 90, 180].map((d) => <option key={d} value={d}>{d} days</option>)}</select></Field>}>
        <Async res={res}>{(d) => {
          const spikes = d.anomalies.filter((a) => a.kind === "spike").length;
          const streaks = d.anomalies.filter((a) => a.kind === "zero_streak").length;
          return (
            <>
              <div className="grid kpis"><Kpi label="Anomalies found" value={d.anomalies.length} /><Kpi label="Sales spikes" value={spikes} tone="red" /><Kpi label="Zero-sales streaks" value={streaks} tone="orange" /></div>
              <Table rows={d.anomalies} rowKey={(a, i) => a.store_id + a.medicine_id + a.date + a.kind} empty="No unusual sales in this period." columns={[
                { key: "k", label: "Kind", render: (a) => <Badge tone={KIND[a.kind]?.[0] || "grey"}>{KIND[a.kind]?.[1] || a.kind}</Badge> },
                { key: "d", label: "Date" },
                { key: "s", label: "Store", render: (a) => a.store_name.replace("PharmaMesh ", "") },
                { key: "m", label: "Medicine", render: (a) => <strong>{a.medicine_name}</strong> },
                { key: "q", label: "Sold", align: "right", render: (a) => a.quantity },
                { key: "t", label: "Typical/day", align: "right", render: (a) => a.typical_daily },
                { key: "msg", label: "Details", render: (a) => a.message },
                { key: "sc", label: "Score", align: "right", render: (a) => a.anomaly_score },
              ]} />
              <div className="note">{d.method}</div>
            </>);
        }}</Async>
      </Card>
    </>
  );
}
