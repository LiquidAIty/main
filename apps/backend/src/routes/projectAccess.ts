/**
 * Entity: Projects
 * Relationship: Resolves references within the authenticated owner scope and passes the canonical Project ID to downstream routes.
 * Entity: Authentication
 * Relationship: This file derives the authenticated user from each request before returning any owner-scoped Project identity.
 */

import type { Request, Response } from 'express';
import { getOwnedProjectByReference } from '../services/projectStore';

export function authenticatedUserId(req: Request): string | null {
  const userId = String((req as Request & { userId?: string }).userId || '').trim();
  return userId || null;
}

export async function authorizeCardProject(req: Request, projectId: string): Promise<string | null> {
  const userId = authenticatedUserId(req);
  if (!userId) return null;
  const project = await getOwnedProjectByReference(projectId, userId);
  return project?.ownerUserId === userId ? project.id : null;
}

export async function requireOwnedProject(
  req: Request,
  res: Response,
  projectId: string,
): Promise<{ ownerUserId: string; projectId: string } | null> {
  const ownerUserId = authenticatedUserId(req);
  if (!ownerUserId) {
    res.status(401).json({ ok: false, error: 'project_owner_session_required' });
    return null;
  }
  const project = await getOwnedProjectByReference(projectId, ownerUserId);
  if (!project || project.ownerUserId !== ownerUserId) {
    res.status(404).json({ ok: false, error: 'project_not_found' });
    return null;
  }
  return { ownerUserId, projectId: project.id };
}
