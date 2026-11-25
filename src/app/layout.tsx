// app/layout.tsx
import { Analytics } from "@vercel/analytics/react"
import '@/styles/globals.css';
import '@/ui/styles/tokens.css';
import { fontVariables } from '@/ui/fonts';
import { MotionProvider } from '@/ui/motion/MotionProvider';
import { Metadata } from 'next'
import { LanguageProvider } from '@/contexts/LanguageContext';
import { ReactNode } from 'react';
import LanguageSetter from "@/components/LanguageSetter";
import { ToastProvider } from '@/hooks/use-toast';
import { ProjectProvider } from "@/contexts/ProjectContext";
import { MithrilAuthProvider } from "@/components/Mithril/auth";
import GoogleAnalytics from "@/components/GoogleAnalytics";

interface RootLayoutProps {
    children: ReactNode;
}

export const metadata: Metadata = {
    title: '미스릴 Mithril',
    description: ' Story IP → Short-form Animation',
    icons: { icon: '/favicon.png' },
    manifest: '/manifest.json',
    openGraph: {
        type: 'website',
        url: 'https://stella-mithril.vercel.app/',
        title: '미스릴 Mithril',
        description: ' Story IP → Short-form Animation',
        images: [
            {
                url: 'https://stella-mithril.vercel.app/MITHRIL_logo_color.png',
                alt: '스텔리 Stelli'
            }
        ]
    },
    twitter: {
        card: 'summary_large_image',
        title: '미스릴 Mithril',
        description: ' Story IP → Short-form Animation',
        images: ['https://stella-mithril.vercel.app/MITHRIL_logo_color.png'],
    },
    alternates: {
        canonical: 'https://stella-mithril.vercel.app/',
    },
    verification: {
        google: 'mPCV_mpPVichrxpPAZwTfQKLDr3XF5JEPfi-W8kJiLU',
        other: {
            "naver-site-verification": "ab9c8fe45b7e410447296fcf47bbc16bec7d8edf"
        }
    }
}

export default function RootLayout({ children }: RootLayoutProps) {
    return (
        <html lang="en" translate="no" suppressHydrationWarning className={fontVariables}>
            <head>
                <link
                    rel="stylesheet"
                    href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css"
                />
                <meta name='probely-verification' content='2ce69ec2-3d2a-48ac-af88-41cee1e23f49' />
            </head>
            <body className="antialiased dark">
                <GoogleAnalytics />
                {/* Language outside toasts so the toast layer can speak the page's language. */}
                <LanguageProvider>
                    <ToastProvider>
                        <LanguageSetter />
                        <MithrilAuthProvider>
                            <ProjectProvider>
                                <div className="relative font-pretendard pretendard-jp pretendard-std">
                                    <MotionProvider>{children}</MotionProvider>
                                    <Analytics />
                                </div>
                            </ProjectProvider>
                        </MithrilAuthProvider>
                    </ToastProvider>
                </LanguageProvider>
            </body>
        </html>
    );
}
