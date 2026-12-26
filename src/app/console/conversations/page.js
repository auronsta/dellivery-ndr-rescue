'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useApi, Pill, STATUS_META, statusLabel, reasonLabel, languageLabel, timeAgo } from '@/components/ui';
import { usePrefs } from '@/components/AppPreferences';

export default function ConversationsListPage() {
  const { lang, t } = usePrefs();
  const [filter, setFilter] = useState('outreach,awaiting,needs_input,pending_confirm,handoff');
  const { data, loading, error, reload } = useApi(`/api/conversations?limit=80${filter ? `&status=${filter}` : ''}`, 8000);
  const rows = data?.conversations || [];

  return (
    <div>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t('convsTitle')}</h1>
          <p className="page-sub">{t('convsSub')}</p>
        </div>
        <button type="button" className="btn" onClick={reload} disabled={loading}>
          {loading ? t('refreshing') : t('refreshBtn')}
        </button>
      </div>

      {error && (
        <div className="notice error" role="alert" style={{ marginBottom: 14 }}>
          {t('errorBanner')} ({error})
        </div>
      )}

      <div className="panel">
        <div className="filters">
          {[
            { k: 'outreach,awaiting,needs_input,pending_confirm,handoff', l: t('filterOpen') },
            { k: 'handoff', l: t('filterWithOps') },
            { k: 'resolved', l: t('filterResolved') },
            { k: '', l: t('filterAll') }
          ].map((f) => (
            <button type="button" key={f.k} className={`chip ${filter === f.k ? 'active' : ''}`} onClick={() => setFilter(f.k)}>
              {f.l}
            </button>
          ))}
        </div>

        <div className="timeline">
          {rows.map((c) => (
            <div key={c.id} className="tl-item" style={{ gridTemplateColumns: '1fr auto', padding: '14px 4px', alignItems: 'center' }}>
              <div>
                <div className="row" style={{ gap: 10 }}>
                  <Link href={`/console/conversations/${c.id}`} className="awb" style={{ textDecoration: 'underline' }}>
                    {c.awb}
                  </Link>
                  <Pill tone={STATUS_META[c.status]?.tone || 'gray'}>{statusLabel(c.status, lang)}</Pill>
                  <span className="small muted">{c.brand} · {languageLabel(c.language)} · {reasonLabel(c.reason_code, lang)}</span>
                </div>
                <div className="small muted" style={{ marginTop: 6 }}>
                  {c.last_message?.text || '—'} · {timeAgo(c.last_message_at || c.started_at)}
                </div>
              </div>
              <div className="row">
                <Link href={`/console/conversations/${c.id}`} className="btn btn-sm">{t('actionView')}</Link>
                <Link href={c.chat_token ? `/c/${c.id}?t=${c.chat_token}` : `/c/${c.id}`} className="btn btn-sm secondary">{t('actionChat')}</Link>
              </div>
            </div>
          ))}
          {!rows.length && !loading && <div className="empty">{t('emptyConversations')}</div>}
        </div>
      </div>
    </div>
  );
}
