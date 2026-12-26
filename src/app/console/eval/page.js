'use client';

import { useState } from 'react';
import { useApi, useToast, opsHeaders, fmtPct, fmtInr } from '@/components/ui';
import { usePrefs } from '@/components/AppPreferences';

export default function EvalPage() {
  const { t } = usePrefs();
  const { data, error, reload } = useApi('/api/eval/runs', 5000);
  const [running, setRunning] = useState(false);
  const [toast, setToast] = useToast();
  const runs = data?.runs || [];
  const latest = runs[0];

  async function start() {
    setRunning(true);
    try {
      const res = await fetch('/api/eval/runs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...opsHeaders() },
        body: JSON.stringify({ limit: 300, concurrency: 4 })
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.error?.message || `HTTP ${res.status}`);
      setToast(t('runningEval'));
      reload();
    } catch (err) {
      setToast(err.message);
    } finally {
      setRunning(false);
    }
  }

  const report = latest?.report;

  return (
    <div>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t('analyticsTitle')}</h1>
          <p className="page-sub">{t('analyticsSub')}</p>
        </div>
        <button type="button" className="btn primary" onClick={start} disabled={running || latest?.status === 'running'}>
          {latest?.status === 'running' ? t('runningEval') : t('runEvalBtn')}
        </button>
      </div>

      {error && (
        <div className="notice error" role="alert" style={{ marginBottom: 14 }}>
          {t('errorBanner')} ({error})
        </div>
      )}

      {latest?.status === 'running' && (
        <div className="notice" role="status">{latest.id} — {t('runningEval')}</div>
      )}

      {report && (
        <>
          <div className="eval-grid">
            <div className="card accent"><div className="label">{t('evalAccuracy')}</div><div className="value">{fmtPct(report.accuracy)}</div></div>
            <div className="card"><div className="label">{t('evalCorrect')}</div><div className="value">{report.correct} / {report.total}</div></div>
            <div className="card"><div className="label">{t('evalRescued')}</div><div className="value">{report.rescued}</div></div>
            <div className="card"><div className="label">{t('evalCost')}</div><div className="value">{fmtInr(report.cost_per_rescued_inr)}</div></div>
          </div>

          <div className="grid-equal" style={{ marginBottom: 16 }}>
            <section className="panel">
              <div className="panel-head"><h2 className="panel-title" style={{ margin: 0 }}>{t('evalByAction')}</h2></div>
              <div style={{ padding: '10px 0 14px' }}>
                {Object.entries(report.by_action || {}).map(([action, v]) => (
                  <div className="bar-row" key={action}>
                    <span>{action}</span>
                    <span className="bar-track">
                      <span className="bar-fill" style={{ width: `${v.total ? (v.correct / v.total) * 100 : 0}%` }} />
                    </span>
                    <span className="mono small">{v.correct}/{v.total}</span>
                  </div>
                ))}
              </div>
            </section>
            <section className="panel">
              <div className="panel-head"><h2 className="panel-title" style={{ margin: 0 }}>{t('evalByLanguage')}</h2></div>
              <div style={{ padding: '10px 0 14px' }}>
                {Object.entries(report.by_language || {}).map(([langKey, v]) => (
                  <div className="bar-row" key={langKey}>
                    <span>{langKey}</span>
                    <span className="bar-track">
                      <span className="bar-fill" style={{ width: `${v.total ? (v.correct / v.total) * 100 : 0}%`, background: 'var(--success)' }} />
                    </span>
                    <span className="mono small">{v.correct}/{v.total}</span>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </>
      )}

      <section className="panel">
        <div className="panel-head"><h2 className="panel-title" style={{ margin: 0 }}>{t('evalRunsTable')}</h2></div>
        <div className="table-wrap">
          <table className="list">
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">Mode</th>
                <th scope="col">{t('colStatus')}</th>
                <th scope="col">{t('evalAccuracy')}</th>
                <th scope="col">{t('evalRescued')}</th>
                <th scope="col">{t('evalCost')}</th>
                <th scope="col">{t('colLastUpdate')}</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td className="mono small">{r.id}</td>
                  <td>{r.mode}</td>
                  <td>{r.status}</td>
                  <td>{r.accuracy != null ? fmtPct(r.accuracy) : '—'}</td>
                  <td>{r.rescued ?? '—'}</td>
                  <td>{r.report?.cost_per_rescued_inr != null ? fmtInr(r.report.cost_per_rescued_inr) : '—'}</td>
                  <td className="small muted">{r.finished_at || '—'}</td>
                </tr>
              ))}
              {!runs.length && (
                <tr><td colSpan={7}><div className="empty">{t('emptyConversations')}</div></td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {toast && <div className="toast" role="status" aria-live="polite">{toast}</div>}
    </div>
  );
}
