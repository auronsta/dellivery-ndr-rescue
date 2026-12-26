'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import {
  useApi,
  useToast,
  opsHeaders,
  Pill,
  STATUS_META,
  OUTCOME_META,
  statusLabel,
  outcomeLabel,
  reasonLabel,
  languageLabel,
  fmtInr,
  timeAgo
} from '@/components/ui';
import { usePrefs } from '@/components/AppPreferences';

const TL_LABELS = {
  conversation_started: 'Conversation started',
  outreach_sent: 'Outreach sent',
  message_received: 'Customer message',
  message_sent: 'Agent message',
  reminder_sent: 'Reminder sent',
  handoff_to_ops: 'Handed to ops desk',
  tms_write_started: 'TMS write started',
  tms_write_succeeded: 'TMS write succeeded',
  tms_write_failed: 'TMS write failed',
  action_proposed: 'Action proposed',
  action_confirmed: 'Action confirmed',
  resolved: 'Resolved',
  opt_out_requested: 'Opt-out requested',
  conversation_closed_abuse: 'Closed after abuse',
  takeover: 'Ops takeover',
  takeover_released: 'Takeover released',
  offtopic_redirect: 'Off-topic, steered back',
  promise_refused: 'Refund/discount refused',
  pincode_rejected: 'Pincode rejected',
  date_rejected: 'Delivery date rejected',
  action_blocked_by_brand: 'Blocked by brand policy',
  ops_message_sent: 'Ops message sent',
  voice_escalation_queued: 'Voice escalation queued',
  outreach_suppressed_opted_out: 'Outreach suppressed (opted out)',
  message_suppressed_opted_out: 'Suppressed (opted out)',
  message_suppressed_closed: 'Suppressed (closed)',
  message_queued_for_ops: 'Queued for ops',
  address_requested: 'Address requested',
  slot_requested: 'Slot requested'
};

