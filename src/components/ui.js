'use client';

import { useEffect, useState, useCallback } from 'react';
import { t } from '@/lib/i18n.mjs';

export function useApi(url, interval = 5000) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const res = await fetch(url, { cache: 'no-store', headers: opsHeaders() });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const body = await res.json();
      setData(body);
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [url]);

  useEffect(() => {
    setLoading(true);
    load();
    if (!interval) return;
    const id = setInterval(load, interval);
    return () => clearInterval(id);
  }, [load, interval]);

  return { data, error, loading, reload: load };
}

export function useToast() {
  const [toast, setToast] = useState(null);
  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), 3200);
    return () => clearTimeout(id);
  }, [toast]);
  return [toast, setToast];
}

export function opsHeaders() {
  try {
    const token = sessionStorage.getItem('dellivery_ops_token_v1');
    return token ? { Authorization: `Bearer ${token}` } : {};
  } catch {
    return {};
  }
}

export function Pill({ tone = 'gray', children }) {
  return <span className={`pill ${tone}`}>{children}</span>;
}

export const STATUS_META = {
  outreach: { label: 'Contacted', tone: 'blue' },
  awaiting: { label: 'Awaiting Reply', tone: 'amber' },
  needs_input: { label: 'Needs Input', tone: 'amber' },
  pending_confirm: { label: 'Confirming', tone: 'amber' },
  resolved: { label: 'Resolved', tone: 'green' },
  handoff: { label: 'With Ops', tone: 'blue' },
  closed: { label: 'Closed', tone: 'gray' },
  opted_out: { label: 'Opted Out', tone: 'red' },
  new: { label: 'New', tone: 'gray' }
};

export const OUTCOME_META = {
  reattempt: { label: 'Re-attempt Booked', tone: 'green' },
  address_update: { label: 'Address Updated', tone: 'green' },
  prepaid: { label: 'Switched to Prepaid', tone: 'green' },
  rto: { label: 'RTO Confirmed', tone: 'red' },
  opt_out: { label: 'Opted Out', tone: 'red' },
  close_politely: { label: 'Closed Politely', tone: 'gray' },
  redirect: { label: 'Redirected', tone: 'blue' },
  no_promise: { label: 'No Promise Made', tone: 'blue' },
  no_reply: { label: 'No Reply', tone: 'gray' }
};

export const REASON_LABELS = {
  CUSTOMER_NOT_REACHABLE: 'Customer unreachable',
  ADDRESS_ISSUE: 'Address issue',
  FUTURE_DELIVERY_REQUESTED: 'Future delivery',
  CUSTOMER_REFUSED: 'Refused',
  COD_NOT_READY: 'COD not ready'
};

export function statusLabel(status, lang = 'en') {
  return t(lang, `status_${status}`) !== `status_${status}` ? t(lang, `status_${status}`) : STATUS_META[status]?.label || status;
}

export function outcomeLabel(outcome, lang = 'en') {
  return t(lang, `outcome_${outcome}`) !== `outcome_${outcome}` ? t(lang, `outcome_${outcome}`) : OUTCOME_META[outcome]?.label || outcome;
}

export function reasonLabel(reason, lang = 'en') {
  return t(lang, `reason_${reason}`) !== `reason_${reason}` ? t(lang, `reason_${reason}`) : REASON_LABELS[reason] || reason;
}

export function languageLabel(lang) {
  return { en: 'English', hi: 'हिंदी', ta: 'தமிழ்', hinglish: 'Hinglish' }[lang] || lang || '—';
}

export function fmtPct(v) {
  return `${((v || 0) * 100).toFixed(1)}%`;
}

export function fmtMinutes(v) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  if (v < 60) return `${Math.round(v)} min`;
  return `${(v / 60).toFixed(1)} h`;
}

export function fmtInr(v) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  return `₹${Number(v).toFixed(2)}`;
}

export function timeAgo(iso) {
  if (!iso) return '—';
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return 'now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}
