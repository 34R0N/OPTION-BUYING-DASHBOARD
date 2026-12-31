import '@fontsource-variable/inter';
import './globals.css';
import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import Shell from '@/components/Shell';

export const metadata: Metadata = { title: 'NIFTY paper terminal', description: 'NIFTY options paper trading workstation' };
export default function Layout({ children }: { children: ReactNode }) {
  return <html lang="en"><body><Shell>{children}</Shell></body></html>;
}