export default function ConversationDetailPage() {
  const { id } = useParams();
  const { lang, t } = usePrefs();
  const { data, reload, loading, error } = useApi(`/api/conversations/${id}`, 5000);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [pii, setPii] = useState(null);
  const [toast, setToast] = useToast();

  const conv = data?.conversation;
  const messages = data?.messages || [];
  const timeline = data?.timeline || [];
  const writes = data?.writes || [];
  const attempts = data?.attempts || [];
  const shipment = data?.shipment;
  const isTakeover = !!conv?.takeover_by;

  async function post(path, body = {}) {
    setBusy(true);
    try {
      const res = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...opsHeaders() },
        body: JSON.stringify(body)
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json?.error?.message || `HTTP ${res.status}`);
      reload();
      return json;
    } catch (err) {
      setToast(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    if (!text.trim()) return;
    const res = await post(`/api/conversations/${id}/messages`, { text: text.trim() });
    if (res) setText('');
  }

  async function reveal() {
    const res = await post(`/api/conversations/${id}/reveal`);
    if (res?.pii) {
      setPii(res.pii);
      setToast(`${t('piiBanner')} ${res.pii.name}`);
    }
  }

  return (
    <div>
      <div className="page-head">
        <div>
          <div className="small muted" style={{ marginBottom: 4 }}>
            <Link href="/console" style={{ textDecoration: 'underline', color: 'var(--blue)' }}>{t('backToOverview')}</Link>
          </div>
          <h1 className="page-title">{conv?.awb || t('shipmentInfo')}</h1>
          {conv && (
            <p className="page-sub">
              {conv.brand} · {reasonLabel(conv.reason_code, lang)} · {languageLabel(conv.language)}
              {conv.takeover_by ? ` · ${conv.takeover_by}` : ''}
            </p>
          )}
        </div>
        {conv && (
          <div className="row">
            <Pill tone={STATUS_META[conv.status]?.tone || 'gray'}>{statusLabel(conv.status, lang)}</Pill>
            {conv.outcome_action && (
              <Pill tone={OUTCOME_META[conv.outcome_action]?.tone || 'gray'}>{outcomeLabel(conv.outcome_action, lang)}</Pill>
            )}
            <Link href={conv.chat_token ? `/c/${id}?t=${conv.chat_token}` : `/c/${id}`} className="btn btn-sm secondary">{t('openCustomerChat')}</Link>
          </div>
        )}
      </div>

      {error && (
        <div className="notice error" role="alert" style={{ marginBottom: 14 }}>
          {t('errorBanner')} ({error})
        </div>
      )}

      {!conv && loading && <div className="empty">{t('loadingData')}</div>}
      {!conv && !loading && !error && (
        <div className="empty">
          {t('emptyConversations')} <Link href="/console" style={{ color: 'var(--blue)', textDecoration: 'underline' }}>{t('backToOverview')}</Link>
        </div>
      )}

      {conv && (
        <div className="grid-2">
          {/* Left Column: Conversation & Shipment/Attempts */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <section className="panel chat-panel" aria-label={t('conversationHistory')}>
              <div className="chat-head">
                <div>
                  <div style={{ fontWeight: 700, color: 'var(--navy)' }}>{conv.customer_name || t('customerDetails')}</div>
                  <div className="small muted mono">{conv.customer_phone || '—'}</div>
                </div>
                <div className="row">
                  {!isTakeover ? (
                    <button type="button" className="btn primary btn-sm" disabled={busy} onClick={() => post(`/api/conversations/${id}/takeover`)}>
                      {t('takeOverBtn')}
                    </button>
                  ) : (
                    <button type="button" className="btn btn-sm" disabled={busy} onClick={() => post(`/api/conversations/${id}/release`)}>
                      {t('releaseBtn')}
                    </button>
                  )}
                  <button type="button" className="btn btn-sm" disabled={busy} onClick={reveal}>
                    {t('revealPiiBtn')}
                  </button>
                  {conv.status !== 'opted_out' && (conv.status === 'handoff' || conv.reminder_count >= 1) && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={async () => {
                        const res = await post(`/api/conversations/${id}/voice`);
                        if (res?.ok) setToast(`Voice queued (${res.mode})`);
                      }}
                    >
                      {t('queueVoiceBtn')}
                    </button>
                  )}
                </div>
              </div>

              {pii && (
                <div className="notice" style={{ margin: '10px 16px 0' }} role="status">
                  <strong>{t('piiBanner')}</strong> {pii.name} · {pii.phone} · {pii.address_line1}, {pii.address_city} {pii.address_pincode}
                </div>
              )}

              <div className="chat-body" role="log" aria-live="polite" aria-label={t('conversationHistory')}>
                {messages.map((m) => (
                  <div
                    key={m.id}
                    className={`bubble ${m.kind === 'ops' ? 'ops' : m.sender === 'customer' ? 'customer' : 'agent'} ${m.kind === 'reminder' ? 'reminder' : ''}`}
                  >
                    {m.text}
                    <div className="bubble-meta">
                      <span>
                        {m.kind === 'ops'
                          ? t('opsLabel')
                          : m.sender === 'agent'
                            ? m.kind === 'reminder'
                              ? t('reminderLabel')
                              : m.kind === 'outreach'
                                ? t('outreachLabel')
                                : t('agentLabel')
                            : t('colCustomer')}
                      </span>
                      <span>·</span>
                      <span>{timeAgo(m.at)}</span>
                      {m.meta?.language && <span>· {languageLabel(m.meta.language)}</span>}
                    </div>
                  </div>
                ))}
                {!messages.length && <div className="empty">{t('noMessages')}</div>}
              </div>

              <div className="composer">
                <input
                  aria-label={t('composerPlaceholderActive')}
                  placeholder={isTakeover ? t('composerPlaceholderActive') : t('composerPlaceholderLocked')}
                  value={text}
                  disabled={!isTakeover || busy}
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') send(); }}
                />
                <button type="button" className="btn primary" disabled={!isTakeover || busy || !text.trim()} onClick={send}>
                  {t('sendBtn')}
                </button>
              </div>
            </section>

            {/* Shipment & Masked Customer Details */}
            <section className="panel" aria-label={t('shipmentInfo')}>
              <div className="panel-head">
                <h2 className="panel-title" style={{ margin: 0 }}>{t('shipmentInfo')}</h2>
                <span className="pill blue">{shipment?.status || '—'}</span>
              </div>
              <dl className="kv">
                <dt>{t('fieldAwb')}</dt><dd className="mono">{shipment?.awb}</dd>
                <dt>{t('fieldBrand')}</dt><dd>{shipment?.brand}</dd>
                <dt>{t('fieldReason')}</dt><dd>{reasonLabel(conv.reason_code, lang)}</dd>
                <dt>{t('fieldPayment')}</dt><dd>{shipment?.payment_mode} {shipment?.cod_amount ? `· ₹${shipment.cod_amount}` : ''}</dd>
                <dt>{t('fieldAddress')}</dt><dd>{shipment?.address_line1}, {shipment?.address_city} {shipment?.address_pincode}</dd>
                <dt>{t('fieldNextAttempt')}</dt><dd>{shipment?.next_attempt_date ? `${shipment.next_attempt_date} · ${shipment.next_attempt_slot}` : '—'}</dd>
                <dt>{t('fieldOptedOut')}</dt><dd>{shipment?.opted_out ? t('yes') : t('no')}</dd>
              </dl>
            </section>

            {/* Delivery Attempt History */}
            <section className="panel" aria-label={t('attemptHistory')}>
              <div className="panel-head">
                <h2 className="panel-title" style={{ margin: 0 }}>{t('attemptHistory')}</h2>
                <span className="small muted">{attempts.length}</span>
              </div>
              <div className="timeline">
                {attempts.map((a) => (
                  <div className="tl-item" key={a.ndr_id}>
                    <span className="tl-dot warn" />
                    <div>
                      <div className="tl-event">{t('attemptPrefix')}{a.attempt_no || 1} · {reasonLabel(a.reason_code, lang)}</div>
                      <div className="tl-detail">{a.courier_remark || a.ndr_id}</div>
                    </div>
                    <span className="small muted">{timeAgo(a.attempted_at)}</span>
                  </div>
                ))}
                {!attempts.length && <div className="empty small">{t('noAttempts')}</div>}
              </div>
            </section>
          </div>

          {/* Right Column: Recovery Status, Timeline & Write Ledger */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <section className="panel" aria-label={t('recoveryStatus')}>
              <div className="panel-head">
                <h2 className="panel-title" style={{ margin: 0 }}>{t('recoveryStatus')}</h2>
              </div>
              <dl className="kv">
                <dt>{t('fieldAction')}</dt><dd>{conv.outcome_action ? outcomeLabel(conv.outcome_action, lang) : '—'}</dd>
                <dt>{t('fieldStarted')}</dt><dd>{timeAgo(conv.started_at)}</dd>
                <dt>{t('fieldResolved')}</dt><dd>{conv.resolved_at ? timeAgo(conv.resolved_at) : '—'}</dd>
                <dt>{t('fieldReminders')}</dt><dd>{conv.reminder_count}</dd>
                <dt>{t('fieldLlmCost')}</dt><dd>{fmtInr((conv.llm_cost_paise || 0) / 100)} · {conv.llm_calls || 0} calls</dd>
              </dl>
              {conv.outcome_json && (
                <pre className="small" style={{ margin: '0 16px 14px', padding: 10, background: 'var(--bg-soft)', borderRadius: 8, overflowX: 'auto' }}>
                  {JSON.stringify(conv.outcome_json, null, 2)}
                </pre>
              )}
            </section>

            <section className="panel" aria-label={t('tmsTimeline')}>
              <div className="panel-head">
                <h2 className="panel-title" style={{ margin: 0 }}>{t('tmsTimeline')}</h2>
                <span className="small muted">{timeline.length}</span>
              </div>
              <div className="timeline">
                {timeline.map((item, i) => (
                  <div className="tl-item" key={i}>
                    <span className={`tl-dot ${item.event.includes('succeeded') || item.event === 'resolved' ? 'ok' : item.event.includes('failed') ? 'bad' : 'warn'}`} />
                    <div>
                      <div className="tl-event">{TL_LABELS[item.event] || item.event}</div>
                      {item.detail && (
                        <div className="tl-detail">{typeof item.detail === 'string' ? item.detail : JSON.stringify(item.detail)}</div>
                      )}
                    </div>
                    <span className="small muted">{timeAgo(item.at)}</span>
                  </div>
                ))}
                {!timeline.length && <div className="empty small">{t('noTimeline')}</div>}
              </div>
            </section>

            <section className="panel" aria-label={t('writeLedger')}>
              <div className="panel-head">
                <h2 className="panel-title" style={{ margin: 0 }}>{t('writeLedger')}</h2>
                <span className="small muted">{writes.length}</span>
              </div>
              <div className="timeline">
                {writes.map((w, i) => (
                  <div className="tl-item" key={i}>
                    <span className={`tl-dot ${w.status === 'success' ? 'ok' : w.status === 'failed' ? 'bad' : 'warn'}`} />
                    <div>
                      <div className="tl-event">{w.action} · {w.status}</div>
                      <div className="tl-detail mono">{w.idempotency_key} ({w.attempts}x)</div>
                    </div>
                  </div>
                ))}
                {!writes.length && <div className="empty small">{t('noWrites')}</div>}
              </div>
            </section>
          </div>
        </div>
      )}

      {toast && <div className="toast" role="status" aria-live="polite">{toast}</div>}
    </div>
  );
}
