import type { Metadata } from 'next';
import Link from 'next/link';

export const metadata: Metadata = {
  title: 'Page not found',
};

// Next's own 404 page carries an inline style without the nonce, which the
// Content-Security-Policy refuses, so the UI has its own.
export default function NotFound() {
  return (
    <div className="container mx-auto px-4 py-12 text-center space-y-4">
      <h1 className="text-5xl font-extrabold tracking-tight text-foreground pb-2">
        Page not found
      </h1>
      <p className="text-xl text-muted-foreground">There is no page at this address.</p>
      <Link href="/" className="inline-block text-foreground hover:text-muted-foreground transition-colors">
        Go to the home page →
      </Link>
    </div>
  );
}
