'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { usePrefs } from '@/components/AppPreferences';
import { UI_LANGUAGES } from '@/lib/i18n.mjs';

export function DelliveryLogo({ size = 34 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
      <rect width="36" height="36" rx="8" fill="#123F73" />
      <path d="M9 12.5L18 8L27 12.5V23.5L18 28L9 23.5V12.5Z" stroke="#E9F3FC" strokeWidth="2" strokeLinejoin="round" />
      <path d="M13.5 18.2L16.8 21.3L23 14.8" stroke="#FFFFFF" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function ChevronIcon({ up = false }) {
  return (
    <svg
      width="12"
      height="12"
      viewBox="0 0 12 12"
      fill="none"
      aria-hidden="true"
      style={{ flexShrink: 0, transform: up ? 'rotate(180deg)' : 'none', transition: 'transform 0.15s ease' }}
    >
      <path d="M2.5 4.25L6 7.75L9.5 4.25" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function TopHeader({ compact = false }) {
  const pathname = usePathname();
  const isConsole = pathname.startsWith('/console');
  const { lang, setLang, fontScale, zoom, highContrast, bumpFont, bumpZoom, toggleContrast, opsToken, setOpsToken, t } = usePrefs();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [a11yOpen, setA11yOpen] = useState(false);
  const [tokenDraft, setTokenDraft] = useState('');
  const [tokenMsg, setTokenMsg] = useState('');
  const profileRef = useRef(null);

  useEffect(() => {
    setTokenDraft(opsToken || '');
  }, [opsToken]);

  useEffect(() => {
    setDrawerOpen(false);
    setProfileOpen(false);
  }, [pathname]);

  useEffect(() => {
    function onKey(e) {
      if (e.key === 'Escape') {
        setDrawerOpen(false);
        setProfileOpen(false);
      }
    }
    function onClickOutside(e) {
      if (profileRef.current && !profileRef.current.contains(e.target)) {
        setProfileOpen(false);
      }
    }
    window.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onClickOutside);
    return () => {
      window.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onClickOutside);
    };
  }, []);

  // Single hierarchy: public landing links on /, console sidebar handles desktop console nav,
  // while mobile drawer gives touch-friendly access to every console route.
  const publicLinks = [
    { href: '/#capabilities', label: t('navCapabilities') },
    { href: '/#how-it-works', label: t('navHowItWorks') },
    { href: '/#languages', label: t('navLanguages') },
    { href: '/console/help', label: t('navHelp') }
  ];

  const consoleDrawerLinks = [
    { href: '/console', label: t('navOverview'), match: (p) => p === '/console' },
    { href: '/console/shipments', label: t('navShipments'), match: (p) => p.startsWith('/console/shipments') },
    { href: '/console/conversations', label: t('navConversations'), match: (p) => p.startsWith('/console/conversations') },
    { href: '/console?status=handoff', label: t('opsQueue'), match: () => false },
    { href: '/console/eval', label: t('navAnalytics'), match: (p) => p.startsWith('/console/eval') },
    { href: '/console/brands', label: t('navSettings'), match: (p) => p.startsWith('/console/brands') },
    { href: '/console/help', label: t('navHelp'), match: (p) => p.startsWith('/console/help') },
    { href: '/', label: t('navHome'), match: (p) => p === '/' }
  ];

  return (
    <header className="site-header">
      <a href="#main-content" className="skip-link">
        {t('skipToContent')}
      </a>

      {/* Accessibility & Language Utility Strip */}
      <div className="a11y-strip" role="region" aria-label={t('a11yBarLabel')}>
        <div className="a11y-inner">
          <button
            type="button"
            className="a11y-mobile-toggle"
            aria-expanded={a11yOpen}
            aria-controls="a11y-controls-panel"
            onClick={() => setA11yOpen((v) => !v)}
          >
            <span>{t('a11yToggle')}</span>
            <ChevronIcon up={a11yOpen} />
          </button>

          <div className="a11y-group a11y-lang-wrap">
            <label htmlFor="global-lang-select" className="a11y-lang-label">
              {t('languageLabel')}:
            </label>
            <select
              id="global-lang-select"
              className="a11y-select"
              value={lang}
              onChange={(e) => setLang(e.target.value)}
              aria-label={t('languageLabel')}
            >
              {UI_LANGUAGES.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.label}
                </option>
              ))}
            </select>
          </div>

          <div id="a11y-controls-panel" className={`a11y-group a11y-controls-panel ${a11yOpen ? 'open' : ''}`}>
            <span className="a11y-tag">IN · IST</span>
            <div className="a11y-btn-group" role="group" aria-label={t('fontIncrease')}>
              <button type="button" className="a11y-btn" onClick={() => bumpFont(-0.125)} aria-label={t('fontDecrease')} title={t('fontDecrease')}>
                A−
              </button>
              <button type="button" className="a11y-btn" onClick={() => bumpFont(0)} aria-label={t('fontReset')} title={t('fontReset')} aria-pressed={fontScale === 1}>
                A
              </button>
              <button type="button" className="a11y-btn" onClick={() => bumpFont(0.125)} aria-label={t('fontIncrease')} title={t('fontIncrease')}>
                A+
              </button>
            </div>

            <div className="a11y-btn-group" role="group" aria-label={t('zoomIn')}>
              <button type="button" className="a11y-btn" onClick={() => bumpZoom(-0.05)} aria-label={t('zoomOut')} title={t('zoomOut')}>
                −
              </button>
              <button type="button" className="a11y-btn" onClick={() => bumpZoom(0)} aria-label={t('zoomReset')} title={t('zoomReset')}>
                {Math.round(zoom * 100)}%
              </button>
              <button type="button" className="a11y-btn" onClick={() => bumpZoom(0.05)} aria-label={t('zoomIn')} title={t('zoomIn')}>
                +
              </button>
            </div>

            <button
              type="button"
              className={`a11y-btn ${highContrast ? 'active' : ''}`}
              onClick={toggleContrast}
              aria-pressed={highContrast}
            >
              {t('highContrast')}
            </button>
          </div>
        </div>
      </div>

      {/* Main Navigation Bar */}
      {!compact && (
        <div className="nav-bar">
          <div className="nav-inner">
            <div className="row" style={{ gap: 14 }}>
              <Link href="/" className="header-brand">
                <DelliveryLogo size={34} />
                <span>
                  <span className="header-brand-name">{t('brandName')}</span>
                  <span className="header-brand-sub">{t('brandSub')}</span>
                </span>
              </Link>
              {isConsole && (
                <span className="pill blue workspace-pill">{t('workspaceBadge')}</span>
              )}
            </div>

            {/* Public landing navigation (shown ONLY outside /console/* so sidebar is never duplicated) */}
            {!isConsole && (
              <nav className="header-nav" aria-label="Primary navigation">
                {publicLinks.map((item) => (
                  <Link key={item.href} href={item.href} className="header-nav-link">
                    {item.label}
                  </Link>
                ))}
                <Link href="/console" className="btn primary btn-sm" style={{ marginLeft: 8 }}>
                  {t('heroPrimaryCta')}
                </Link>
              </nav>
            )}

            <div className="header-actions" ref={profileRef}>
              <button
                type="button"
                className="profile-trigger"
                aria-expanded={profileOpen}
                aria-haspopup="true"
                onClick={() => setProfileOpen((v) => !v)}
              >
                <span className="profile-avatar" aria-hidden="true">ND</span>
                <span className="profile-meta">
                  <span className="profile-name">{t('profileTitle')}</span>
                </span>
                <ChevronIcon up={profileOpen} />
              </button>

              {profileOpen && (
                <div className="profile-menu" role="dialog" aria-label={t('profileTitle')}>
                  <div className="profile-menu-head">
                    <div style={{ fontWeight: 700, color: 'var(--navy)' }}>{t('profileTitle')}</div>
                    <div className="small muted">{t('profileRole')}</div>
                  </div>
                  <div className="profile-menu-links">
                    <Link href="/console" className="profile-link" onClick={() => setProfileOpen(false)}>{t('navOverview')}</Link>
                    <Link href="/console/shipments" className="profile-link" onClick={() => setProfileOpen(false)}>{t('navShipments')}</Link>
                    <Link href="/console/brands" className="profile-link" onClick={() => setProfileOpen(false)}>{t('navSettings')}</Link>
                    <Link href="/console/help" className="profile-link" onClick={() => setProfileOpen(false)}>{t('navHelp')}</Link>
                  </div>
                  <div className="profile-token-box">
                    <label htmlFor="ops-token-input" className="small" style={{ fontWeight: 600 }}>
                      {t('profileTokenLabel')}
                    </label>
                    <input
                      id="ops-token-input"
                      type="password"
                      className="input-sm"
                      placeholder={t('profileTokenPlaceholder')}
                      value={tokenDraft}
                      onChange={(e) => setTokenDraft(e.target.value)}
                    />
                    <div className="row" style={{ marginTop: 6 }}>
                      <button
                        type="button"
                        className="btn primary btn-sm"
                        onClick={() => {
                          setOpsToken(tokenDraft);
                          setTokenMsg(t('profileTokenSaved'));
                          setTimeout(() => setTokenMsg(''), 2500);
                        }}
                      >
                        {t('profileTokenSave')}
                      </button>
                      {opsToken && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => {
                            setOpsToken('');
                            setTokenDraft('');
                          }}
                        >
                          {t('profileTokenClear')}
                        </button>
                      )}
                    </div>
                    {tokenMsg && <div className="small" style={{ color: 'var(--success)', marginTop: 4 }}>{tokenMsg}</div>}
                  </div>
                </div>
              )}

              <button
                type="button"
                className="hamburger-btn"
                aria-expanded={drawerOpen}
                aria-controls="mobile-nav-drawer"
                aria-label={drawerOpen ? t('menuClose') : t('menuOpen')}
                onClick={() => setDrawerOpen((v) => !v)}
              >
                {drawerOpen ? '✕' : '☰'}
              </button>
            </div>
          </div>

          {drawerOpen && (
            <nav id="mobile-nav-drawer" className="mobile-drawer" aria-label="Mobile navigation">
              {(isConsole ? consoleDrawerLinks : [...publicLinks, { href: '/console', label: t('heroPrimaryCta'), match: () => false }]).map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setDrawerOpen(false)}
                  className={`mobile-drawer-link ${item.match?.(pathname) ? 'active' : ''}`}
                >
                  {item.label}
                </Link>
              ))}
            </nav>
          )}
        </div>
      )}
    </header>
  );
}
