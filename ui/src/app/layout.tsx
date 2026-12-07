import type { Metadata } from 'next';
import { headers } from 'next/headers';
import { Inter } from 'next/font/google';
import './globals.css';
import Link from 'next/link';
import { Providers } from "@/components/providers";
import { UserMenu } from "@/components/user-menu";
import { ThemeToggle } from "@/components/theme-toggle";
import { BrandMark } from "@/components/brand-mark";
import { FdsVersion } from "@/components/fds-version";
import { THEME_SCRIPT } from "@/lib/theme";

const inter = Inter({ subsets: ['latin'] });

export const metadata: Metadata = {
  title: 'Fusion Data Service',
  description: 'Default UI for the Fusion Data Service',
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // The page's nonce, from src/proxy.ts. Reading it renders every page per
  // request, which a nonce needs anyway.
  const nonce = (await headers()).get('x-nonce') ?? undefined;
  return (
    // The head script sets data-theme before React hydrates, so the server's
    // markup and the client's differ on that one attribute by design.
    <html lang="en" suppressHydrationWarning>
      <head>
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className={inter.className}>
        <Providers>
          <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 flex items-center justify-start overflow-hidden">
            <BrandMark className="h-[110vh] translate-x-[10%] opacity-[0.10]" />
          </div>
          <div className="min-h-screen flex flex-col">
            <nav className="glass sticky top-0 z-50 border-b border-border">
              <div className="container mx-auto h-16 flex items-center justify-between gap-4">
                <div className="flex items-center gap-8">
                  <Link href="/" className="flex items-center gap-2.5 text-foreground hover:text-muted-foreground transition-colors">
                    <BrandMark className="h-7" />
                    <span className="text-lg font-bold tracking-tight">Fusion Data Service</span>
                  </Link>
                  <div className="hidden md:flex items-center gap-8 text-sm font-medium text-muted-foreground">
                    <Link href="/facilities" className="hover:text-foreground transition-colors">
                      Facilities
                    </Link>
                    <Link href="/simulations" className="hover:text-foreground transition-colors">
                      Simulations
                    </Link>
                    <Link href="/datasets" className="hover:text-foreground transition-colors">
                      Datasets
                    </Link>
                    <Link href="/collections" className="hover:text-foreground transition-colors">
                      Collections
                    </Link>
                    <Link href="/sources" className="hover:text-foreground transition-colors">
                      Data Sources
                    </Link>
                  </div>
                </div>
                <div className="flex items-center gap-4">
                  <ThemeToggle />
                  <UserMenu />
                </div>
              </div>
            </nav>

            <main className="flex-1 py-8">
               {children}
            </main>

            <footer className="border-t border-border py-8 mt-auto">
              <div className="container mx-auto text-center text-sm text-muted-foreground">
                Fusion Data Service
                <FdsVersion prefix=" · " />
              </div>
            </footer>
          </div>
        </Providers>
      </body>
    </html>
  );
}
