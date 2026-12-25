'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import TopHeader, { DelliveryLogo } from '@/components/TopHeader';
import { useApi, useToast, statusLabel, languageLabel, timeAgo } from '@/components/ui';
import { usePrefs } from '@/components/AppPreferences';

function CustomerChatInner() {
  const { id } = useParams();
  const searchParams = useSearchParams();
  const token = searchParams.get('t') || '';
  const qToken = token ? `?t=${encodeURIComponent(token)}` : '';
  const { lang, t } = usePrefs();
  const { data, reload, loading, error } = useApi(`/api/c/${id}${qToken}`, 4000);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [toast, setToast] = useToast();
  const chatBodyRef = useRef(null);

  const conv = data?.conversation;
  const messages = data?.messages || [];

  useEffect(() => {
    const el = chatBodyRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, sending]);

  const isDisabled = conv?.status === 'opted_out' || conv?.status === 'closed' || sending;

  async function send() {
    if (!text.trim() || isDisabled) return;
    setSending(true);
    try {
      const res = await fetch(`/api/c/${id}/messages${qToken}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: text.trim() })
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.error?.message || `HTTP ${res.status}`);
      setText('');
      reload();
    } catch (err) {
      setToast(err.message);
    } finally {
      setSending(false);
    }
  }

  return (
    <div>
      <TopHeader compact />

      <main id="main-content" className="customer-shell">
        {error && (
          <div className="notice error" role="alert">
            {t('chatLoadError')} ({error})
          </div>
        )}

        <section className="customer-card" aria-label={t('chatTitle')}>
          <div className="customer-head">
            <div className="row" style={{ gap: 10 }}>
              <DelliveryLogo size={36} />
              <div>
                <h1 style={{ fontWeight: 700, fontSize: '1rem', margin: 0 }}>{t('chatTitle')}</h1>
                <div className="small" style={{ opacity: 0.88 }}>
                  {conv ? `${t('chatRef')}: ${conv.awb} · ${conv.brand || 'Dellivery'}` : t('chatConnecting')}
                </div>
              </div>
            </div>
            {conv && (
              <div className="row" style={{ gap: 6 }}>
                <span className="pill blue" title={t('chatLangLabel')}>{languageLabel(conv.language)}</span>
                <span className="pill gray">{statusLabel(conv.status, lang)}</span>
              </div>
            )}
          </div>

          <div ref={chatBodyRef} className="customer-body" role="log" aria-live="polite" aria-label={t('conversationHistory')}>
            {messages.map((m) => (
              <div key={m.id} className={`customer-bubble ${m.sender === 'customer' ? 'customer' : 'agent'}`}>
                <div>{m.text}</div>
                <div className="customer-bubble-meta">
                  <span>{m.sender === 'customer' ? t('youLabel') : t('agentLabel')}</span>
                  <span>·</span>
                  <span>{timeAgo(m.at)}</span>
                  <span aria-hidden="true">✓✓</span>
                </div>
              </div>
            ))}

            {!messages.length && !loading && (
              <div className="empty small">{t('noMessages')}</div>
            )}

            {sending && (
              <div className="customer-bubble agent" role="status">
                {t('chatSending')}
              </div>
            )}
          </div>

          {conv?.status === 'opted_out' && (
            <div className="notice error" style={{ margin: '10px 12px 0' }} role="status">
              {t('chatOptedOutNotice')}
            </div>
          )}
          {conv?.status === 'closed' && (
            <div className="notice" style={{ margin: '10px 12px 0' }} role="status">
              {t('chatClosedNotice')}
            </div>
          )}
          {conv?.status === 'resolved' && (
            <div className="notice success" style={{ margin: '10px 12px 0' }} role="status">
              {t('chatResolvedNotice')}
            </div>
          )}

          <div className="customer-composer">
            <input
              aria-label={t('chatPlaceholder')}
              placeholder={t('chatPlaceholder')}
              value={text}
              disabled={isDisabled}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') send(); }}
            />
            <button
              type="button"
              className="customer-send-btn"
              onClick={send}
              disabled={isDisabled || !text.trim()}
            >
              {t('chatSend')}
            </button>
          </div>
        </section>

        <p className="footer-note" style={{ textAlign: 'center' }}>
          {t('chatPowered')}
        </p>
      </main>

      {toast && <div className="toast" role="alert" aria-live="assertive">{toast}</div>}
    </div>
  );
}

export default function CustomerChatPage() {
  return (
    <Suspense fallback={<div className="empty">Loading chat…</div>}>
      <CustomerChatInner />
    </Suspense>
  );
}
