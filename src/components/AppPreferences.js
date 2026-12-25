'use client';

import { createContext, useContext, useEffect, useState, useCallback } from 'react';
import { t as translate, normalizeUiLang } from '@/lib/i18n.mjs';

const STORAGE_KEY = 'dellivery_a11y_prefs_v1';
const TOKEN_KEY = 'dellivery_ops_token_v1';

const DEFAULT_PREFS = {
  lang: 'en',
  fontScale: 1,
  zoom: 1,
  highContrast: false
};

const PrefsContext = createContext(null);

export function AppPreferencesProvider({ children }) {
  const [prefs, setPrefs] = useState(DEFAULT_PREFS);
  const [opsToken, setOpsTokenState] = useState('');
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        setPrefs({
          lang: normalizeUiLang(parsed.lang),
          fontScale: Math.min(1.375, Math.max(0.85, Number(parsed.fontScale) || 1)),
          zoom: Math.min(1.25, Math.max(0.9, Number(parsed.zoom) || 1)),
          highContrast: !!parsed.highContrast
        });
      }
      const savedToken = sessionStorage.getItem(TOKEN_KEY) || '';
      setOpsTokenState(savedToken);
    } catch {
      /* ignore storage errors */
    }
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mounted) return;
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch {
      /* ignore */
    }
    const html = document.documentElement;
    html.style.fontSize = `${Math.round(16 * prefs.fontScale)}px`;
    html.style.setProperty('--ui-zoom', String(prefs.zoom));
    html.dataset.contrast = prefs.highContrast ? 'high' : 'normal';
    html.lang = prefs.lang === 'hinglish' ? 'en' : prefs.lang;
  }, [prefs, mounted]);

  const setLang = useCallback((lang) => {
    setPrefs((p) => ({ ...p, lang: normalizeUiLang(lang) }));
  }, []);

  const bumpFont = useCallback((delta) => {
    setPrefs((p) => ({
      ...p,
      fontScale: delta === 0 ? 1 : Math.round(Math.min(1.375, Math.max(0.875, p.fontScale + delta)) * 1000) / 1000
    }));
  }, []);

  const bumpZoom = useCallback((delta) => {
    setPrefs((p) => ({
      ...p,
      zoom: delta === 0 ? 1 : Math.round(Math.min(1.25, Math.max(0.9, p.zoom + delta)) * 100) / 100
    }));
  }, []);

  const toggleContrast = useCallback(() => {
    setPrefs((p) => ({ ...p, highContrast: !p.highContrast }));
  }, []);

  const setOpsToken = useCallback((val) => {
    const cleaned = String(val || '').trim();
    setOpsTokenState(cleaned);
    try {
      if (cleaned) sessionStorage.setItem(TOKEN_KEY, cleaned);
      else sessionStorage.removeItem(TOKEN_KEY);
    } catch {
      /* ignore */
    }
  }, []);

  const t = useCallback((key) => translate(prefs.lang, key), [prefs.lang]);

  return (
    <PrefsContext.Provider value={{ ...prefs, opsToken, setLang, bumpFont, bumpZoom, toggleContrast, setOpsToken, t }}>
      {children}
    </PrefsContext.Provider>
  );
}

export function usePrefs() {
  const ctx = useContext(PrefsContext);
  if (!ctx) {
    return {
      ...DEFAULT_PREFS,
      opsToken: '',
      setLang: () => {},
      bumpFont: () => {},
      bumpZoom: () => {},
      toggleContrast: () => {},
      setOpsToken: () => {},
      t: (k) => translate('en', k)
    };
  }
  return ctx;
}
