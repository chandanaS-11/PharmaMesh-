import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, Field, Kpi, Pagination, Select, Table, shortStore, useApi, useApp, usePagination } from "../ui.jsx";

const KIND = { spike: ["red", "Sudden spike"], drop: ["orange", "Sudden drop"], zero_streak: ["orange", "Zero-sales streak"] };

export default function Anomalies() {
  const { currentStore, version } = useApp();
  const [days, setDays] = useState("90");
  const [kind, setKind] = useState("");
  const [search, setSearch] = useState("");
  const res = useApi(() => api.anomalies(+days), [currentStore?.id, days, version]);

  const filtered = useMemo(() => {
    const list = res.data?.anomalies || [];
    const q = search.trim().toLowerCase();
    return list.filter((a) =>
      (!kind || a.kind === kind) &&
      (!q || a.medicine_name.toLowerCase().includes(q))
    );
  }, [res.data, kind, search]);

  const paging = usePagination(filtered, 15);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Anomaly detection</h1>
          <p>Unusual sales at <strong>{shortStore(currentStore?.name)}</strong> indicating billing errors, sudden spikes, or supply disruptions.</p>
        </div>
      </div>

      <Card
        right={(
          <div className="filters">
            <Field label="Search medicine">
              <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Type to filter..." />
            </Field>
            <Select label="Kind" value={kind} onChange={setKind}>
              <option value="">All kinds</option>
              <option value="spike">Sudden spike</option>
              <option value="drop">Sudden drop</option>
              <option value="zero_streak">Zero-sales streak</option>
            </Select>
            <Field label="Look back">
              <select value={days} onChange={(e) => setDays(e.target.value)}>
                {[30, 60, 90, 180].map((d) => <option key={d} value={d}>{d} days</option>)}
              </select>
            </Field>
          </div>
        )}
      >
        <Async res={res}>
          {(d) => {
            const spikes = d.anomalies.filter((a) => a.kind === "spike").length;
            const streaks = d.anomalies.filter((a) => a.kind === "zero_streak").length;
            return (
              <>
                <div className="grid kpis">
                  <Kpi label="Anomalies found" value={d.anomalies.length} />
                  <Kpi label="Sales spikes" value={spikes} tone="red" />
                  <Kpi label="Zero-sales streaks" value={streaks} tone="orange" />
                </div>
                <Table
                  rows={paging.paged}
                  rowKey={(a) => `${a.store_id}-${a.medicine_id}-${a.date}-${a.kind}`}
                  empty="No unusual sales match these filters."
                  columns={[
                    { key: "k", label: "Kind", render: (a) => <Badge tone={KIND[a.kind]?.[0] || "grey"}>{KIND[a.kind]?.[1] || a.kind}</Badge> },
                    { key: "date", label: "Date" },
                    { key: "m", label: "Medicine", render: (a) => <strong>{a.medicine_name}</strong> },
                    { key: "q", label: "Sold", align: "right", render: (a) => a.quantity },
                    { key: "t", label: "Typical/day", align: "right", render: (a) => a.typical_daily },
                    { key: "msg", label: "Details", render: (a) => a.message },
                    { key: "sc", label: "Score", align: "right", render: (a) => a.anomaly_score },
                  ]}
                />
                <Pagination page={paging.page} totalPages={paging.totalPages} total={paging.total} onPageChange={paging.setPage} />
                <div className="note">{d.method}</div>
              </>
            );
          }}
        </Async>
      </Card>
    </>
  );
}
