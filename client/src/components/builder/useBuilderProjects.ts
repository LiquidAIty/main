/**
 * Entity: Projects
 * Relationship: Resolves URL and preferred selections only against the latest authenticated Project list and clears access on revocation.
 * Entity: Agent Builder
 * Relationship: This file supplies Agent Builder with its active Project identity and the Project-selection state used by the workspace.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  guardedRequest,
  isAbortLikeError,
  isLatestRequestSequence,
  nextRequestSequence,
  safeJson,
} from "./requestGuards";
import { applicationFetch } from '../../lib/applicationApi';

export function useBuilderProjects({
  projectsApi,
  workspaceView,
}: {
  projectsApi: string;
  workspaceView: string;
}) {
  const [activeProject, setActiveProject] = useState("");
  const [projects, setProjects] = useState<any[]>([]);
  const [projectsError, setProjectsError] = useState<string | null>(null);
  const refreshSeq = useRef(0);
  const refreshAbortRef = useRef<AbortController | null>(null);
  const ownedIds = useRef(new Set<string>());
  const mountRefreshRanRef = useRef(false);

  const setActiveProjectWithUrl = useCallback(
    (projectId: string) => {
      const normalizedProjectId = String(projectId ?? "").trim();
      if (normalizedProjectId && !ownedIds.current.has(normalizedProjectId)) return;
      setProjectsError(null);
      const currentSearch = window.location.search.replace(/^\?/, "");
      const current = new URLSearchParams(currentSearch).get("projectId") || "";
      if (normalizedProjectId === activeProject && normalizedProjectId === current) {
        return;
      }
      const nextSearch = new URLSearchParams(window.location.search);
      if (normalizedProjectId) {
        nextSearch.set("projectId", normalizedProjectId);
      } else {
        nextSearch.delete("projectId");
      }
      const nextQs = nextSearch.toString();
      const nextUrl = window.location.pathname + (nextQs ? "?" + nextQs : "") + window.location.hash;
      setActiveProject(normalizedProjectId);
      if (nextQs !== currentSearch) {
        window.history.replaceState({}, "", nextUrl);
      }
    },
    [activeProject],
  );

  const refreshProjects = useCallback(async (reason?: string, preferredProjectId?: string) => {
    const seq = ++refreshSeq.current;
    const requestType = "projects-refresh";
    const requestSeq = nextRequestSequence(requestType);
    refreshAbortRef.current?.abort();
    const controller = new AbortController();
    refreshAbortRef.current = controller;

    try {
      setProjectsError(null);
      console.debug("[refreshProjects]", {
        reason: reason || "unknown",
        workspaceView,
        seq,
      });

      const endpoint = projectsApi;
      const payload = await guardedRequest({
        key: "projects:list:all",
        method: "GET",
        dedupe: false,
        signal: controller.signal,
        fetcher: async (signal) => {
          const response = await applicationFetch(endpoint, { signal });
          const data = await safeJson(response);
          return { response, data };
        },
      });
      const { response, data } = payload;

      if (controller.signal.aborted || seq !== refreshSeq.current || !isLatestRequestSequence(requestType, requestSeq)) return;
      if (response.status === 304 || response.status === 204) return;
      if (!response.ok || !Array.isArray(data?.projects)) {
        if (response.status === 401 || response.status === 403) {
          ownedIds.current.clear();
          setProjects([]);
          setActiveProject("");
        }
        setProjectsError(`Error loading projects (HTTP ${response.status})`);
        return;
      }
      const cards = data.projects.filter((row: any) => typeof row?.id === "string" && row.id.trim());
      ownedIds.current = new Set(cards.map((row: { id: string }) => row.id));
      setProjects(cards);
      const urlId = new URLSearchParams(window.location.search).get("projectId") || "";
      const requested = preferredProjectId || urlId || activeProject;
      if (requested && !ownedIds.current.has(requested) && reason !== "after-delete") {
        // Leave the explicit destination in the URL until the owner chooses
        // another one. Stripping it makes a reload silently open the first deck.
        setActiveProject("");
        setProjectsError("This Project is unavailable. Choose a Project from your account.");
        return;
      }
      setActiveProjectWithUrl(ownedIds.current.has(requested) ? requested : cards[0]?.id || "");
    } catch (err: any) {
      if (isAbortLikeError(err)) return;
      console.error("Error loading projects:", err);
      if (seq !== refreshSeq.current || !isLatestRequestSequence(requestType, requestSeq)) return;
      setProjectsError(err?.message || "Error loading projects");
    }
  }, [activeProject, projectsApi, setActiveProjectWithUrl, workspaceView]);

  const builderProjects = useMemo(() => projects, [projects]);

  useEffect(() => {
    if (mountRefreshRanRef.current) return;
    let cancelled = false;
    const timerId = window.setTimeout(() => {
      if (cancelled || mountRefreshRanRef.current) return;
      mountRefreshRanRef.current = true;
      void refreshProjects("mount");
    }, 0);
    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, [refreshProjects]);

  useEffect(() => {
    return () => {
      refreshAbortRef.current?.abort();
    };
  }, []);

  return {
    activeProject,
    builderProjects,
    projectsError,
    setProjectsError,
    setActiveProjectWithUrl,
    refreshProjects,
  };
}
