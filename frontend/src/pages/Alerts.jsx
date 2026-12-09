import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import { Async, Badge, Card, Field, Pagination, Table, money, severityTone, shortStore, useApi, useApp, usePagination } from "../ui.jsx";

const TYPES = [["", "All"], ["expired", "Expired"], ["near_expiry", "Near expiry"], ["low_stock", "Low stock"], ["stockout", "Stock-out"], ["expiry_risk", "Expiry risk"]];
const LABEL = Object.fromEntries(TYPES.filter(([k]) => k));
const ACTION_PAGE = { expired: ["inventory", "Dispose"], near_expiry: ["mesh", "Mesh"], expiry_risk: ["mesh", "Mesh"], low_stock: ["reorder", "Reorder"], stockout: ["reorder", "Reorder"] };

export default function Alerts() {
  const { currentStore, navigate, version } = useApp();
  const [type, setType] = useState("");
  const [sev, setSev] = useState("");
  const [search, setSearch] = useState("");

  const res = useApi(() => api.alerts({ store_id: currentStore?.id, type }), [currentStore?.id, type, version]);

  const filtered = useMemo(() => {
    const list = res.data?.alerts || [];
    const q = search.trim().toLowerCase();
    return list.filter((a) =>
      (!sev || a.severity === sev) &&
      (!q || a.medicine_name.toLowerCase().includes(q) || (a.batch_no || "").toLowerCase().includes(q))
    );
  }, [res.data, sev, search]);

  const paging = usePagination(filtered, 15);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Alerts</h1>
          <p>Expiry and low-stock warnings for <strong>{shortStore(currentStore?.name)}</strong>, ranked by severity and cost at risk.</p>
        </div>
      </div>

      <Card>
        <div className="filters" style={{ marginBottom: 12 }}>
          <Field label="Search medicine or batch">
            <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Type to filter..." />
          </Field>
          <div className="field">
            <span>Type</span>
            <div className="chips">
              {TYPES.map(([k, l]) => (
                <button type="button" key={k} className={"chip " + (type === k ? "on" : "")} onClick={() => setType(k)}>{l}</button>
              ))}
            </div>
          </div>
          <div className="field">
            <span>Severity</span>
            <div className="chips">
              {[["", "All"], ["critical", "Critical"], ["high", "High"], ["medium", "Medium"]].map(([k, l]) => (
                <button type="button" key={k} className={"chip " + (sev === k ? "on" : "")} onClick={() => setSev(k)}>{l}</button>
              ))}
            </div>
          </div>
        </div>

        <Async res={res}>
          {() => (
            <>
              <div className="note" style={{ marginTop: 0, marginBottom: 8 }}>{filtered.length} alerts</div>
              <Table
                rows={paging.paged}
                rowKey={(a) => `${a.type}-${a.store_id}-${a.medicine_id}-${a.batch_id || "none"}`}
                empty="No alerts match these filters."
                columns={[
                  { key: "severity", label: "Severity", render: (a) => <Badge tone={severityTone[a.severity]}>{a.severity}</Badge> },
                  { key: "type", label: "Type", render: (a) => <Badge tone="blue">{LABEL[a.type] || a.type}</Badge> },
                  { key: "med", label: "Medicine", render: (a) => <strong>{a.medicine_name}</strong> },
                  { key: "batch", label: "Batch", render: (a) => a.batch_no || "-" },
                  { key: "message", label: "What is happening" },
                  { key: "value", label: "Value", align: "right", render: (a) => (a.value != null ? money(a.value) : "-") },
                  {
                    key: "go",
                    label: "",
                    render: (a) => {
                      const target = ACTION_PAGE[a.type];
                      return target ? (
                        <button type="button" className="btn secondary small" onClick={() => navigate(target[0])}>
                          {target[1]}
                        </button>
                      ) : null;
                    },
                  },
                ]}
              />
              <Pagination page={paging.page} totalPages={paging.totalPages} total={paging.total} onPageChange={paging.setPage} />
            </>
          )}
        </Async>
      </Card>
    </>
  );
}
