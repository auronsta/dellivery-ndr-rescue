'use client';

import { Suspense, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  useApi,
  Pill,
  STATUS_META,
  OUTCOME_META,
  REASON_LABELS,
  statusLabel,
  outcomeLabel,
  reasonLabel,
  languageLabel,
  fmtPct,
  fmtMinutes,
  fmtInr,
  timeAgo
} from '@/components/ui';
import { usePrefs } from '@/components/AppPreferences';
import { IconBox, IconClock, IconQueue, IconCheckShield, IconRefresh } from '@/components/Icons';

/**
 * Shared Operations Console workspace supporting both Overview (with KPIs)
 * and dedicated Shipments Queue views without duplicating state or filters.
 */
export default function ConsoleWorkspace({ mode = 'overview' }) {
  return (
    <Suspense fallback={<div className="empty">Loading…</div>}>
      <ConsoleInner mode={mode} />
    </Suspense>
  );
}

function ConsoleInner({ mode }) {
  const showOverviewKpis = mode === 'overview';
  const searchParams = useSearchParams();
  const { lang, t } = usePrefs();
  const urlStatus = searchParams.get('status') || '';

  const [status, setStatus] = useState(urlStatus);
  const [reason, setReason] = useState('');
  const [language, setLanguage] = useState('');
  const [outcome, setOutcome] = useState('');
  const [date, setDate] = useState('');
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [offset, setOffset] = useState(0);
  const [clock, setClock] = useState('');

  useEffect(() => {
    setStatus(urlStatus);
    setOffset(0);
  }, [urlStatus]);

  useEffect(() => {
    const updateClock = () => {
      try {
        setClock(
          new Intl.DateTimeFormat('en-IN', {
            timeZone: 'Asia/Kolkata',
            dateStyle: 'medium',
            timeStyle: 'short'
          }).format(new Date()) + ' IST'
        );
      } catch {
        setClock(new Date().toISOString());
      }
    };
    updateClock();
    const id = setInterval(updateClock, 30000);
    return () => clearInterval(id);
  }, []);

  const url = useMemo(() => {
    const p = new URLSearchParams({ limit: '50', offset: String(offset) });
    if (status) p.set('status', status);
    if (reason) p.set('reason', reason);
    if (language) p.set('language', language);
    if (outcome) p.set('outcome', outcome);
    if (date) p.set('date', date);
    if (query) p.set('q', query);
    return `/api/conversations?${p.toString()}`;
  }, [status, reason, language, outcome, date, query, offset]);

  const { data, loading, error, reload } = useApi(url, 8000);
  const metrics = data?.metrics;
  const conversations = data?.conversations || [];
  const totalCount = data?.total ?? 0;
  const currentPage = Math.floor(offset / 50) + 1;
  const totalPages = Math.max(1, Math.ceil(totalCount / 50));

  const statusCountMap = useMemo(() => {
    const map = {};
    for (const s of metrics?.by_status || []) map[s.status] = s.n;
    return map;
  }, [metrics]);

  // Mutually distinct operational buckets (zero overlap between Awaiting Customer & With Ops Desk)
  const awaitingCount =
    (statusCountMap.outreach || 0) +
    (statusCountMap.awaiting || 0) +
    (statusCountMap.needs_input || 0) +
    (statusCountMap.pending_confirm || 0);
  const handoffCount = statusCountMap.handoff || 0;

  const STATUS_FILTERS = [
    { key: '', label: t('filterAll') },
    { key: 'outreach,awaiting,needs_input,pending_confirm', label: t('filterOpen') },
    { key: 'resolved', label: t('filterResolved') },
    { key: 'handoff', label: t('filterWithOps') },
    { key: 'opted_out', label: t('filterOptedOut') }
  ];

  function resetAll() {
    setStatus('');
    setReason('');
    setLanguage('');
    setOutcome('');
    setDate('');
    setQ('');
    setQuery('');
    setOffset(0);
  }

  const kpiCards = [
    {
      key: '',
      label: t('metricTotal'),
      value: metrics?.total ?? '—',
      hint: t('metricTotalHint'),
      tone: 'navy',
      Icon: IconBox,
      active: status === ''
    },
    {
      key: 'outreach,awaiting,needs_input,pending_confirm',
      label: t('metricAwaiting'),
      value: metrics ? awaitingCount : '—',
      hint: t('metricAwaitingHint'),
      tone: 'amber',
      Icon: IconClock,
      active: status === 'outreach,awaiting,needs_input,pending_confirm'
    },
    {
      key: 'handoff',
      label: t('metricWithOps'),
      value: metrics ? handoffCount : '—',
      hint: t('metricWithOpsHint'),
      tone: 'blue',
      Icon: IconQueue,
      active: status === 'handoff'
    },
    {
      key: 'resolved',
      label: t('metricResolved'),
      value: metrics?.resolved ?? '—',
      hint: metrics ? `${metrics.rescued ?? 0} ${t('rescuedShort')} · ${metrics.rto ?? 0} ${t('rtoShort')}` : t('metricResolvedHint'),
      tone: 'green',
      Icon: IconCheckShield,
      active: status === 'resolved'
    }
  ];

  return (
    <div>
      {/* Top Header */}
      <div className="page-head">
        <div>
          <h1 className="page-title">{showOverviewKpis ? t('consoleTitle') : t('navShipments')}</h1>
          <p className="page-sub">{showOverviewKpis ? t('consoleSub') : t('metricTotalHint')}</p>
        </div>
        <div className="row">
          {clock && <span className="pill blue" aria-label="Current IST time">{clock}</span>}
          <span className="live"><i aria-hidden="true" /> {t('liveLabel')}</span>
          <button type="button" className="btn" onClick={reload} disabled={loading}>
            <IconRefresh style={{ width: 15, height: 15 }} />
            <span>{loading ? t('refreshing') : t('refreshBtn')}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="notice error" role="alert">
          {t('errorBanner')} ({error})
        </div>
      )}

      {showOverviewKpis && (
        <>
          {/* 4 Mutually Exclusive, Clickable Metric Cards */}
          <div className="cards-4">
            {kpiCards.map(({ key, label, value, hint, tone, Icon, active }) => (
              <button
                type="button"
                key={label}
                className={`kpi-card-btn ${active ? 'active' : ''}`}
                onClick={() => { setStatus(key); setOffset(0); }}
                aria-pressed={active}
              >
                <div className="kpi-card-top">
                  <span className="label">{label}</span>
                  <span className={`icon-badge ${tone}`}>
                    <Icon />
                  </span>
                </div>
                <div className="value">{value}</div>
                <div className="hint">{hint}</div>
              </button>
            ))}
          </div>

          {/* Derived Secondary Metrics Strip */}
          <div className="summary-strip" aria-label="Secondary metrics">
            <div className="summary-item">
              <span className="muted">{t('summaryRescued')}:</span>
              <strong>{metrics ? `${metrics.rescued ?? 0} (${fmtPct(metrics.rescue_rate)})` : '—'}</strong>
            </div>
            <div className="summary-item">
              <span className="muted">{t('summaryMedianResolve')}:</span>
              <strong>{metrics ? fmtMinutes(metrics.median_resolve_minutes) : '—'}</strong>
            </div>
            <div className="summary-item">
              <span className="muted">{t('summaryCostPerRescued')}:</span>
              <strong>{metrics ? fmtInr(metrics.cost_per_rescued_inr) : '—'}</strong>
            </div>
            <div className="summary-item">
              <span className="muted">{t('summaryOptOut')}:</span>
              <strong>{metrics ? (metrics.opted_out ?? 0) : '—'}</strong>
            </div>
          </div>
        </>
      )}

      {/* Shipments & Recovery Queue */}
      <section id="shipments" className="panel" aria-label={t('navShipments')}>
        <div className="panel-head">
          <h2 className="panel-title" style={{ margin: 0 }}>{t('navShipments')}</h2>
          <span className="small muted">{loading ? t('loadingData') : `${t('showingCount')} ${conversations.length} ${t('ofTotal')} ${totalCount}`}</span>
        </div>

        {/* Clean Two-Row Search & Filter Bar */}
        <div className="filters-stack">
          <div className="filter-row">
            <div className="row" role="group" aria-label={t('colStatus')}>
              {STATUS_FILTERS.map((s) => (
                <button
                  type="button"
                  key={s.key}
                  className={`chip ${status === s.key ? 'active' : ''}`}
                  onClick={() => { setStatus(s.key); setOffset(0); }}
                >
                  {s.label}
                </button>
              ))}
            </div>

            <form
              onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); setOffset(0); }}
              className="row search-form"
            >
              <input
                type="search"
                className="input-sm"
                aria-label={t('searchPlaceholder')}
                placeholder={t('searchPlaceholder')}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                style={{ flex: 1, minWidth: 0, width: '100%' }}
              />
              <button className="btn primary btn-sm" type="submit">{t('searchBtn')}</button>
              {(status || reason || language || outcome || date || query) && (
                <button type="button" className="btn btn-sm" onClick={resetAll}>{t('clearFilters')}</button>
              )}
            </form>
          </div>

          <div className="filter-row secondary">
            <select aria-label={t('colReason')} className="input-sm" value={reason} onChange={(e) => { setReason(e.target.value); setOffset(0); }}>
              <option value="">{t('allReasons')}</option>
              {Object.keys(REASON_LABELS).map((k) => <option key={k} value={k}>{reasonLabel(k, lang)}</option>)}
            </select>

            <select aria-label={t('colLanguage')} className="input-sm" value={language} onChange={(e) => { setLanguage(e.target.value); setOffset(0); }}>
              <option value="">{t('allLanguages')}</option>
              <option value="en">English</option>
              <option value="hi">हिंदी</option>
              <option value="hinglish">Hinglish</option>
              <option value="ta">தமிழ்</option>
            </select>

            <select aria-label={t('colOutcome')} className="input-sm" value={outcome} onChange={(e) => { setOutcome(e.target.value); setOffset(0); }}>
              <option value="">{t('allOutcomes')}</option>
              {Object.keys(OUTCOME_META).map((k) => <option key={k} value={k}>{outcomeLabel(k, lang)}</option>)}
            </select>

            <label className="row small muted" style={{ gap: 6 }}>
              <span>{t('dateFilterLabel')}:</span>
              <input type="date" className="input-sm" aria-label={t('dateFilterLabel')} value={date} onChange={(e) => { setDate(e.target.value); setOffset(0); }} />
            </label>
          </div>
        </div>

        {/* Desktop Table */}
        <div className="table-wrap desktop-table">
          <table className="list">
            <thead>
              <tr>
                <th scope="col">{t('colAwb')}</th>
                <th scope="col">{t('colCustomer')}</th>
                <th scope="col">{t('colReason')}</th>
                <th scope="col">{t('colLanguage')}</th>
                <th scope="col">{t('colStatus')}</th>
                <th scope="col">{t('colOutcome')}</th>
                <th scope="col">{t('colLastUpdate')}</th>
                <th scope="col">{t('colActions')}</th>
              </tr>
            </thead>
            <tbody>
              {loading && !conversations.length && (
                <tr>
                  <td colSpan={8}><div className="empty">{t('loadingData')}</div></td>
                </tr>
              )}
              {conversations.map((c) => (
                <tr key={c.id}>
                  <td>
                    <Link href={`/console/conversations/${c.id}`} className="awb" style={{ textDecoration: 'underline' }}>
                      {c.awb}
                    </Link>
                    <div className="small muted">{c.brand}</div>
                  </td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{c.customer_name || '—'}</div>
                    <div className="small muted mono">{c.customer_phone || '—'}</div>
                  </td>
                  <td className="small">{reasonLabel(c.reason_code, lang)}</td>
                  <td>{languageLabel(c.language)}</td>
                  <td>
                    <Pill tone={STATUS_META[c.status]?.tone || 'gray'}>{statusLabel(c.status, lang)}</Pill>
                  </td>
                  <td>
                    {c.outcome_action ? (
                      <Pill tone={OUTCOME_META[c.outcome_action]?.tone || 'gray'}>{outcomeLabel(c.outcome_action, lang)}</Pill>
                    ) : (
                      <span className="muted small">—</span>
                    )}
                  </td>
                  <td className="small muted">{timeAgo(c.last_message_at || c.started_at)}</td>
                  <td>
                    <div className="row" style={{ gap: 6 }}>
                      <Link href={`/console/conversations/${c.id}`} className="btn btn-sm">{t('actionView')}</Link>
                      <Link href={c.chat_token ? `/c/${c.id}?t=${c.chat_token}` : `/c/${c.id}`} className="btn btn-sm secondary">{t('actionChat')}</Link>
                    </div>
                  </td>
                </tr>
              ))}
              {!conversations.length && !loading && (
                <tr>
                  <td colSpan={8}><div className="empty">{t('emptyConversations')}</div></td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Mobile Card View (< 720px) */}
        <div className="mobile-cards">
          {loading && !conversations.length && <div className="empty">{t('loadingData')}</div>}
          {conversations.map((c) => (
            <article className="mobile-shipment-card" key={c.id}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                <div>
                  <div className="awb">{c.awb}</div>
                  <div className="small muted">{c.brand} · {c.customer_name || '—'} ({c.customer_phone || '—'})</div>
                </div>
                <Pill tone={STATUS_META[c.status]?.tone || 'gray'}>{statusLabel(c.status, lang)}</Pill>
              </div>
              <div className="small">
                <strong>{t('colReason')}:</strong> {reasonLabel(c.reason_code, lang)} · <strong>{t('colLanguage')}:</strong> {languageLabel(c.language)}
              </div>
              <div className="row" style={{ justifyContent: 'space-between', marginTop: 4 }}>
                <span className="small muted">{timeAgo(c.last_message_at || c.started_at)}</span>
                <div className="row" style={{ gap: 6 }}>
                  <Link href={`/console/conversations/${c.id}`} className="btn btn-sm">{t('actionView')}</Link>
                  <Link href={c.chat_token ? `/c/${c.id}?t=${c.chat_token}` : `/c/${c.id}`} className="btn btn-sm secondary">{t('actionChat')}</Link>
                </div>
              </div>
            </article>
          ))}
          {!conversations.length && !loading && <div className="empty">{t('emptyConversations')}</div>}
        </div>

        {/* Pagination */}
        <div className="pagination-bar">
          <span className="small muted">
            {loading ? t('loadingData') : `${t('showingCount')} ${conversations.length} ${t('ofTotal')} ${totalCount} · ${t('pageOf')} ${currentPage} / ${totalPages}`}
          </span>
          <div className="row">
            <button type="button" className="btn btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>
              {t('prevPage')}
            </button>
            <button type="button" className="btn btn-sm" disabled={offset + 50 >= totalCount} onClick={() => setOffset(offset + 50)}>
              {t('nextPage')}
            </button>
          </div>
        </div>
      </section>

      <p className="footer-note">{t('privacyFooter')}</p>
    </div>
  );
}
