import { Suspense } from 'react';
import TopHeader from '@/components/TopHeader';
import Sidebar from '@/components/Sidebar';

export default function ConsoleLayout({ children }) {
  return (
    <div>
      <TopHeader />
      <div className="console-shell">
        <Suspense fallback={<aside className="sidebar" aria-hidden="true" />}>
          <Sidebar />
        </Suspense>
        <main id="main-content" className="main">
          {children}
        </main>
      </div>
    </div>
  );
}
