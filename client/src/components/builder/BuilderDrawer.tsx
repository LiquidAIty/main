/**
 * Entity: Projects
 * Relationship: Provides the glass Project-navigation drawer above a translucent scrim, with outside-click and Escape dismissal that keeps the workspace mounted and visible.
 */

import React, { useEffect } from "react";
import { graphInspectorPanelStyle } from "../graph/graphVisualTokens";

type BuilderDrawerColors = {
  panel: string;
  border: string;
  text: string;
  neutral: string;
};

export default function BuilderDrawer({
  title,
  onClose,
  children,
  colors,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  colors: BuilderDrawerColors;
}) {
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || event.isComposing) return;
      event.preventDefault();
      onClose();
    };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0"
      style={{
        zIndex: 1200,
        background: "rgb(4 8 12 / .18)",
        transition: "background-color var(--app-motion-fast, 140ms) ease-out",
      }}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        data-material="inspector"
        data-film-edge="inspector"
        className="absolute top-0 left-0 h-full min-h-0 flex flex-col"
        style={{
          ...graphInspectorPanelStyle({
            width: "min(340px, calc(100vw - 24px))",
            height: "100%",
            borderRadius: "0 16px 16px 0",
            borderLeft: 0,
            display: "flex",
            flexDirection: "column",
            overflow: "hidden",
            fontFamily: "var(--app-font-sans, \"Public Sans\", sans-serif)",
            color: "var(--app-text, #f5f7fa)",
          }),
        }}
        onClick={(event) => event.stopPropagation()}
      >
        <div
          className="flex items-center justify-between shrink-0"
          style={{
            minHeight: 46,
            padding: "0 14px 0 16px",
            borderBottom: "1px solid var(--app-line, rgba(167,176,186,.16))",
            color: "var(--app-text, #f5f7fa)",
          }}
        >
          <div style={{ fontWeight: 600, fontSize: 14 }}>{title}</div>
          <button
            onClick={onClose}
            aria-label="Close Projects"
            className="px-2 py-1 rounded"
            style={{
              border: 0,
              background: "transparent",
              color: "var(--app-text-muted, #a7b0ba)",
            }}
          >
            ✕
          </button>
        </div>
        <div
          className="min-h-0 flex-1 overflow-y-auto"
          style={{
            padding: "12px 16px",
            fontSize: 13,
            color: "var(--app-text-muted, #a7b0ba)",
            scrollbarWidth: "thin",
            scrollbarColor: "var(--app-accent-primary, #4fa2ad) transparent",
          }}
        >
          {children}
        </div>
      </div>
    </div>
  );
}
