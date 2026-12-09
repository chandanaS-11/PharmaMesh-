import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, Field, Pagination, Table, downloadCsv, num, shortStore, useApi, useApp, usePagination } from "../ui.jsx";

const urgencyOf = (days) => (days < 1 ? "critical" : days < 3 ? "urgent" : "soon");

export default function Reorder() {
  const { currentStore, toast, version } = useApp();
  const [search, setSearch] = useState("");
  const [urgency, setUrgency] = useState("all");
  const res = useApi(() => api.reorder({ store_id: currentStore?.id }), [currentStore?.id, version]);

  const filtered = useMemo(() => {
    const rows = res.data?.suggestions || [];
    const q = search.trim().toLowerCase();
    return rows.filter((r) =>
      (!q || r.medicine_name.toLowerCase().includes(q)) &&
      (urgency === "all" || urgencyOf(r.days_of_cover) === urgency)
    );
  }, [res.data, search, urgency]);

  const paging = usePagination(filtered, 15);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Reorder recommendations</h1>
          <p>Suggested purchase orders for <strong>{shortStore(currentStore?.name)}</strong> based on forecast demand, lead time, and safety stock.</p>
        </div>
      </div>

      <Card>
        <Async res={res}>
          {(d) => (
            <>
              <div className="filters" style={{ marginBottom: 12, justifyContent: "space-between" }}>
                <div className="filters">
                  <Field label="Search medicine">
                    <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Type to filter..." />
                  </Field>
                  <div className="field">
                    <span>Urgency</span>
                    <div className="chips">
                      {[["all", "All"], ["critical", "Critical (<1d)"], ["urgent", "Urgent (<3d)"], ["soon", "Soon"]].map(([k, l]) => (
                        <button type="button" key={k} className={"chip " + (urgency === k ? "on" : "")} onClick={() => setUrgency(k)}>{l}</button>
                      ))}
                    </div>
                  </div>
                </div>
                <div className="muted">
                  Lead time {d.lead_time_days}d, cover {d.cover_days}d.
                  <button
                    type="button"
                    className="btn secondary small"
                    disabled={!filtered.length}
                    onClick={() => {
                      downloadCsv("reorder_list.csv", filtered.map((r) => ({
                        store: r.store_name,
                        medicine: r.medicine_name,
                        order_qty: r.suggested_order_qty,
                        stock: r.usable_stock,
                        reorder_point: r.reorder_point,
                        days_of_cover: r.days_of_cover,
                      })));
                      toast("Reorder list downloaded as CSV.", "success");
                    }}
                  >
                    Download CSV
                  </button>
                </div>
              </div>

              <div className="note" style={{ marginTop: 0, marginBottom: 8 }}>{filtered.length} medicines need ordering. Most urgent first.</div>
              <Table
                rows={paging.paged}
                rowKey={(r) => `${r.store_id}-${r.medicine_id}`}
                empty="Nothing needs reordering right now."
                columns={[
                  {
                    key: "u",
                    label: "Urgency",
                    render: (r) => (
                      <Badge tone={r.days_of_cover < 1 ? "red" : r.days_of_cover < 3 ? "orange" : "yellow"}>
                        {r.days_of_cover < 1 ? "Critical" : r.days_of_cover < 3 ? "Urgent" : "Soon"}
                      </Badge>
                    ),
                  },
                  { key: "m", label: "Medicine", render: (r) => <strong>{r.medicine_name}</strong> },
                  { key: "st", label: "Stock", align: "right", render: (r) => num(r.usable_stock) },
                  { key: "f", label: "Forecast/day", align: "right", render: (r) => r.forecast_avg_daily },
                  { key: "c", label: "Days of cover", align: "right", render: (r) => r.days_of_cover },
                  { key: "p", label: "Reorder point", align: "right", render: (r) => num(r.reorder_point) },
                  { key: "q", label: "Order qty", align: "right", render: (r) => <strong>{num(r.suggested_order_qty)}</strong> },
                ]}
              />
              <Pagination page={paging.page} totalPages={paging.totalPages} total={paging.total} onPageChange={paging.setPage} />
              <div className="note">{filtered[0]?.explanation || "Order quantity = forecast demand over lead time plus cover days, plus safety stock, minus stock on hand."}</div>
            </>
          )}
        </Async>
      </Card>
    </>
  );
}
