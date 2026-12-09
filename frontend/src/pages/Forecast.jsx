import React, { useState } from "react";
import { Area, Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { Async, Badge, Card, Kpi, MedicineSelect, Table, shortStore, useApi, useApp } from "../ui.jsx";

function SeriesChart({ storeId, medicineId }) {
  const { version } = useApp();
  const res = useApi(() => api.forecast(storeId, medicineId), [storeId, medicineId, version]);
  return (
    <Async res={res}>
      {(f) => {
        const data = [
          ...f.history.map((h) => ({ date: h.date, Actual: h.quantity })),
          ...f.forecast.map((x) => ({ date: x.date, Forecast: x.yhat, band: [x.lower, x.upper] })),
        ];
        return (
          <>
            <div className="grid kpis" style={{ marginBottom: 12 }}>
              <Kpi label="Forecast, next 7 days" value={`${f.total_next_7_days} units`} />
              <Kpi label="Average per day (14 days)" value={f.avg_daily} />
              <Kpi label="Model" value="XGBoost" hint="global demand model" />
            </div>
            <ResponsiveContainer width="100%" height={300}>
              <ComposedChart data={data}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" />
                <XAxis dataKey="date" tickFormatter={(d) => d.slice(5)} minTickGap={20} fontSize={11} />
                <YAxis fontSize={11} />
                <Tooltip formatter={(val) => (Array.isArray(val) ? `${val[0]} - ${val[1]}` : val)} />
                <Legend />
                <Area dataKey="band" stroke="none" fill="#1B7A9C" fillOpacity={0.15} name="Approx. 80% range" />
                <Line type="monotone" dataKey="Actual" stroke="#0B3C6D" strokeWidth={2} dot={false} connectNulls />
                <Line type="monotone" dataKey="Forecast" stroke="#e8892b" strokeWidth={2.5} dot={false} connectNulls />
              </ComposedChart>
            </ResponsiveContainer>
            <div className="note">{f.note} History shows the last 30 days; forecast starts today.</div>
          </>
        );
      }}
    </Async>
  );
}

function Evaluation() {
  const { toast, refresh, version } = useApp();
  const res = useApi(() => api.evaluation(), [version]);
  const [busy, setBusy] = useState(false);

  async function retrain() {
    setBusy(true);
    try {
      await api.retrain();
      toast("Model retrained and cached on the latest sales history.", "success");
      refresh();
    } catch (e) {
      toast(e.message, "error");
    }
    setBusy(false);
  }

  return (
    <Card
      title="How good is the model? (held-out test)"
      right={<button type="button" className="btn secondary" onClick={retrain} disabled={busy}>{busy ? "Retraining..." : "Retrain model"}</button>}
    >
      <Async res={res}>
        {(e) => (
          <>
            <p style={{ marginTop: 0 }}>
              Tested on <strong>{e.test_period[0]}</strong> to <strong>{e.test_period[1]}</strong>, {e.series_evaluated} store-medicine series, forecasting {e.forecast_horizon_days} days ahead.
            </p>
            <div className="grid two">
              <Table
                rows={e.metrics}
                rowKey={(r) => r.model}
                columns={[
                  { key: "model", label: "Model", render: (r) => <strong>{r.model.replace(/_/g, " ")}</strong> },
                  { key: "wape", label: "WAPE %", align: "right" },
                  { key: "mae", label: "MAE", align: "right" },
                  { key: "rmse", label: "RMSE", align: "right" },
                  {
                    key: "imp",
                    label: "vs moving avg",
                    align: "right",
                    render: (r) => `${r.improvement_vs_moving_average_pct > 0 ? "+" : ""}${r.improvement_vs_moving_average_pct}%`,
                  },
                ]}
              />
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={e.metrics.map((m) => ({ model: m.model.replace(/_/g, " "), WAPE: m.wape }))}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e5ecf1" />
                  <XAxis dataKey="model" fontSize={11} />
                  <YAxis fontSize={11} />
                  <Tooltip />
                  <Bar dataKey="WAPE" fill="#1B7A9C" radius={[4, 4, 0, 0]} name="WAPE % (lower is better)" />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="note">{e.note} Compare models against each other rather than zero.</div>
          </>
        )}
      </Async>
    </Card>
  );
}

export default function Forecast() {
  const { currentStore, medicines } = useApp();
  const storeId = currentStore ? String(currentStore.id) : "";
  const [med, setMed] = useState(medicines[0] ? String(medicines[0].id) : "");

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Demand forecasting</h1>
          <p>XGBoost daily demand forecasts for <strong>{shortStore(currentStore?.name)}</strong>, compared against two baselines.</p>
        </div>
      </div>

      <Card
        title="Forecast for one medicine"
        right={(
          <div className="filters">
            <Badge tone="blue">{shortStore(currentStore?.name)}</Badge>
            <MedicineSelect value={med} onChange={setMed} />
          </div>
        )}
      >
        {storeId && med ? <SeriesChart storeId={storeId} medicineId={med} /> : <div className="state empty">Choose a medicine to view its forecast.</div>}
      </Card>

      <Evaluation />
    </>
  );
}
