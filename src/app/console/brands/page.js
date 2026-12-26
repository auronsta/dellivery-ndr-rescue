'use client';

import { useState } from 'react';
import { useApi, useToast, opsHeaders } from '@/components/ui';
import { usePrefs } from '@/components/AppPreferences';

const ALL_ACTIONS = ['reattempt', 'address_update', 'prepaid', 'rto', 'opt_out'];
const ALL_LANGUAGES = [
  { key: 'en', label: 'English' },
  { key: 'hi', label: 'हिंदी' },
  { key: 'hinglish', label: 'Hinglish' },
  { key: 'ta', label: 'தமிழ்' }
];

export default function BrandsPage() {
  const { t } = usePrefs();
  const { data, error, reload } = useApi('/api/brands', 10000);
  const [drafts, setDrafts] = useState({});
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useToast();
  const brands = data?.brands || [];

  function draftFor(b) {
    return drafts[b.brand] || { tone: b.tone, allowed_actions: b.allowed_actions, languages: b.languages };
  }

  function update(brand, patch) {
    setDrafts((d) => {
      const current = d[brand] || brands.find((x) => x.brand === brand) || {};
      return { ...d, [brand]: { ...current, ...patch } };
    });
  }

  async function save(b) {
    setBusy(true);
    try {
      const res = await fetch('/api/brands', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...opsHeaders() },
        body: JSON.stringify({ brand: b.brand, ...draftFor(b) })
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.error?.message || `HTTP ${res.status}`);
      setToast(`${b.brand} saved`);
      reload();
    } catch (err) {
      setToast(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t('settingsTitle')}</h1>
          <p className="page-sub">{t('settingsSub')}</p>
        </div>
      </div>

      {error && (
        <div className="notice error" role="alert" style={{ marginBottom: 14 }}>
          {t('errorBanner')} ({error})
        </div>
      )}

      <div className="panel">
        <div className="panel-head">
          <span className="panel-title">{brands.length}</span>
        </div>

        <div className="table-wrap desktop-table">
          <table className="list">
            <thead>
              <tr>
                <th scope="col">{t('colBrand')}</th>
                <th scope="col">{t('colTone')}</th>
                <th scope="col">{t('colAllowedActions')}</th>
                <th scope="col">{t('colLanguages')}</th>
                <th scope="col">{t('colActions')}</th>
              </tr>
            </thead>
            <tbody>
              {brands.map((b) => {
                const d = draftFor(b);
                return (
                  <tr key={b.brand}>
                    <td style={{ fontWeight: 700, color: 'var(--navy)' }}>{b.brand}</td>
                    <td>
                      <select aria-label={`${b.brand} ${t('colTone')}`} className="input-sm" value={d.tone} onChange={(e) => update(b.brand, { tone: e.target.value })}>
                        <option value="warm">{t('toneWarm')}</option>
                        <option value="formal">{t('toneFormal')}</option>
                        <option value="short">{t('toneShort')}</option>
                      </select>
                    </td>
                    <td>
                      <div className="row" style={{ gap: 10 }}>
                        {ALL_ACTIONS.map((a) => (
                          <label key={a} className="small row" style={{ gap: 4 }}>
                            <input
                              type="checkbox"
                              checked={d.allowed_actions.includes(a)}
                              onChange={(e) => {
                                const next = e.target.checked ? [...d.allowed_actions, a] : d.allowed_actions.filter((x) => x !== a);
                                update(b.brand, { allowed_actions: next });
                              }}
                            />
                            <span>{a}</span>
                          </label>
                        ))}
                      </div>
                    </td>
                    <td>
                      <div className="row" style={{ gap: 10 }}>
                        {ALL_LANGUAGES.map((l) => (
                          <label key={l.key} className="small row" style={{ gap: 4 }}>
                            <input
                              type="checkbox"
                              checked={d.languages.includes(l.key)}
                              onChange={(e) => {
                                const next = e.target.checked ? [...d.languages, l.key] : d.languages.filter((x) => x !== l.key);
                                update(b.brand, { languages: next });
                              }}
                            />
                            <span>{l.label}</span>
                          </label>
                        ))}
                      </div>
                    </td>
                    <td>
                      <button type="button" className="btn primary btn-sm" disabled={busy} onClick={() => save(b)}>
                        {t('saveBtn')}
                      </button>
                    </td>
                  </tr>
                );
              })}
              {!brands.length && (
                <tr><td colSpan={5}><div className="empty">{t('emptyConversations')}</div></td></tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="mobile-cards">
          {brands.map((b) => {
            const d = draftFor(b);
            return (
              <article className="mobile-shipment-card" key={b.brand}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <strong style={{ color: 'var(--navy)' }}>{b.brand}</strong>
                  <button type="button" className="btn primary btn-sm" disabled={busy} onClick={() => save(b)}>{t('saveBtn')}</button>
                </div>
                <select aria-label={`${b.brand} ${t('colTone')}`} className="input-sm" value={d.tone} onChange={(e) => update(b.brand, { tone: e.target.value })}>
                  <option value="warm">{t('toneWarm')}</option>
                  <option value="formal">{t('toneFormal')}</option>
                  <option value="short">{t('toneShort')}</option>
                </select>
                <div className="row" style={{ gap: 8 }}>
                  {ALL_ACTIONS.map((a) => (
                    <label key={a} className="small row" style={{ gap: 4 }}>
                      <input
                        type="checkbox"
                        checked={d.allowed_actions.includes(a)}
                        onChange={(e) => {
                          const next = e.target.checked ? [...d.allowed_actions, a] : d.allowed_actions.filter((x) => x !== a);
                          update(b.brand, { allowed_actions: next });
                        }}
                      />
                      <span>{a}</span>
                    </label>
                  ))}
                </div>
              </article>
            );
          })}
        </div>
      </div>

      {toast && <div className="toast" role="status" aria-live="polite">{toast}</div>}
    </div>
  );
}
