import React, { useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, StoreSelect, Table, downloadCsv, num, useApi, useApp } from "../ui.jsx";

export default function Reorder() {
  const { toast, version } = useApp();
  const [store, setStore] = useState("");
  const res = useApi(() => api.reorder({ store_id: store }), [store, version]);

  return (
    <>
      <div className="page-head"><div><h1>Reorder recommendations</h1><p>What to order and how much, based on the demand forecast, lead time and safety stock.</p></div></div>
      <Card>
        <Async res={res}>{(d) => {
          const rows = d.suggestions;
          return (
            <>
              <div className="filters" style={{ marginBottom: 12, justifyContent: "space-between" }}>
                <StoreSelect value={store} onChange={setStore} />
                <div className="muted">Lead time {d.lead_time_days} days, order covers {d.cover_days} days after delivery.
                  <button className="btn secondary small" disabled={!rows.length} onClick={() => {
                    downloadCsv("reorder_list.csv", rows.map((r) => ({ store: r.store_name, medicine: r.medicine_name, order_qty: r.suggested_order_qty, stock: r.usable_stock, days_of_cover: r.days_of_cover })));
                    toast("Reorder list downloaded as CSV.", "success");
                  }}>Download CSV</button></div>
              </div>
              <div className="note" style={{ marginTop: 0, marginBottom: 8 }}>{rows.length} medicines need ordering. Most urgent first.</div>
              <Table rows={rows} rowKey={(r) => r.store_id + "-" + r.medicine_id} empty="Nothing needs reordering right now." columns={[
                { key: "u", label: "Urgency", render: (r) => <Badge tone={r.days_of_cover < 1 ? "red" : r.days_of_cover < 3 ? "orange" : "yellow"}>{r.days_of_cover < 1 ? "Critical" : r.days_of_cover < 3 ? "Urgent" : "Soon"}</Badge> },
                { key: "s", label: "Store", render: (r) => r.store_name.replace("PharmaMesh ", "") },
                { key: "m", label: "Medicine", render: (r) => <strong>{r.medicine_name}</strong> },
                { key: "st", label: "Stock", align: "right", render: (r) => num(r.usable_stock) },
                { key: "f", label: "Forecast/day", align: "right", render: (r) => r.forecast_avg_daily },
                { key: "c", label: "Days of cover", align: "right", render: (r) => r.days_of_cover },
                { key: "p", label: "Reorder point", align: "right", render: (r) => num(r.reorder_point) },
                { key: "q", label: "Order qty", align: "right", render: (r) => <strong>{num(r.suggested_order_qty)}</strong> },
              ]} />
              <div className="note">{rows[0]?.explanation || "Order quantity = forecast demand over lead time plus cover days, plus safety stock, minus stock on hand."}</div>
            </>);
        }}</Async>
      </Card>
    </>
  );
}
