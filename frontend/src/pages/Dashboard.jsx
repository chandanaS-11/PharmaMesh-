import React from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { Async, Badge, Card, Empty, Kpi, money, num, severityTone, shortStore, useApi, useApp } from "../ui.jsx";

const TYPE_LABEL = { expired: "Expired", near_expiry: "Near expiry", low_stock: "Low stock", stockout: "Stock-out", expiry_risk: "Expiry risk" };

export default function Dashboard() {
  const { currentStore, alertsData, navigate, version } = useApp();
  const storeId = currentStore?.id;
  const summary = useApi(() => api.summary(), [storeId, version]);
  const trend = useApi(() => api.salesTrend(60), [storeId, version]);
  const mesh = useApi(() => api.meshRecommendations(), [storeId, version]);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p>Store health for <strong>{shortStore(currentStore?.name)}</strong>: stock, expiry, alerts, and mesh opportunities.</p>
        </div>
      </div>

      <Async res={summary}>
        {(s) => {
          const alertChartRows = Object.entries(s.alerts_by_type || {}).map(([k, v]) => ({
            type: TYPE_LABEL[k] || k,
            count: v,
          }));
          const categoryRows = (s.by_category || []).map((c) => ({
            category: c.category,
            "Healthy stock": Math.max(0, Math.round(c.stock_value - c.near_expiry_value)),
            "Expiring in 60 days": c.near_expiry_value,
          }));
          return (
            <>
              <div className="grid kpis">
                <Kpi label="Stock value (at cost)" value={money(s.stock_value)} hint={`${num(s.total_units)} live units`} />
                <Kpi label="Expiring within 60 days" value={money(s.near_expiry_value)} tone="orange" hint="stock value at risk" />
                <Kpi label="Already expired" value={money(s.expired_value)} tone="red" hint="dispose from shelves" />
                <Kpi label="Active alerts" value={num(s.alerts_total)} tone={s.critical_alerts ? "red" : "green"} hint={`${s.critical_alerts} critical`} />
                <Kpi label="Pending transfers" value={num(s.pending_transfers)} hint="awaiting decision" />
                <Kpi label="Sales, last 7 days" value={money(s.sales_last_7_days)} hint={`today ${money(s.sales_today)}`} />
              </div>

              <div className="grid two">
                <Card title="Units sold per day (last 60 days)">
                  <Async res={trend}>
                    {(rows) => rows.length === 0 ? <Empty>No sales history yet.</Empty> : (
                      <ResponsiveContainer width="100%" height={250}>
                        <LineChart data={rows}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" />
                          <XAxis dataKey="date" tickFormatter={(d) => d.slice(5)} minTickGap={24} fontSize={11} />
                          <YAxis fontSize={11} allowDecimals={false} />
                          <Tooltip />
                          <Line type="monotone" dataKey="units" stroke="#1B7A9C" dot={false} strokeWidth={2} name="Units sold" />
                        </LineChart>
                      </ResponsiveContainer>
                    )}
                  </Async>
                </Card>

                <Card title="Alerts by type" right={<button type="button" className="btn secondary small" onClick={() => navigate("alerts")}>Open Alerts</button>}>
                  {alertChartRows.length === 0 ? <Empty>No active alerts.</Empty> : (
                    <ResponsiveContainer width="100%" height={250}>
                      <BarChart data={alertChartRows}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" />
                        <XAxis dataKey="type" fontSize={11} />
                        <YAxis allowDecimals={false} fontSize={11} />
                        <Tooltip />
                        <Bar dataKey="count" fill="#0B3C6D" radius={[4, 4, 0, 0]} name="Alerts" />
                      </BarChart>
                    </ResponsiveContainer>
                  )}
                </Card>

                <Card title="Stock value by category" right={<button type="button" className="btn secondary small" onClick={() => navigate("inventory")}>Open Inventory</button>}>
                  {categoryRows.length === 0 ? <Empty>No live stock in this store.</Empty> : (
                    <ResponsiveContainer width="100%" height={250}>
                      <BarChart data={categoryRows}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" />
                        <XAxis dataKey="category" fontSize={11} />
                        <YAxis fontSize={11} tickFormatter={(v) => (v >= 1000 ? `${Math.round(v / 1000)}k` : v)} />
                        <Tooltip formatter={(v) => money(v)} />
                        <Legend />
                        <Bar dataKey="Healthy stock" stackId="v" fill="#1B7A9C" />
                        <Bar dataKey="Expiring in 60 days" stackId="v" fill="#e8892b" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  )}
                </Card>

                <Card title="Most urgent alerts" right={<button type="button" className="btn secondary small" onClick={() => navigate("alerts")}>View all</button>}>
                  <Async res={alertsData}>
                    {(a) => a.alerts.length === 0 ? <Empty>No alerts. Everything looks healthy.</Empty> : (
                      a.alerts.slice(0, 6).map((x, i) => (
                        <div className="list-item" key={`${x.type}-${x.medicine_id}-${x.batch_id || i}`}>
                          <Badge tone={severityTone[x.severity]}>{x.severity}</Badge>
                          <div>
                            <strong>{x.medicine_name}</strong>
                            <div className="muted">{x.message}</div>
                          </div>
                        </div>
                      ))
                    )}
                  </Async>
                </Card>
              </div>

              <Card
                title="Biggest mesh opportunities"
                right={<button type="button" className="btn secondary small" onClick={() => navigate("mesh")}>Manage Mesh Transfers</button>}
              >
                <Async res={mesh}>
                  {(m) => m.recommendations.length === 0 ? <Empty>No transfer opportunities right now.</Empty> : (
                    <>
                      <p style={{ marginTop: 0 }}>
                        {m.recommendations.length} recommended transfers involving your store could save about <strong>{money(m.total_value_saved)}</strong> of stock (estimated at cost).
                      </p>
                      {m.recommendations.slice(0, 4).map((r) => (
                        <div className="list-item" key={`${r.from_store_id}-${r.to_store_id}-${r.batch_id}`}>
                          <Badge tone="green">{money(r.value_saved)}</Badge>
                          <div>
                            <strong>{r.quantity} x {r.medicine_name}</strong>: {shortStore(r.from_store_name)} <span className="muted">{"\u2192"}</span> {shortStore(r.to_store_name)}
                          </div>
                        </div>
                      ))}
                    </>
                  )}
                </Async>
              </Card>
            </>
          );
        }}
      </Async>
    </>
  );
}
