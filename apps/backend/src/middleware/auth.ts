/**
 * Entity: Authentication
 * Relationship: Binds protected requests to their session owner and allows local bootstrap only for a first request without a session cookie.
 */

import { Request, Response, NextFunction } from 'express';
import {
  createLocalSession,
  getUserBySessionId,
  LOCAL_USER_EMAIL,
  setSessionCookie,
} from '../auth/sessionStore';
import { isLocalDevLoopbackRequest } from '../security/requestAccess';

export async function authMiddleware(req: Request, res: Response, next: NextFunction): Promise<void> {
  const sessionId = req.cookies.sid;
  if (sessionId !== undefined) {
    try {
      const user = await getUserBySessionId(sessionId);
      if (user) {
        (req as any).userId = user.id;
        res.locals.allowCodexAccount = user.email === LOCAL_USER_EMAIL && isLocalDevLoopbackRequest(req);
        next();
        return;
      }
      // A revoked identity must never change to the developer account during a protected request.
      res.status(401).json({ error: 'Session expired or revoked. Sign in again.' });
      return;
    } catch (error: any) {
      res.status(500).json({ error: error.message || 'Internal server error' });
      return;
    }
  }

  if (isLocalDevLoopbackRequest(req)) {
    try {
      const { user, session } = await createLocalSession();
      setSessionCookie(res, session.id, req);
      (req as any).userId = user.id;
      res.locals.allowCodexAccount = user.email === LOCAL_USER_EMAIL;
      next();
      return;
    } catch (error: any) {
      res.status(500).json({ error: error.message || 'Internal server error' });
      return;
    }
  }

  res.status(401).json({ error: 'Not authenticated' });
}
