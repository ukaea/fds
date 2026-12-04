import { NextRequest, NextResponse } from 'next/server';

// A browser's report of what the page's Content-Security-Policy refused, or
// would have refused, is a few hundred bytes. Anyone can send one, so the
// endpoint reads no more than this.
const LIMIT = 16 * 1024;

export async function POST(request: NextRequest) {
  const body = await readUpTo(request, LIMIT);
  if (body === null) {
    return NextResponse.json({ detail: 'A report is at most 16 KiB' }, { status: 413 });
  }

  let report: unknown;
  try {
    report = JSON.parse(body);
  } catch {
    return NextResponse.json({ detail: 'A report is JSON' }, { status: 400 });
  }

  // One line, whatever the report holds: JSON.stringify escapes its newlines.
  console.warn(`[CSP] ${JSON.stringify(report)}`);
  return new NextResponse(null, { status: 204 });
}

// The body as text, or null once it passes `limit` bytes. Read in pieces rather
// than trusting Content-Length, which a sender may leave out.
async function readUpTo(request: NextRequest, limit: number): Promise<string | null> {
  const chunks: Uint8Array[] = [];
  let size = 0;
  for await (const chunk of request.body ?? []) {
    size += chunk.byteLength;
    if (size > limit) {
      return null;
    }
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString('utf8');
}
