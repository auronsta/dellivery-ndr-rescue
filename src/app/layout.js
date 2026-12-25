import { Inter } from 'next/font/google';
import { AppPreferencesProvider } from '@/components/AppPreferences';
import './globals.css';

const inter = Inter({
  subsets: ['latin'],
  weight: ['400', '500', '600', '700'],
  display: 'swap',
  variable: '--font-inter'
});

export const metadata = {
  title: 'Dellivery NDR Rescue — Delivery Recovery Platform',
  description: 'Multilingual AI delivery recovery for Indian D2C logistics with idempotent TMS write-back and human takeover.'
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" className={inter.variable}>
      <body>
        <AppPreferencesProvider>{children}</AppPreferencesProvider>
      </body>
    </html>
  );
}
