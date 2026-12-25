'use client';

import { useState } from 'react';
import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import { usePrefs } from '@/components/AppPreferences';
import {
  IconOverview,
  IconBox,
  IconChat,
  IconQueue,
  IconChart,
  IconSettings,
  IconHelp,
  IconChevronLeft,
  IconChevronRight
} from '@/components/Icons';

export default function Sidebar() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const statusParam = searchParams?.get('status') || '';
  const { t } = usePrefs();
  const [collapsed, setCollapsed] = useState(false);

  const items = [
    { href: '/console', label: t('navOverview'), icon: IconOverview, match: () => pathname === '/console' && !statusParam },
    { href: '/console/shipments', label: t('navShipments'), icon: IconBox, match: () => pathname.startsWith('/console/shipments') },
    { href: '/console/conversations', label: t('navConversations'), icon: IconChat, match: () => pathname.startsWith('/console/conversations') },
    { href: '/console?status=handoff', label: t('opsQueue'), icon: IconQueue, match: () => pathname === '/console' && statusParam === 'handoff' },
    { href: '/console/eval', label: t('navAnalytics'), icon: IconChart, match: () => pathname.startsWith('/console/eval') },
    { href: '/console/brands', label: t('navSettings'), icon: IconSettings, match: () => pathname.startsWith('/console/brands') },
    { href: '/console/help', label: t('navHelp'), icon: IconHelp, match: () => pathname.startsWith('/console/help') }
  ];

  return (
    <aside className={`sidebar ${collapsed ? 'collapsed' : ''}`} aria-label="Operations navigation">
      <button
        type="button"
        className="sidebar-toggle"
        onClick={() => setCollapsed((v) => !v)}
        aria-expanded={!collapsed}
        aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      >
        {!collapsed && <span>{t('brandSub')}</span>}
        {collapsed ? <IconChevronRight /> : <IconChevronLeft />}
      </button>

      <nav className="nav">
        {items.map((item) => {
          const Icon = item.icon;
          const active = item.match();
          return (
            <Link key={item.href} href={item.href} className={active ? 'active' : ''} title={item.label}>
              <Icon style={{ flexShrink: 0 }} />
              {!collapsed && <span>{item.label}</span>}
            </Link>
          );
        })}
      </nav>

      {!collapsed && (
        <div className="sidebar-foot">
          <div style={{ fontWeight: 700, color: 'var(--navy)' }}>{t('profileTitle')}</div>
          <div>{t('tmsConnected')}</div>
        </div>
      )}
    </aside>
  );
}
