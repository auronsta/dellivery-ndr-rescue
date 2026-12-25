'use client';

import Link from 'next/link';
import { usePrefs } from '@/components/AppPreferences';

export default function HelpPage() {
  const { t } = usePrefs();

  return (
    <div>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t('helpTitle')}</h1>
          <p className="page-sub">{t('helpSub')}</p>
        </div>
        <Link href="/console" className="btn">{t('backToOverview')}</Link>
      </div>

      <div className="grid-equal">
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title" style={{ margin: 0 }}>{t('helpRulesTitle')}</h2>
          </div>
          <ul style={{ padding: '16px 20px 16px 34px', margin: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
            <li>{t('helpRule1')}</li>
            <li>{t('helpRule2')}</li>
            <li>{t('helpRule3')}</li>
            <li>{t('helpRule4')}</li>
          </ul>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title" style={{ margin: 0 }}>{t('helpA11yTitle')}</h2>
          </div>
          <div style={{ padding: 16 }}>
            <p style={{ marginTop: 0 }}>{t('helpA11yDesc')}</p>
            <div className="row" style={{ marginTop: 14 }}>
              <Link href="/console" className="btn primary">{t('navOverview')}</Link>
              <Link href="/console/brands" className="btn">{t('navSettings')}</Link>
              <Link href="/console/eval" className="btn">{t('navAnalytics')}</Link>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
