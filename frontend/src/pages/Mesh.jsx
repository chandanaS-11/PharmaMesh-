import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import {
  Async,
  Badge,
  Card,
  ConfirmModal,
  Empty,
  Field,
  Kpi,
  Pagination,
  Select,
  Table,
  expiryBadge,
  money,
  num,
  shortStore,
  useApi,
  useApp,
  usePagination,
} from "../ui.jsx";

const STATUS_TONE = { pending: "yellow", approved: "green", rejected: "grey" };

export default function Mesh() {
  const { currentStore, stores, toast, refresh, version } = useApp();
  const myStoreId = currentStore?.id;
  const recs = useApi(() => api.meshRecommendations(), [myStoreId, version]);
  const transfers = useApi(() => api.transfers({}), [myStoreId, version]);

  const [search, setSearch] = useState("");
  const [partnerStore, setPartnerStore] = useState("");
  const [direction, setDirection] = useState("all");
  const [historyStatus, setHistoryStatus] = useState("all");
  const [sortBy, setSortBy] = useState("value");
  const [busyKey, setBusyKey] = useState(null);
  const [modal, setModal] = useState(null); // { kind: 'approve'|'reject'|'create_approve', transfer?, rec? }
  const [modalBusy, setModalBusy] = useState(false);

  const reloadAll = () => {
    recs.reload();
    transfers.reload();
    refresh();
  };

  const allTransfers = transfers.data || [];
  const pendingTransfers = useMemo(() => allTransfers.filter((t) => t.status === "pending"), [allTransfers]);
  const historyTransfers = useMemo(() => allTransfers.filter((t) => t.status !== "pending"), [allTransfers]);
  const approvedCount = useMemo(() => historyTransfers.filter((t) => t.status === "approved").length, [historyTransfers]);
  const rejectedCount = useMemo(() => historyTransfers.filter((t) => t.status === "rejected").length, [historyTransfers]);

  const pendingKeySet = useMemo(() => {
    const map = new Map();
    pendingTransfers.forEach((t) => map.set(`${t.from_store_id}-${t.to_store_id}-${t.batch_id}`, t.id));
    return map;
  }, [pendingTransfers]);

  const partnerOptions = useMemo(
    () => stores.filter((s) => s.id !== myStoreId),
    [stores, myStoreId],
  );

  const matchesSearchAndStore = (item) => {
    const q = search.trim().toLowerCase();
    if (q) {
      const med = (item.medicine_name || "").toLowerCase();
      const batch = (item.batch_no || "").toLowerCase();
      if (!med.includes(q) && !batch.includes(q)) return false;
    }
    if (partnerStore) {
      const pid = Number(partnerStore);
      if (item.from_store_id !== pid && item.to_store_id !== pid) return false;
    }
    if (direction === "outgoing" && item.from_store_id !== myStoreId) return false;
    if (direction === "incoming" && item.to_store_id !== myStoreId) return false;
    return true;
  };

  const filteredRecs = useMemo(() => {
    const list = (recs.data?.recommendations || []).filter(matchesSearchAndStore);
    return [...list].sort((a, b) => {
      if (sortBy === "expiry") return a.expiry_date.localeCompare(b.expiry_date);
      if (sortBy === "qty") return b.quantity - a.quantity;
      return b.value_saved - a.value_saved;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recs.data, search, partnerStore, direction, sortBy, myStoreId]);

  const filteredPending = useMemo(() => {
    const list = pendingTransfers.filter(matchesSearchAndStore);
    return [...list].sort((a, b) => {
      if (sortBy === "expiry") return a.expiry_date.localeCompare(b.expiry_date);
      if (sortBy === "qty") return b.quantity - a.quantity;
      return b.created_at.localeCompare(a.created_at);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingTransfers, search, partnerStore, direction, sortBy, myStoreId]);

  const filteredHistory = useMemo(() => {
    const list = historyTransfers
      .filter((t) => historyStatus === "all" || t.status === historyStatus)
      .filter(matchesSearchAndStore);
    return [...list].sort((a, b) => {
      if (sortBy === "expiry") return a.expiry_date.localeCompare(b.expiry_date);
      if (sortBy === "qty") return b.quantity - a.quantity;
      return (b.decided_at || b.created_at).localeCompare(a.decided_at || a.created_at);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [historyTransfers, historyStatus, search, partnerStore, direction, sortBy, myStoreId]);

  const historyPaging = usePagination(filteredHistory, 10);

  async function createRequestOnly(r) {
    const key = `${r.from_store_id}-${r.to_store_id}-${r.batch_id}`;
    setBusyKey(key);
    try {
      const t = await api.createTransfer({
        from_store_id: r.from_store_id,
        to_store_id: r.to_store_id,
        batch_id: r.batch_id,
        quantity: r.quantity,
        note: r.reason,
      });
      toast(`Transfer request #${t.id} created.`, "success");
      reloadAll();
    } catch (err) {
      toast(err.message, "error");
    }
    setBusyKey(null);
  }

  async function confirmModalAction() {
    if (!modal) return;
    setModalBusy(true);
    try {
      if (modal.kind === "create_approve") {
        const r = modal.rec;
        const t = await api.createTransfer({
          from_store_id: r.from_store_id,
          to_store_id: r.to_store_id,
          batch_id: r.batch_id,
          quantity: r.quantity,
          note: r.reason,
        });
        await api.approveTransfer(t.id);
        toast(`Transfer #${t.id} approved: ${r.quantity} x ${r.medicine_name} moved.`, "success");
      } else if (modal.kind === "approve") {
        await api.approveTransfer(modal.transfer.id);
        toast(`Transfer #${modal.transfer.id} approved. Stock moved.`, "success");
      } else if (modal.kind === "reject") {
        await api.rejectTransfer(modal.transfer.id);
        toast(`Transfer #${modal.transfer.id} rejected and reserved stock released.`, "info");
      }
      setModal(null);
      reloadAll();
    } catch (err) {
      toast(err.message, "error");
    }
    setModalBusy(false);
  }

  const recCount = recs.data ? recs.data.recommendations.length : 0;
  const potentialSaved = recs.data ? recs.data.total_value_saved : 0;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Mesh Transfers</h1>
          <p>Rebalance expiring surplus between pharmacy stores. Pending requests reserve stock until approved or rejected.</p>
        </div>
      </div>

      {/* Section 1: Overview */}
      <div className="grid kpis">
        <Kpi label="Recommended transfers" value={recs.loading && !recs.data ? "..." : num(recCount)} hint="matched to your store" />
        <Kpi label="Potential value saved" value={recs.loading && !recs.data ? "..." : money(potentialSaved)} tone="green" hint="estimated at cost" />
        <Kpi label="Pending approvals" value={num(pendingTransfers.length)} tone={pendingTransfers.length ? "orange" : ""} hint="reserving stock" />
        <Kpi label="Approved transfers" value={num(approvedCount)} tone="green" hint="completed moves" />
        <Kpi label="Rejected transfers" value={num(rejectedCount)} hint="declined / cancelled" />
      </div>

      {/* Filters & Sort */}
      <Card>
        <div className="filters">
          <Field label="Search medicine or batch">
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="e.g. Paracetamol or B01..."
            />
          </Field>
          <Select label="Partner store" value={partnerStore} onChange={setPartnerStore}>
            <option value="">All partner stores</option>
            {partnerOptions.map((s) => (
              <option key={s.id} value={s.id}>{shortStore(s.name)}</option>
            ))}
          </Select>
          <Select label="Direction" value={direction} onChange={setDirection}>
            <option value="all">All (outgoing &amp; incoming)</option>
            <option value="outgoing">Outgoing from {shortStore(currentStore?.name)}</option>
            <option value="incoming">Incoming to {shortStore(currentStore?.name)}</option>
          </Select>
          <Select label="Sort by" value={sortBy} onChange={setSortBy}>
            <option value="value">Value saved (high to low)</option>
            <option value="expiry">Expiry date (soonest)</option>
            <option value="qty">Quantity (high to low)</option>
            <option value="date">Date (newest first)</option>
          </Select>
        </div>
      </Card>

      {/* Section 2: Recommended Transfers */}
      <Card
        title={`Recommended Transfers (${filteredRecs.length})`}
        right={recs.data?.rules && (
          <span className="muted">
            Min shelf life {recs.data.rules.min_shelf_days_to_transfer}d &bull; Target cover {recs.data.rules.target_cover_days}d
          </span>
        )}
      >
        <Async res={recs}>
          {() => filteredRecs.length === 0 ? (
            <Empty>No transfer recommendations match your current filters.</Empty>
          ) : (
            <div className="rec-grid">
              {filteredRecs.map((r) => {
                const key = `${r.from_store_id}-${r.to_store_id}-${r.batch_id}`;
                const existingPendingId = pendingKeySet.get(key);
                const isOutgoing = r.from_store_id === myStoreId;
                return (
                  <article className="rec" key={key}>
                    <div className="rec-top">
                      <div>
                        <div className="route">
                          {shortStore(r.from_store_name)}
                          <span className="arrow" aria-hidden="true">{"\u2192"}</span>
                          {shortStore(r.to_store_name)}
                        </div>
                        <div className="rec-med">
                          <strong>{r.medicine_name}</strong>{" "}
                          <span className="muted">Batch {r.batch_no}</span>
                        </div>
                      </div>
                      <div className="rec-badges">
                        <Badge tone={isOutgoing ? "blue" : "orange"}>
                          {isOutgoing ? "Outgoing surplus" : "Incoming shortage"}
                        </Badge>
                        <Badge tone="green">Saves {money(r.value_saved)}</Badge>
                      </div>
                    </div>

                    <div className="rec-stats">
                      <div><span className="muted">Expiry</span><strong>{r.expiry_date}</strong> {expiryBadge(r.days_to_expiry)}</div>
                      <div><span className="muted">Transfer qty</span><strong>{num(r.quantity)} units</strong></div>
                      <div><span className="muted">Available transferable</span><strong>{num(r.available_transferable_qty)} units</strong></div>
                      <div><span className="muted">Destination shortage</span><strong>{num(r.destination_shortage_qty)} units ({r.receiver_days_of_cover}d cover)</strong></div>
                      <div><span className="muted">Distance</span><strong>{r.distance_km} km</strong></div>
                    </div>

                    <p className="reason">{r.reason}</p>

                    <div className="rec-actions">
                      {existingPendingId ? (
                        <button type="button" className="btn secondary" disabled>
                          Pending request #{existingPendingId}
                        </button>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="btn secondary"
                            disabled={busyKey === key}
                            onClick={() => createRequestOnly(r)}
                          >
                            {busyKey === key ? "Creating..." : isOutgoing ? "Create transfer request" : "Request stock"}
                          </button>
                          {isOutgoing && (
                            <button
                              type="button"
                              className="btn success"
                              disabled={busyKey === key}
                              onClick={() => setModal({ kind: "create_approve", rec: r })}
                            >
                              Create &amp; approve
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </Async>
      </Card>

      {/* Section 3: Pending Requests */}
      <Card title={`Pending Requests (${filteredPending.length})`}>
        <Async res={transfers}>
          {() => (
            <Table
              rows={filteredPending}
              rowKey={(t) => t.id}
              empty="No pending transfer requests."
              columns={[
                { key: "id", label: "ID", render: (t) => `#${t.id}` },
                { key: "medicine_name", label: "Medicine", render: (t) => <strong>{t.medicine_name}</strong> },
                { key: "batch_no", label: "Batch" },
                { key: "from", label: "Source", render: (t) => shortStore(t.from_store_name) },
                { key: "to", label: "Destination", render: (t) => shortStore(t.to_store_name) },
                { key: "quantity", label: "Qty", align: "right", render: (t) => num(t.quantity) },
                { key: "expiry_date", label: "Expiry" },
                { key: "created_at", label: "Requested", render: (t) => t.created_at.replace("T", " ").slice(0, 16) },
                { key: "status", label: "Status", render: (t) => <Badge tone={STATUS_TONE[t.status]}>{t.status}</Badge> },
                {
                  key: "actions",
                  label: "Actions",
                  render: (t) => {
                    const canApprove = t.from_store_id === myStoreId;
                    return (
                      <div className="table-actions">
                        {canApprove ? (
                          <button
                            type="button"
                            className="btn small success"
                            onClick={() => setModal({ kind: "approve", transfer: t })}
                          >
                            Approve
                          </button>
                        ) : (
                          <span className="muted" style={{ fontSize: 12 }}>Source approval needed</span>
                        )}
                        <button
                          type="button"
                          className="btn small danger"
                          onClick={() => setModal({ kind: "reject", transfer: t })}
                        >
                          {canApprove ? "Reject" : "Cancel"}
                        </button>
                      </div>
                    );
                  },
                },
              ]}
            />
          )}
        </Async>
      </Card>

      {/* Section 4: Transfer History */}
      <Card
        title={`Transfer History (${filteredHistory.length})`}
        right={(
          <div className="chips" role="group" aria-label="Filter history status">
            {[["all", "All"], ["approved", "Approved"], ["rejected", "Rejected"]].map(([k, label]) => (
              <button
                type="button"
                key={k}
                className={"chip " + (historyStatus === k ? "on" : "")}
                onClick={() => setHistoryStatus(k)}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      >
        <Async res={transfers}>
          {() => (
            <>
              <Table
                rows={historyPaging.paged}
                rowKey={(t) => t.id}
                empty="No completed or rejected transfers match these filters."
                columns={[
                  { key: "id", label: "ID", render: (t) => `#${t.id}` },
                  { key: "status", label: "Status", render: (t) => <Badge tone={STATUS_TONE[t.status]}>{t.status}</Badge> },
                  { key: "medicine_name", label: "Medicine", render: (t) => <strong>{t.medicine_name}</strong> },
                  { key: "batch_no", label: "Batch", render: (t) => `${t.batch_no} (exp ${t.expiry_date})` },
                  { key: "route", label: "Route", render: (t) => `${shortStore(t.from_store_name)} \u2192 ${shortStore(t.to_store_name)}` },
                  { key: "quantity", label: "Qty", align: "right", render: (t) => num(t.quantity) },
                  { key: "val", label: "Cost value", align: "right", render: (t) => money(t.value_at_cost) },
                  { key: "decided_at", label: "Decided", render: (t) => (t.decided_at || t.created_at).replace("T", " ").slice(0, 16) },
                ]}
              />
              <Pagination
                page={historyPaging.page}
                totalPages={historyPaging.totalPages}
                total={historyPaging.total}
                onPageChange={historyPaging.setPage}
              />
            </>
          )}
        </Async>
      </Card>

      <ConfirmModal
        open={Boolean(modal)}
        busy={modalBusy}
        title={
          modal?.kind === "reject"
            ? `Reject transfer #${modal?.transfer?.id}?`
            : modal?.kind === "approve"
              ? `Approve transfer #${modal?.transfer?.id}?`
              : "Create and approve stock transfer?"
        }
        confirmLabel={modal?.kind === "reject" ? "Yes, reject transfer" : "Yes, approve & move stock"}
        confirmTone={modal?.kind === "reject" ? "danger" : "success"}
        onCancel={() => setModal(null)}
        onConfirm={confirmModalAction}
      >
        {modal && (
          <div className="modal-summary">
            <div><strong>Medicine:</strong> {(modal.transfer || modal.rec).medicine_name} (Batch {(modal.transfer || modal.rec).batch_no})</div>
            <div><strong>Route:</strong> {shortStore((modal.transfer || modal.rec).from_store_name)} {"\u2192"} {shortStore((modal.transfer || modal.rec).to_store_name)}</div>
            <div><strong>Quantity:</strong> {num((modal.transfer || modal.rec).quantity)} units (expires {(modal.transfer || modal.rec).expiry_date})</div>
            <p className="note" style={{ marginBottom: 0 }}>
              {modal.kind === "reject"
                ? "Rejecting releases any reserved units back to your store's sellable stock."
                : "Approving immediately deducts stock from the source store and adds it to the destination store."}
            </p>
          </div>
        )}
      </ConfirmModal>
    </>
  );
}
