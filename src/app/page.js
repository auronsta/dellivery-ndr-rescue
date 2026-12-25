'use client';

import Link from 'next/link';
import TopHeader, { DelliveryLogo } from '@/components/TopHeader';
import { usePrefs } from '@/components/AppPreferences';
import { HeroRecoveryIllustration, ConsolePreviewIllustration } from '@/components/Illustrations';
import { IconBox, IconLanguage, IconCheckShield, IconRefresh, IconClock, IconQueue } from '@/components/Icons';

export default function HomePage() {
  const { t } = usePrefs();

  return (
    <div>
      <TopHeader />
      <main id="main-content">
        {/* 1. Hero */}
        <section className="lp-hero-wrap">
          <div className="lp-hero-grid">
            <div>
              <div className="lp-badge">
                <IconCheckShield style={{ width: 15, height: 15, color: 'var(--blue)' }} />
                <span>{t('heroBadge')}</span>
              </div>
              <h1 className="lp-h1">{t('heroTitle')}</h1>
              <p className="lp-lead">{t('heroSub')}</p>
              <div className="row" style={{ gap: 12 }}>
                <Link href="/console" className="btn primary">
                  {t('heroPrimaryCta')}
                </Link>
                <a href="#how-it-works" className="btn">
                  {t('heroSecondaryCta')}
                </a>
              </div>
            </div>

            <div>
              <HeroRecoveryIllustration />
            </div>
          </div>
        </section>

        {/* 2. Platform Capabilities */}
        <section id="capabilities" className="lp-section">
          <h2 className="lp-h2">{t('capTitle')}</h2>
          <p className="lp-sub">{t('capSub')}</p>
          <div className="lp-grid-4">
            {[
              { title: t('cap1Title'), desc: t('cap1Desc'), Icon: IconClock },
              { title: t('cap2Title'), desc: t('cap2Desc'), Icon: IconLanguage },
              { title: t('cap3Title'), desc: t('cap3Desc'), Icon: IconCheckShield },
              { title: t('cap4Title'), desc: t('cap4Desc'), Icon: IconRefresh }
            ].map(({ title, desc, Icon }) => (
              <div className="card" key={title}>
                <div className="icon-badge blue" style={{ marginBottom: 12 }}>
                  <Icon />
                </div>
                <h3 style={{ margin: '0 0 8px', fontSize: '1rem', color: 'var(--navy)' }}>{title}</h3>
                <p className="small muted" style={{ margin: 0 }}>{desc}</p>
              </div>
            ))}
          </div>
        </section>

        {/* 3. How NDR Recovery Works */}
        <section id="how-it-works" className="lp-band">
          <div className="lp-section">
            <h2 className="lp-h2">{t('howTitle')}</h2>
            <p className="lp-sub">{t('howSub')}</p>
            <div className="lp-grid-4">
              {[
                { n: '01', title: t('how1Title'), desc: t('how1Desc') },
                { n: '02', title: t('how2Title'), desc: t('how2Desc') },
                { n: '03', title: t('how3Title'), desc: t('how3Desc') },
                { n: '04', title: t('how4Title'), desc: t('how4Desc') }
              ].map((s) => (
                <div className="card" key={s.n}>
                  <span className="step-num">{s.n}</span>
                  <h3 style={{ margin: '10px 0 6px', fontSize: '1rem', color: 'var(--navy)' }}>{s.title}</h3>
                  <p className="small muted" style={{ margin: 0 }}>{s.desc}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* 4. Multilingual Customer Communication */}
        <section id="languages" className="lp-section">
          <h2 className="lp-h2">{t('langSecTitle')}</h2>
          <p className="lp-sub">{t('langSecSub')}</p>
          <div className="lp-grid-4">
            {[
              { lang: 'English', sample: 'We tried delivering your order today. Pick a day and slot: morning, afternoon, or evening.' },
              { lang: 'हिंदी', sample: 'हम कब दोबारा आएँ? आज से अगले 3 दिन तक, सुबह, दोपहर या शाम में से चुनें।' },
              { lang: 'Hinglish', sample: 'Aapka order aaj deliver nahi ho saka. Kab dobara aayein — subah, dopahar ya shaam?' },
              { lang: 'தமிழ்', sample: 'எப்போது மீண்டும் வரட்டும்? காலை, மதியம் அல்லது மாலை நேரத்தைத் தேர்வு செய்யவும்.' }
            ].map((ex) => (
              <div className="card accent" key={ex.lang}>
                <div style={{ fontWeight: 700, color: 'var(--navy)', marginBottom: 8 }}>{ex.lang}</div>
                <p className="small" style={{ margin: 0 }}>{ex.sample}</p>
              </div>
            ))}
          </div>
        </section>

        {/* 5. Operations Console Preview */}
        <section className="lp-band">
          <div className="lp-section">
            <div className="grid-equal" style={{ alignItems: 'center', gap: 28 }}>
              <div>
                <h2 className="lp-h2">{t('consolePreviewTitle')}</h2>
                <p className="lp-sub" style={{ marginBottom: 18 }}>{t('consolePreviewSub')}</p>
                <ul className="lp-checklist">
                  <li>{t('opsSecPoint1')}</li>
                  <li>{t('opsSecPoint2')}</li>
                  <li>{t('opsSecPoint3')}</li>
                </ul>
                <Link href="/console" className="btn primary">{t('heroPrimaryCta')}</Link>
              </div>
              <div>
                <ConsolePreviewIllustration />
              </div>
            </div>
          </div>
        </section>

        {/* 6. Security & Reliability */}
        <section className="lp-section">
          <h2 className="lp-h2">{t('secTitle')}</h2>
          <p className="lp-sub">{t('secSub')}</p>
          <div className="lp-grid-3">
            {[
              { title: t('sec1Title'), desc: t('sec1Desc'), tone: 'blue', Icon: IconCheckShield },
              { title: t('sec2Title'), desc: t('sec2Desc'), tone: 'red', Icon: IconQueue },
              { title: t('sec3Title'), desc: t('sec3Desc'), tone: 'green', Icon: IconBox }
            ].map(({ title, desc, tone, Icon }) => (
              <div className="card" key={title}>
                <div className={`icon-badge ${tone}`} style={{ marginBottom: 12 }}>
                  <Icon />
                </div>
                <h3 style={{ margin: '0 0 8px', fontSize: '1rem', color: 'var(--navy)' }}>{title}</h3>
                <p className="small muted" style={{ margin: 0 }}>{desc}</p>
              </div>
            ))}
          </div>
        </section>
      </main>

      {/* 7. Footer */}
      <footer className="site-footer">
        <div className="site-footer-inner">
          <div className="row" style={{ gap: 10 }}>
            <DelliveryLogo size={28} />
            <span>{t('footerNote')}</span>
          </div>
          <div className="row" style={{ gap: 16 }}>
            <Link href="/console">{t('navOverview')}</Link>
            <Link href="/console/conversations">{t('navConversations')}</Link>
            <Link href="/console/eval">{t('navAnalytics')}</Link>
            <Link href="/console/brands">{t('navSettings')}</Link>
            <Link href="/console/help">{t('navHelp')}</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
