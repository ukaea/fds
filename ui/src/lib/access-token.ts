import { getToken } from 'next-auth/jwt';

/**
 * The signed-in person's access token for FDS, read from the encrypted session
 * cookie among `headers`, or undefined when no one is signed in. Only server
 * code can read it: the session the browser is given leaves it out.
 *
 * Auth.js gives the cookie its https name when AUTH_URL is an https address,
 * so the same setting decides which name to look for here.
 */
export async function accessToken(headers: Headers): Promise<string | undefined> {
  const token = await getToken({
    req: { headers },
    secret: process.env.AUTH_SECRET,
    secureCookie: process.env.AUTH_URL?.startsWith('https://') ?? false,
  });
  return token?.accessToken;
}
