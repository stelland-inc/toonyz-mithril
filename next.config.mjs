/** @type {import('next').NextConfig} */
import withPWA from 'next-pwa';
import { withSentryConfig } from '@sentry/nextjs';

const nextConfig = {
    // Next 14 still gates src/instrumentation.ts behind this flag (stable in 15).
    // Without it the server-side Sentry init never runs.
    experimental: {
        instrumentationHook: true,
        // Barrel imports pull in whole packages in dev; Next rewrites these to per-module imports.
        // (lucide-react and date-fns are already covered by Next's defaults.)
        optimizePackageImports: [
            'framer-motion',
            '@radix-ui/react-accordion',
            '@radix-ui/react-alert-dialog',
            '@radix-ui/react-avatar',
            '@radix-ui/react-checkbox',
            '@radix-ui/react-collapsible',
            '@radix-ui/react-dialog',
            '@radix-ui/react-dropdown-menu',
            '@radix-ui/react-hover-card',
            '@radix-ui/react-menubar',
            '@radix-ui/react-navigation-menu',
            '@radix-ui/react-popover',
            '@radix-ui/react-scroll-area',
            '@radix-ui/react-select',
            '@radix-ui/react-slider',
            '@radix-ui/react-tabs',
            '@radix-ui/react-toast',
            '@radix-ui/react-tooltip',
        ],
        // These installer packages do a dynamic require(path.join(__dirname, ...))
        // on their own directory. Webpack turns that into a context module that
        // tries to bundle every file in the dir — including their tsconfig.json,
        // which fails strict JSON parsing. Keep them external so Node just
        // requires them at runtime instead.
        serverComponentsExternalPackages: ['@ffprobe-installer/ffprobe'],
        // The trailer concat route reads public/fonts/NotoSansKR-Variable.ttf
        // from disk at runtime (ffmpeg drawtext needs a real file path, not a
        // URL) via a dynamic path.join(process.cwd(), ...) call. Next's
        // automatic output file tracing can miss that pattern, which would
        // make caption burn-in fail only in production — force-include it.
        outputFileTracingIncludes: {
            '/api/mithril/trailer/concat': ['./public/fonts/**/*'],
        },
    },
    webpack: (config) => {
        // This is to handle the PDF.js worker
        config.resolve.alias.canvas = false;
        // Add rule for Lottie JSON files
        config.module.rules.push({
            test: /\.lottie$/,
            type: 'asset/source',
            use: {
                loader: 'lottie-loader',
            },
        });
        config.resolve.fallback = { fs: false, net: false, tls: false, child_process: false };
        return config;
    },
    images: {
        remotePatterns: [{
                protocol: 'https',
                hostname: process.env.NEXT_PUBLIC_PICTURES_S3 || 'localhost',
                pathname: '/**',
            },
            {
                protocol: 'https',
                hostname: process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT || 'localhost',
                pathname: '/**',
            },
            {
                protocol: 'https',
                hostname: process.env.NEXT_PUBLIC_WEBTOONS_S3 || 'localhost',
                pathname: '/**',
            },
            {
                protocol: 'https',
                hostname: 'picsum.photos',
                pathname: '/**',
            },
        ],
    },
    async headers() {
        return [{
            source: '/upload/(.*)',
            headers: [{
                key: 'Cache-Control',
                value: 'public, max-age=31536000, immutable',
            }, ],
        }, ];
    },
};

const pwaConfig = withPWA({
    dest: 'public',
    // Service-worker generation is prod-only tooling — running it on every
    // dev cold start adds real webpack compile time for no local benefit.
    disable: process.env.NODE_ENV === 'development',
    experimental: {
        appDir: true, // Ensures the App Router is enabled
    },
});

const config = {
    ...pwaConfig,
    ...nextConfig,
    staticPageGenerationTimeout: 180,
};

// Source-map upload is opt-in: it needs SENTRY_AUTH_TOKEN, which only CI has.
// Without it the build still works, stack traces are just minified.
// withSentryConfig's own webpack plugin work (source map processing, the
// monitoring-tunnel rewrite, etc.) is prod-build tooling too — skip it in
// dev so local cold starts don't pay for it; runtime Sentry init (via
// instrumentation.ts) is unaffected either way.
export default process.env.NODE_ENV === 'production'
    ? withSentryConfig(config, {
        org: process.env.SENTRY_ORG,
        project: process.env.SENTRY_PROJECT,
        silent: !process.env.CI,
        // Tree-shakes the SDK's debug logging out of the client bundle.
        // Replaces the deprecated top-level `disableLogger`.
        webpack: {
            treeshake: {
                removeDebugLogging: true,
            },
        },
        // Route the SDK's requests through our own origin so ad blockers do not
        // eat frontend error reports.
        tunnelRoute: '/monitoring-tunnel',
    })
    : config;