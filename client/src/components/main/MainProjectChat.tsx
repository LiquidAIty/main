/**
 * Entity: Main Chat
 * Relationship: Renders native Markdown, preserves literal human identifiers and links assistant references to verified Project records.
 * Entity: Trading Workbench
 * Relationship: Renders assistant-authored analytical view links against the current Project's existing workspace routes.
 * Entity: Agent Messaging
 * Relationship: Offers @agent completion from the current authorized roster and renders references in Main replies.
 * Entity: Main Attachments
 * Relationship: Submits validated composer attachments through the conversation callback and renders saved images through authenticated Hermes media.
 * Entity: Voice
 * Relationship: The existing microphone control carries the current draft and images into the same saved-agent conversation without changing layout.
 * Entity: Project Knowledge Graph
 * Relationship: This file displays exact current assistant-side Entity and Know references as named graph focus actions without rewriting stored messages.
 */

import {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Virtuoso, type VirtuosoHandle } from "react-virtuoso";
import { marked, type Token, type Tokens } from 'marked';
import { inlineReferences, typedReference } from '../builder/ProjectReferences';
import type { HermesChatMessage } from '../../features/hermes/useHermesMainChat';
import { hermesWebappHost } from '../../features/hermes/hermesHost';
import {
  HERMES_MACHINE_NOTICE_DISPLAY_KINDS,
  parseHermesAgentMessage,
  parseHermesProcessNotification,
} from '../../features/hermes/hermesChatPresentation';
import type { HermesMentionTarget } from '../../features/hermes/hermesMentions';

import UploadAttachment from "../knowledge/UploadAttachment";
import { CALM_STATE_COLORS, type CalmState } from "../graph/graphVisualTokens";
import {
  prepareChatBubbleText,
  tightChatBubbleTextWidth,
} from "../builder/pretextBubbleLayout";
import type {
  CanonicalEntityFocusTarget,
  CanonicalEntityMatcher,
} from "../builder/canonicalEntityLinks";

type MainProjectChatColors = {
  primary: string;
  panel: string;
  border: string;
  text: string;
  neutral: string;
};

type MainChatRunInput = {
  images?: ComposerImage[];
  files?: ComposerTextFile[];
  voiceTurn?: boolean;
};

type MainChatVoicePhase = "idle" | "requesting" | "listening" | "processing" | "speaking" | "error";

type MainChatApprovalChoice = 'once' | 'session' | 'always' | 'deny';

export type MainChatPendingRequest = {
  id: string;
  kind: 'approval' | 'clarify';
  command?: string;
  description?: string;
  choices?: MainChatApprovalChoice[];
  questions?: Array<{
    qid: string;
    question: string;
    choices?: string[] | null;
    multi_select?: boolean;
  }>;
};

const MAX_MAIN_CHAT_IMAGES = 4;
const MAX_MAIN_CHAT_FILES = 4;
const MAX_COMPOSER_FILE_BYTES = 512 * 1024;
const COMPOSER_FILE_EXTENSION = /\.(md|markdown|txt|json|ya?ml|csv|tsv|log|xml|html|css|js|jsx|ts|tsx|py|sh|ps1|sql|toml|ini|rst)$/i;

// Marked escapes every character in a codespan's token text. React escapes
// strings again, so undo exactly that one layer; stored entities survive.
function decodeMarkedCodeSpan(value: string): string {
  return value.replace(/&(amp|lt|gt|quot|#39);/g, (_, entity: string) => (
    entity === 'amp' ? '&' : entity === 'lt' ? '<' : entity === 'gt' ? '>'
      : entity === 'quot' ? '"' : "'"
  ));
}

export function safeText(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    const json = JSON.stringify(value);
    if (typeof json === "string") return json;
  } catch {
    // fallback below
  }
  return String(value);
}

export type MainProjectChatMessage = HermesChatMessage;

function shouldRenderMessage(message: MainProjectChatMessage): boolean {
  return Boolean(safeText(message.text).trim() || message.images?.length);
}

const legacyMessageKeys = new WeakMap<MainProjectChatMessage, string>();
let legacyMessageKey = 0;

function messageItemKey(_index: number, message: MainProjectChatMessage): string {
  if (message.messageUid) return `message:${message.messageUid}`;
  if (message.rowId !== undefined) return `row:${message.rowId}`;
  if (message.committedRowId !== undefined) return `committed:${message.committedRowId}`;
  if (message.submissionId) return `submission:${message.submissionId}:${message.role}`;
  if (message.admissionId) return `admission:${message.admissionId}:${message.role}`;
  if (message.liveId) return message.liveId;
  const previous = legacyMessageKeys.get(message);
  if (previous) return previous;
  const key = `legacy:${++legacyMessageKey}`;
  legacyMessageKeys.set(message, key);
  return key;
}

function ChatImage({ image }: { image: NonNullable<HermesChatMessage['images']>[number] }) {
  const [loaded, setLoaded] = useState<{ path: string; url: string } | null>(null);
  const { path, dataUrl } = image;
  useEffect(() => {
    if (!path || dataUrl) return;
    const controller = new AbortController();
    void (async () => {
      const media = await hermesWebappHost().fetchJSON?.<{ data_url: string }>(
        '/api/media?' + new URLSearchParams({ path }), { signal: controller.signal },
      );
      if (!controller.signal.aborted && media?.data_url) setLoaded({ path, url: media.data_url });
    })().catch(() => undefined);
    return () => controller.abort();
  }, [path, dataUrl]);
  const url = dataUrl || (loaded?.path === path ? loaded?.url : undefined);
  return url && /^data:image\/(?:png|jpeg|gif|webp);base64,/i.test(url)
    ? <img src={url} alt={image.name} style={{ width: 104, maxWidth: '100%', maxHeight: 104, objectFit: 'contain', borderRadius: 8 }} />
    : <span>{image.name}</span>;
}

type ComposerImage = { name: string; mediaType: string; dataUrl: string; kind: "user-upload" };
type ComposerTextFile = { name: string; text: string };
const COMPOSER_IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];
const MAX_COMPOSER_IMAGE_BYTES = 2 * 1024 * 1024;

const CANONICAL_ENTITY_LINK_STYLE = Object.freeze({
  display: "inline",
  margin: 0,
  padding: 0,
  border: 0,
  background: "transparent",
  color: "#A7B0BA",
  cursor: "pointer",
  font: "inherit",
  fontStyle: "italic",
  letterSpacing: "inherit",
  lineHeight: "inherit",
  textAlign: "inherit",
  textDecoration: "underline",
  textDecorationStyle: "dotted",
  textUnderlineOffset: 3,
} as const);

function readComposerTextFile(file: File): Promise<ComposerTextFile> {
  const name = (file.name || "").trim();
  if (name.length > 200 || /[\\/]/.test(name)) {
    return Promise.reject(new Error("The attachment filename must be at most 200 characters without path separators."));
  }
  if (!COMPOSER_FILE_EXTENSION.test(name)) {
    return Promise.reject(new Error("Attach a Markdown, text, or code file such as .md, .txt or .json."));
  }
  if (file.size < 1 || file.size > MAX_COMPOSER_FILE_BYTES) {
    return Promise.reject(new Error("Each file must be between 1 byte and 512 KB."));
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error(`Could not read ${name}.`));
    reader.onload = () => {
      if (typeof reader.result !== "string" || !reader.result.trim()) {
        reject(new Error(`${name} has no text to attach.`));
        return;
      }
      resolve({ name, text: reader.result });
    };
    reader.readAsText(file);
  });
}

function readComposerImage(file: File): Promise<ComposerImage> {
  if (!COMPOSER_IMAGE_TYPES.includes(file.type)) {
    return Promise.reject(new Error("Choose a PNG, JPEG, WebP or GIF image."));
  }
  if (file.size < 1 || file.size > MAX_COMPOSER_IMAGE_BYTES) {
    return Promise.reject(new Error("Each image must be between 1 byte and 2 MB."));
  }
  const name = (file.name || "image.png").trim();
  if (name.length > 200 || /[\\/]/.test(name)) {
    return Promise.reject(new Error("The image filename must be at most 200 characters without path separators."));
  }
  if (!/\.(png|jpe?g|webp|gif)$/i.test(name)) {
    return Promise.reject(new Error("Use a PNG, JPEG, WebP or GIF filename."));
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error(`Could not read ${name}.`));
    reader.onload = () => {
      if (typeof reader.result !== "string") {
        reject(new Error(`Could not read ${name}.`));
        return;
      }
      resolve({ name, mediaType: file.type, dataUrl: reader.result, kind: "user-upload" });
    };
    reader.readAsDataURL(file);
  });
}

function MainChatRequestPanel({
  colors,
  request,
  onApproval,
  onClarify,
  onCancel,
}: {
  colors: MainProjectChatColors;
  request: MainChatPendingRequest;
  onApproval?: (id: string, choice: MainChatApprovalChoice) => void;
  onClarify?: (id: string, answers: Record<string, string | null>) => void;
  onCancel?: (id: string) => void;
}) {
  const [staged, setStaged] = useState<Record<string, { choices: string[]; draft: string }>>({});
  useEffect(() => setStaged({}), [request.id]);
  const questions = request.questions || [];
  const approvalLabels: Record<MainChatApprovalChoice, string> = {
    once: 'Approve once',
    session: 'Approve for session',
    always: 'Always approve',
    deny: 'Deny',
  };
  const setChoice = (qid: string, choice: string, multi: boolean) => {
    setStaged((current) => {
      const previous = current[qid] || { choices: [], draft: '' };
      const choices = multi
        ? previous.choices.includes(choice)
          ? previous.choices.filter((item) => item !== choice)
          : [...previous.choices, choice]
        : [choice];
      return { ...current, [qid]: { ...previous, choices } };
    });
  };
  const submitClarify = () => {
    const answers = Object.fromEntries(questions.map((question) => {
      const answer = staged[question.qid] || { choices: [], draft: '' };
      const draft = answer.draft.trim();
      if (question.multi_select) {
        const combined = [...answer.choices, ...(draft ? [draft] : [])];
        return [question.qid, combined.length ? JSON.stringify(combined) : null];
      }
      return [question.qid, answer.choices[0] || draft || null];
    }));
    onClarify?.(request.id, answers);
  };

  return (
    <section
      data-testid="main-chat-hermes-request"
      aria-label={request.kind === 'approval' ? 'Hermes approval request' : 'Hermes clarification request'}
      style={{
        display: 'grid', gap: 9, margin: '0 4px 9px', padding: 11,
        borderRadius: 11, border: `1px solid ${colors.border}`,
        background: 'rgba(16,20,24,0.96)', color: colors.text, fontSize: 12,
      }}
    >
      {request.kind === 'approval' ? (
        <>
          <strong>Hermes needs approval</strong>
          {request.description ? <span>{request.description}</span> : null}
          {request.command ? <code style={{ overflowWrap: 'anywhere' }}>{request.command}</code> : null}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7 }}>
            {(request.choices?.length
              ? request.choices
              : ['once', 'deny'] as MainChatApprovalChoice[]).map((choice) => (
              <button key={choice} type="button" onClick={() => onApproval?.(request.id, choice)}>
                {approvalLabels[choice]}
              </button>
            ))}
          </div>
        </>
      ) : (
        <>
          <strong>Hermes needs clarification</strong>
          {questions.map((question) => {
            const answer = staged[question.qid] || { choices: [], draft: '' };
            return (
              <fieldset key={question.qid} style={{ display: 'grid', gap: 7, border: 0, padding: 0 }}>
                <legend>{question.question}</legend>
                {question.choices?.length ? (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {question.choices.map((choice) => (
                      <label key={choice} style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                        <input
                          type={question.multi_select ? 'checkbox' : 'radio'}
                          name={`clarify-${request.id}-${question.qid}`}
                          checked={answer.choices.includes(choice)}
                          onChange={() => setChoice(question.qid, choice, question.multi_select === true)}
                        />
                        {choice}
                      </label>
                    ))}
                  </div>
                ) : null}
                <input
                  aria-label={`${question.question} answer`}
                  placeholder={question.choices?.length ? 'Other answer (optional)' : 'Type your answer'}
                  value={answer.draft}
                  onChange={(event) => setStaged((current) => ({
                    ...current,
                    [question.qid]: { ...answer, draft: event.target.value },
                  }))}
                />
              </fieldset>
            );
          })}
          <div style={{ display: 'flex', gap: 7 }}>
            <button type="button" onClick={submitClarify}>Confirm and continue</button>
            <button type="button" onClick={() => onCancel?.(request.id)}>Skip</button>
          </div>
        </>
      )}
    </section>
  );
}

function followLatestOutput(atBottom: boolean): "auto" | false {
  return atBottom ? "auto" : false;
}

function linkedChatText(
  text: string,
  role: MainProjectChatMessage["role"],
  entityMatcher: CanonicalEntityMatcher | null | undefined,
  onEntityFocus: ((target: CanonicalEntityFocusTarget) => void) | undefined,
  keyPrefix: string,
  referenceHint = '',
): ReactNode[] {
  if (role !== 'assistant') return [text];
  const segments = entityMatcher?.segmentMessage(role, text) || [{ text }];
  return segments.map((segment, index) => segment.target && onEntityFocus ? (
    <button
      key={`${keyPrefix}:entity:${index}`}
      type="button"
      aria-label={`Open ${segment.text} in graph`}
      onClick={() => onEntityFocus(segment.target!)}
      style={{ ...CANONICAL_ENTITY_LINK_STYLE, color: segment.target.view === 'knowgraph' ? '#efbf71'
        : segment.target.view === 'thinkgraph' ? '#8bdfd9' : CANONICAL_ENTITY_LINK_STYLE.color }}
    >
      {segment.text}
    </button>
  ) : <Fragment key={`${keyPrefix}:text:${index}`}>{inlineReferences(segment.text, referenceHint)}</Fragment>);
}

function safeMarkdownUrl(value: string): string | null {
  try {
    const parsed = new URL(value);
    return ['http:', 'https:'].includes(parsed.protocol) ? parsed.toString() : null;
  } catch {
    return null;
  }
}

function chatLink(destination: string, role: string) {
  let workspaceHref: string | null = null;
  const analystLink = /^(analyst|analyst-entity):(.+)$/.exec(destination);
  const tradingView = /^trading-view:(analyst|hedger|designer|quant|trading|quant-optimization|quant-backtests|quant-bots)$/.exec(destination)?.[1];
  if (role === 'assistant' && (analystLink || tradingView) && window.location.pathname === '/agentbuilder') {
    const projectId = new URLSearchParams(window.location.search).get('projectId');
    if (projectId) {
      const params = new URLSearchParams({ projectId });
      if (analystLink) {
        try {
          const topic = decodeURIComponent(analystLink[2]).trim();
          if (topic.length >= 3 && topic.length <= 150 && !/[\u0000-\u001f]/.test(topic)) {
            params.set('workspace', 'analyst');
            params.set(analystLink[1] === 'analyst-entity' ? 'analystSubject' : 'analystTopic', topic);
          }
        } catch { /* Invalid view references remain plain text. */ }
      } else if (tradingView) {
        const [workspace, tab] = tradingView.split('-');
        params.set('workspace', workspace);
        if (tab) params.set('quantView', tab);
      }
      if (params.has('workspace')) workspaceHref = `/agentbuilder?${params}`;
    }
  }
  return workspaceHref || safeMarkdownUrl(destination);
}

// Render only supported Markdown tokens as React nodes. Raw HTML remains inert text.
// Keep the original message for copying, history, streaming updates and graph references.
// Only reinterpret escaped formatting in prose. Let Marked identify code, HTML and links
// before the second pass, so an escaped marker in a literal never becomes formatting.
function chatTokens(text: string) {
  const options = { gfm: true, breaks: true };
  const tokens = marked.lexer(text, options);
  if (!/\\[#*_]/.test(text)) return tokens;
  return tokens.flatMap((block): Token[] => {
    if (block.type !== 'paragraph' || !block.tokens?.some((t: Token) => t.type === 'escape')) return [block];
    const raw = block.tokens.map((t: Token) => t.type === 'escape' && /^[#*_]$/.test(t.text)
      ? t.text : t.raw).join('');
    const parsed = marked.lexer(raw, options);
    // Respect standalone escaped punctuation, hashes in prose and incomplete delimiters.
    let formatted = false;
    marked.walkTokens(parsed, t => { if (['heading', 'strong', 'em'].includes(t.type)) formatted = true; });
    return formatted ? parsed : [block];
  });
}

export function renderChatMarkdown(
  text: string,
  role: MainProjectChatMessage["role"],
  entityMatcher: CanonicalEntityMatcher | null | undefined,
  onEntityFocus: ((target: CanonicalEntityFocusTarget) => void) | undefined,
): ReactNode {
  function render(tokens: Token[], prefix: string, inLink = false, referenceHint = ''): ReactNode[] {
    return tokens.map((token, i) => {
      const key = prefix + ':' + i;
      const nested = 'tokens' in token ? token.tokens : undefined;
      const children = () => render(nested ?? [], key, inLink, referenceHint);
      const plain = (value: string) => (
        inLink ? value : linkedChatText(value, role, entityMatcher, onEntityFocus, key, referenceHint)
      );
      switch (token.type) {
        case 'space': return null;
        case 'br': return <br key={key}/>;
        case 'hr': return <hr key={key}/>;
        case 'heading': return <div key={key} role="heading" aria-level={token.depth}>{children()}</div>;
        case 'paragraph': return <p key={key}>{children()}</p>;
        case 'strong': return <strong key={key}>{children()}</strong>;
        case 'em': return <em key={key}>{children()}</em>;
        case 'del': return <del key={key}>{children()}</del>;
        case 'blockquote': return <blockquote key={key}>{children()}</blockquote>;
        case 'code': return <pre key={key}><code>{token.text}</code></pre>;
        case 'codespan': {
          const codeText = decodeMarkedCodeSpan(token.text);
          const ref = !inLink && role === 'assistant' ? entityMatcher?.segmentMessage(role, codeText) : null;
          if (ref?.length === 1 && ref[0].target && ref[0].text !== codeText) {
            return <Fragment key={key}>{plain(codeText)}</Fragment>;
          }
          const previous = tokens[i - 1];
          const hint = previous?.type === 'text' ? previous.raw : referenceHint;
          return !inLink && role === 'assistant'
            ? <Fragment key={key}>{inlineReferences(codeText, hint, true)}</Fragment>
            : <code key={key}>{codeText}</code>;
        }
        case 'link': {
          const record = !inLink && role === 'assistant' && typedReference(token.href, token.text);
          if (record) return <Fragment key={key}>{record}</Fragment>;
          const href = chatLink(token.href, role);
          if (!href || inLink) return <Fragment key={key}>{children()}</Fragment>;
          return <a key={key} href={href} target={href.startsWith('/') ? undefined : '_blank'} rel="noreferrer">
            {render(nested ?? [], key, true)}
          </a>;
        }
        case 'list': {
          const list = token as Tokens.List;
          const items = list.items.map((item, n) => <li key={n}>{render(item.tokens, key + n)}</li>);
          return list.ordered ? <ol key={key} start={list.start || 1}>{items}</ol> : <ul key={key}>{items}</ul>;
        }
        case 'table': {
          const table = token as Tokens.Table;
          const columnHints = table.header.map(cell => cell.text.trim());
          return <div className="main-table" role="region" aria-label="Message table" tabIndex={0} key={key}>
            <table><thead><tr>{table.header.map((cell, j) =>
              <th scope="col" key={j}>{render(cell.tokens, key + 'h' + j)}</th>)}</tr></thead>
              <tbody>{table.rows.map((row, n) => <tr key={n}>{row.map((cell, j) =>
                <td key={j} style={{ textAlign: cell.align || undefined }}>
                  {render(cell.tokens, key + n + ':' + j, false, columnHints[j] || '')}
                </td>)}</tr>)}</tbody>
            </table>
          </div>;
        }
        case 'text': return <Fragment key={key}>{nested ? children() : plain(token.raw)}</Fragment>;
        case 'escape': return token.text;
        default: return token.raw;
      }
    });
  }
  return <div className="main-prose">{render(chatTokens(text), 'body')}</div>;
}

function MainProjectChatMessageBubble({
  colors,
  laneWidth,
  message,
  entityMatcher,
  onEntityFocus,
  onEvidenceFocus,
}: {
  colors: MainProjectChatColors;
  laneWidth: number | null;
  message: MainProjectChatMessage;
  entityMatcher?: CanonicalEntityMatcher | null;
  onEntityFocus?: (target: CanonicalEntityFocusTarget) => void;
  onEvidenceFocus?: (episodeId: string) => void;
}) {
  const text = safeText(message.text);
  const isUser = message.role === "user";
  const agentMessage = isUser || message.displayKind === 'internal_notification'
    ? parseHermesAgentMessage(text) : null;
  const processNotification = isUser ? parseHermesProcessNotification(text) : null;
  // Long messages share the same pane-relative edges. Pretext shrink-wraps
  // compact bubbles, where the text itself should determine the width.
  const fullLane = text.length > 160;
  const horizontalPadding = isUser ? 30 : 32;
  const maximumShare = isUser ? 0.82 : 0.92;
  const maximumBubbleWidth = laneWidth == null
    ? null
    : Math.max(
        horizontalPadding + 1,
        laneWidth * maximumShare,
      );
  // The browser wraps streaming text as it arrives. Measure once it settles.
  const measurementEnabled = !fullLane && laneWidth != null && message.status !== 'pending' && !message.images?.length;
  const prepared = useMemo(
    () => measurementEnabled ? prepareChatBubbleText(text) : null,
    [measurementEnabled, text],
  );
  const measuredContentWidth = useMemo(
    () => tightChatBubbleTextWidth(
      prepared,
      maximumBubbleWidth == null ? 0 : maximumBubbleWidth - horizontalPadding,
    ),
    [maximumBubbleWidth, prepared],
  );
  const measuredBubbleWidth = measuredContentWidth == null
    ? null
    : Math.ceil(measuredContentWidth + horizontalPadding);
  if (agentMessage) {
    return (
      <MainProjectChatAgentMessageNote
        colors={colors}
        message={agentMessage}
        entityMatcher={entityMatcher}
        onEntityFocus={onEntityFocus}
      />
    );
  }
  if (message.displayKind && HERMES_MACHINE_NOTICE_DISPLAY_KINDS.has(message.displayKind)) {
    return (
      <MainProjectChatTimelineNotice
        colors={colors}
        headline={text}
        detail={message.asyncResult}
        kind={message.displayKind}
      />
    );
  }
  if (processNotification) {
    return (
      <MainProjectChatTimelineNotice
        colors={colors}
        headline={processNotification.headline}
        detail={processNotification.detail || undefined}
        kind="process_notification"
      />
    );
  }
  return (
    <div
      style={{
        display: "flex",
        justifyContent: isUser ? "flex-end" : "flex-start",
        width: "100%",
      }}
    >
      <div
        data-testid="main-chat-message-frame"
        style={{
          maxWidth: fullLane ? "100%" : `${Math.round(maximumShare * 100)}%`,
          width: fullLane ? "100%" : measuredBubbleWidth ?? "fit-content",
        }}
      >
        <div
          style={{
            boxSizing: "border-box",
            width: "100%",
            padding: isUser ? "11px 15px 12px 15px" : "11px 16px 12px 16px",
            color: colors.text,
            whiteSpace: "pre-wrap",
            overflowWrap: "break-word",
            wordBreak: "normal",
            lineHeight: 1.55,
            fontSize: 13.5,
            letterSpacing: "-0.01em",
            borderRadius: isUser
              ? "16px 16px 5px 16px"
              : "16px 16px 16px 6px",
            background: isUser
              ? "var(--film-question, linear-gradient(165deg, rgba(52,56,62,.78), rgba(30,34,40,.82)))"
              : "var(--film-prose, linear-gradient(180deg, rgba(28,30,34,.48), rgba(22,24,28,.64)))",
            boxShadow: "inset 0 1px 0 rgba(255,255,255,.045)",
          }}
        >
          {!isUser && message.speaker && message.speaker.toLowerCase() !== 'main' ? (
            <div data-testid="main-chat-message-speaker">@{message.speaker}</div>
          ) : null}
          {message.status === 'error' ? text : renderChatMarkdown(text, message.role, isUser ? null : entityMatcher, onEntityFocus)}
          {message.images?.length ? (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: text ? 8 : 0 }}>
              {message.images.map((image, index) => <ChatImage key={image.path ?? index} image={image} />)}
            </div>
          ) : null}
          {!isUser && message.linkedEvidenceIds?.length && onEvidenceFocus ? (
            <span data-testid="main-chat-evidence-links" style={{
              display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 10,
            }}>
              {message.linkedEvidenceIds.map((episodeId, index) => (
                <button
                  key={episodeId}
                  type="button"
                  aria-label={`Open Know ${index + 1} in graph`}
                  onClick={() => onEvidenceFocus(episodeId)}
                  style={{
                    border: '1px solid rgba(214,148,72,0.42)',
                    borderRadius: 999,
                    background: 'rgba(214,148,72,0.10)',
                    color: '#E2A75E',
                    cursor: 'pointer',
                    fontSize: 11,
                    lineHeight: 1.2,
                    padding: '3px 8px',
                  }}
                >Know{message.linkedEvidenceIds!.length > 1 ? ` ${index + 1}` : ''}</button>
              ))}
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function MainProjectChatTimelineNotice({
  colors,
  headline,
  detail,
  kind,
}: {
  colors: MainProjectChatColors;
  headline: string;
  detail?: string;
  kind: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div
      data-testid="main-chat-timeline-notice"
      data-display-kind={kind}
      style={{
        boxSizing: "border-box",
        width: "100%",
        color: colors.neutral,
        fontSize: 12,
        lineHeight: 1.45,
        padding: "3px 4px",
        overflowWrap: "break-word",
      }}
    >
      <button
        type="button"
        disabled={!detail}
        aria-expanded={detail ? open : undefined}
        onClick={() => detail && setOpen((value) => !value)}
        style={{
          background: "transparent",
          border: 0,
          color: "inherit",
          cursor: detail ? "pointer" : "default",
          font: "inherit",
          padding: 0,
          textAlign: "left",
        }}
      >{headline}</button>
      {open && detail ? (
        <pre
          data-testid="main-chat-timeline-detail"
          style={{
            margin: "6px 0 0",
            padding: "8px 10px",
            maxHeight: 260,
            overflow: "auto",
            whiteSpace: "pre-wrap",
            overflowWrap: "anywhere",
            border: `1px solid ${colors.border}`,
            borderRadius: 8,
            color: colors.text,
            background: "rgba(20,22,26,.42)",
            font: "inherit",
            fontSize: 11.5,
          }}
        >{detail}</pre>
      ) : null}
    </div>
  );
}

function MainProjectChatAgentMessageNote({
  colors,
  message,
  entityMatcher,
  onEntityFocus,
}: {
  colors: MainProjectChatColors;
  message: { sender: string; handle: string; body: string };
  entityMatcher?: CanonicalEntityMatcher | null;
  onEntityFocus?: (target: CanonicalEntityFocusTarget) => void;
}) {
  return (
    <div
      data-testid="main-chat-agent-message-note"
      style={{
        boxSizing: "border-box",
        width: "100%",
        color: colors.neutral,
        fontSize: 11.5,
        lineHeight: 1.45,
        padding: "3px 4px",
        overflowWrap: "break-word",
      }}
    >
      <div style={{ textAlign: "center" }}>Message from {message.sender}</div>
      {message.body ? (
        <details style={{ marginTop: 2, textAlign: "center" }}>
          <summary style={{ cursor: "pointer", userSelect: "none" }}>show message</summary>
          <div
            style={{
              marginTop: 5,
              padding: "8px 10px",
              border: `1px solid ${colors.border}`,
              borderRadius: 8,
              textAlign: "left",
              color: colors.text,
              background: "rgba(20,22,26,.42)",
            }}
          >{renderChatMarkdown(message.body, 'assistant', entityMatcher, onEntityFocus)}</div>
        </details>
      ) : null}
    </div>
  );
}

export default function MainProjectChat({
  messages,
  captureEnabled, onCaptureChange, savingCapture,
  mentionTargets = [],
  onSend,
  knowledgeProjectId,
  colors,
  busy = false,
  historyLoading = false,
  error = null,
  voiceError = null,
  voicePhase = "idle",
  onVoiceStart,
  onVoiceStop,
  onStop,
  onResumeQueue,
  deepthought = null,
  pendingRequest,
  onApproval,
  onClarify,
  onRequestCancel,
  draft,
  onDraftChange,
  entityMatcher,
  onEntityFocus,
  onEvidenceFocus,
}: {
  messages: MainProjectChatMessage[];
  captureEnabled?: boolean | null;
  onCaptureChange?: (enabled: boolean) => void;
  savingCapture?: boolean;
  mentionTargets?: readonly HermesMentionTarget[];
  onSend: (t: string, runInput?: MainChatRunInput) => void | boolean | Promise<boolean | void>;
  knowledgeProjectId: string;
  colors: MainProjectChatColors;
  /** A real Card turn is active; the composer remains available. */
  busy?: boolean;
  /** The send request is opening. */
  connecting?: boolean;
  /** Project conversation history is loading; prevent a send that could be overwritten by readback. */
  historyLoading?: boolean;
  /** Visible transport/configuration failure; never represented as assistant speech. */
  error?: string | null;
  voiceError?: string | null;
  voicePhase?: MainChatVoicePhase;
  onVoiceStart?: (draft: string, runInput: MainChatRunInput) => void | boolean | Promise<boolean>;
  onVoiceStop?: () => void;
  onStop?: () => void;
  onResumeQueue?: () => void;
  deepthought?: string | null;
  pendingRequest?: MainChatPendingRequest | null;
  onApproval?: (id: string, choice: MainChatApprovalChoice) => void;
  onClarify?: (id: string, answers: Record<string, string | null>) => void;
  onRequestCancel?: (id: string) => void;
  draft?: string;
  onDraftChange?: (value: string) => void;
  entityMatcher?: CanonicalEntityMatcher | null;
  onEntityFocus?: (target: CanonicalEntityFocusTarget) => void;
  onEvidenceFocus?: (episodeId: string) => void;
}) {
  const [localDraft, setLocalDraft] = useState("");
  const [selectedAddressIndex, setSelectedAddressIndex] = useState(0);
  const [messageLaneWidth, setMessageLaneWidth] = useState<number | null>(null);
  const [isAtBottom, setIsAtBottom] = useState(true);
  const [images, setImages] = useState<ComposerImage[]>([]);
  const [files, setFiles] = useState<ComposerTextFile[]>([]);
  const [imageError, setImageError] = useState<string | null>(null);
  const [readingImages, setReadingImages] = useState(false);
  const [readingFiles, setReadingFiles] = useState(false);
  const [submissionPending, setSubmissionPending] = useState(false);
  const imageReadRef = useRef(false);
  const imageReadEpochRef = useRef(0);
  const fileReadRef = useRef(false);
  const fileReadEpochRef = useRef(0);
  const submissionRef = useRef(false);
  const interactionDisabled = Boolean(historyLoading || submissionPending || savingCapture);
  useEffect(() => {
    imageReadEpochRef.current += 1;
    imageReadRef.current = false;
    fileReadEpochRef.current += 1;
    fileReadRef.current = false;
    submissionRef.current = false;
    setSubmissionPending(false);
    setReadingImages(false);
    setReadingFiles(false);
    setImages([]);
    setFiles([]);
    setImageError(null);
  }, [knowledgeProjectId]);
  const attachImages = async (files: File[]) => {
    if (!files.length || interactionDisabled || imageReadRef.current) return;
    if (files.length + images.length > MAX_MAIN_CHAT_IMAGES) {
      setImageError(`A message can include at most ${MAX_MAIN_CHAT_IMAGES} images.`);
      return;
    }
    const epoch = imageReadEpochRef.current;
    imageReadRef.current = true;
    setReadingImages(true);
    setImageError(null);
    try {
      const loaded = await Promise.all(files.map(readComposerImage));
      if (imageReadEpochRef.current === epoch) setImages((current) => [...current, ...loaded]);
    } catch (reason) {
      if (imageReadEpochRef.current === epoch) {
        setImageError(reason instanceof Error ? reason.message : "Could not attach the images.");
      }
    } finally {
      if (imageReadEpochRef.current === epoch) {
        imageReadRef.current = false;
        setReadingImages(false);
      }
    }
  };
  const attachTextFiles = async (picked: File[]) => {
    if (!picked.length || interactionDisabled || fileReadRef.current) return;
    if (picked.length + files.length > MAX_MAIN_CHAT_FILES) {
      setImageError(`A message can include at most ${MAX_MAIN_CHAT_FILES} files.`);
      return;
    }
    const epoch = fileReadEpochRef.current;
    fileReadRef.current = true;
    setReadingFiles(true);
    setImageError(null);
    try {
      const loaded = await Promise.all(picked.map(readComposerTextFile));
      if (fileReadEpochRef.current === epoch) setFiles((current) => [...current, ...loaded]);
    } catch (reason) {
      if (fileReadEpochRef.current === epoch) {
        setImageError(reason instanceof Error ? reason.message : "Could not attach the files.");
      }
    } finally {
      if (fileReadEpochRef.current === epoch) {
        fileReadRef.current = false;
        setReadingFiles(false);
      }
    }
  };
  const value = draft === undefined ? localDraft : draft;
  const deepthoughtQuestion = deepthought?.trim() || '';
  const stopActive = busy && Boolean(onStop);
  const sendEnabled = Boolean(value.trim() || files.length || images.length) && !interactionDisabled && !readingImages && !readingFiles;
  const resumeActive = !stopActive && !sendEnabled && !interactionDisabled && Boolean(onResumeQueue);
  const submitState: CalmState = stopActive ? 'running' : sendEnabled || resumeActive ? 'selected' : 'inactive';
  const submitColor = CALM_STATE_COLORS[submitState];
  const composerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const resizeComposer = useCallback(() => {
    const input = inputRef.current;
    if (!input) return;
    const composer = composerRef.current;
    if (composer) composer.toggleAttribute('data-narrow', composer.clientWidth <= 420);
    input.style.height = "0px";
    const maximumHeight = Math.max(40, Math.min(240, window.innerHeight * 0.35));
    const height = Math.min(maximumHeight, Math.max(40, input.scrollHeight));
    input.style.height = `${height}px`;
    input.style.overflowY = input.scrollHeight > height ? "auto" : "hidden";
  }, []);
  useLayoutEffect(resizeComposer, [resizeComposer, value]);
  useEffect(() => {
    const composer = composerRef.current;
    if (!composer) return;
    let previousWidth = composer.clientWidth;
    const observer = typeof ResizeObserver === "function"
      ? new ResizeObserver(() => {
          const width = composer.clientWidth;
          if (width === previousWidth) return;
          previousWidth = width;
          resizeComposer();
        })
      : null;
    observer?.observe(composer);
    window.addEventListener("resize", resizeComposer);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", resizeComposer);
    };
  }, [resizeComposer]);
  const setValue = (next: string) => {
    if (draft === undefined) setLocalDraft(next);
    onDraftChange?.(next);
  };
  const addressMatch = /^@([a-z0-9_-]*)$/i.exec(value);
  const addressPrefix = addressMatch?.[1]?.toLowerCase() ?? null;
  const addressSuggestions = addressPrefix === null
    ? []
    : mentionTargets.filter((agent) => (
      agent.address.toLowerCase() !== 'main'
      && agent.address.toLowerCase().startsWith(addressPrefix)
    ));
  const boundedAddressIndex = addressSuggestions.length > 0
    ? Math.min(selectedAddressIndex, addressSuggestions.length - 1)
    : 0;
  useEffect(() => {
    setSelectedAddressIndex(0);
  }, [addressPrefix]);
  const completeAddress = (index = boundedAddressIndex) => {
    const agent = addressSuggestions[index];
    if (!agent?.address) return;
    setValue(`@${agent.address} `);
    setSelectedAddressIndex(0);
  };
  const messageViewportRef = useRef<HTMLDivElement>(null);
  const virtuosoRef = useRef<VirtuosoHandle>(null);
  const renderableMessages = useMemo(
    () => messages.filter(shouldRenderMessage),
    [messages],
  );

  useEffect(() => {
    const viewport = messageViewportRef.current;
    if (!viewport || typeof ResizeObserver !== "function") return;
    const syncWidth = () => {
      // Pretext needs the actual text lane width. This observes the one
      // continuously-resizable chat viewport; Virtuoso remains the sole row
      // height/scroll measurement owner.
      const nextWidth = Math.max(0, viewport.clientWidth - 40);
      setMessageLaneWidth((current) => current === nextWidth ? current : nextWidth);
    };
    syncWidth();
    const observer = new ResizeObserver(syncWidth);
    observer.observe(viewport);
    return () => observer.disconnect();
  }, []);

  const renderMessage = useCallback((index: number, message: MainProjectChatMessage) => (
    <div
      data-testid="main-chat-message-row"
      style={{
        boxSizing: "border-box",
        width: "100%",
        margin: "0 auto",
        padding: `${index === 0 ? 16 : 7}px 20px ${
          index === renderableMessages.length - 1 ? 18 : 7
        }px`,
      }}
    >
      <MainProjectChatMessageBubble
        colors={colors}
        laneWidth={messageLaneWidth}
        message={message}
        entityMatcher={entityMatcher}
        onEntityFocus={onEntityFocus}
        onEvidenceFocus={onEvidenceFocus}
      />
    </div>
  ), [
    colors,
    messageLaneWidth,
    onEntityFocus,
    onEvidenceFocus,
    renderableMessages.length,
    entityMatcher,
  ]);

  const returnToLatest = useCallback(() => {
    virtuosoRef.current?.scrollToIndex({
      index: "LAST",
      align: "end",
      behavior: "smooth",
    });
  }, []);

  const send = async () => {
    if (!sendEnabled || imageReadRef.current || fileReadRef.current || submissionRef.current) return;
    submissionRef.current = true;
    setSubmissionPending(true);
    try {
      const runInput: MainChatRunInput | undefined = images.length || files.length
        ? {
            ...(images.length ? { images } : {}),
            ...(files.length ? { files } : {}),
          }
        : undefined;
      const submission = runInput ? onSend(value, runInput) : onSend(value);
      const accepted = submission && typeof (submission as Promise<unknown>).then === 'function'
        ? await submission
        : submission;
      if (accepted === false) return;
      setImages([]);
      setFiles([]);
      setImageError(null);
      setValue("");
    } finally {
      submissionRef.current = false;
      setSubmissionPending(false);
    }
  };
  return (
    <div data-testid="main-chat-panel" className="h-full flex flex-col" style={{ gap: 12 }}>
      <style>
        {`
          .main-prose {white-space:normal; overflow-wrap:anywhere; min-width:0}
          .main-prose .chat-identifier {cursor:help;color:inherit;font:inherit}
          .main-prose .chat-key-label {font-family:system-ui,sans-serif;color:#b9c2cb;font-size:.92em}
          .main-prose .chat-key,.main-prose .chat-identifier:focus .chat-key-label {display:none}
          .main-prose .chat-identifier:focus .chat-key {display:inline;overflow-wrap:anywhere;user-select:all}
          .main-prose :is(p,pre,blockquote,ol,ul,[role=heading],.main-table) {margin:.65em 0}
          .main-prose > :first-child {margin-top:0}
          .main-prose > :last-child {margin-bottom:0}
          .main-prose :is(strong,[role=heading]) {font-weight:600}
          .main-prose [role=heading] {font-size:1.04em; line-height:1.35}
          .project-reference > button {display:inline; width:auto; max-width:100%; padding:0; margin:0; border:0; background:none;
            color:#a6dfe8; font:inherit; text-align:inherit; text-decoration:underline dotted; text-underline-offset:3px;
            overflow-wrap:anywhere; cursor:pointer}
          .project-reference > code {margin-inline-start:.4em; font-size:.9em; overflow-wrap:anywhere}
          .main-prose a {color:#a6dfe8;text-decoration:underline;text-underline-offset:2px}
          .main-prose ul {list-style:disc;padding-left:1.25em}
          .main-prose ol {list-style:decimal;padding-left:1.5em}
          .main-prose blockquote {border-left:2px solid #539fad;padding-left:.8em}
          .main-prose pre,.main-table {max-width:100%;overflow-x:auto;scrollbar-width:thin}
          .main-prose pre {white-space:pre}
          .main-table table {border-collapse:collapse;font-size:.94em;width:100%;text-align:left}
          .main-table :is(td,th) {padding:6px 9px;min-width:7em;border-bottom:1px solid #ffffff24;vertical-align:top}
          .main-table th {font-weight:600;background:#76bbc115}
          .main-table td:last-child {min-width:11em}
          .main-chat-scroll [data-testid="main-chat-message-speaker"] { color:#98e6eb; font-weight:600; margin-bottom:4px; }
          .main-chat-scroll {
            scrollbar-gutter: stable;
            scrollbar-width: thin;
            scrollbar-color: #4E4E4E transparent;
          }
          .main-chat-scroll::-webkit-scrollbar { width: 7px; }
          .main-chat-scroll::-webkit-scrollbar-track { background: transparent; }
          .main-chat-scroll::-webkit-scrollbar-thumb {
            background: #4E4E4E;
            border-radius: 999px;
            border: 1px solid rgba(0, 0, 0, 0.25);
          }
          .main-chat-scroll::-webkit-scrollbar-thumb:hover {
            background: #616161;
          }
          .main-chat-composer { scrollbar-width: none; }
          .main-chat-composer::-webkit-scrollbar { display: none; }
          .main-chat-composer::placeholder { color: #9aa0a6; opacity: 0.55; }
          .main-chat-input-row[data-narrow] { flex-wrap: wrap; row-gap: 2px; align-items: center; }
          .main-chat-input-row[data-narrow] > textarea { order: -1; flex: 0 0 100%; }
          .main-chat-input-row[data-narrow] > [data-testid="main-chat-voice"],
          .main-chat-input-row[data-narrow]:not(:has([data-testid="main-chat-voice"])) > button:last-child { margin-left: auto; }
        `}
      </style>
      <div
        ref={messageViewportRef}
        data-testid="main-chat-message-viewport"
        className="flex-1"
        style={{
          position: "relative",
          flex: "1 1 0",
          minHeight: 0,
        }}
      >
        <Virtuoso
          key={knowledgeProjectId}
          ref={virtuosoRef}
          data={renderableMessages}
          data-testid="main-chat-message-list"
          className="main-chat-scroll"
          style={{ height: "100%", width: "100%" }}
          alignToBottom
          initialTopMostItemIndex={{
            index: Math.max(0, renderableMessages.length - 1),
            align: "end",
          }}
          followOutput={followLatestOutput}
          atBottomStateChange={setIsAtBottom}
          computeItemKey={messageItemKey}
          itemContent={renderMessage}
        />
        {!isAtBottom && renderableMessages.length > 0 ? (
          <button
            type="button"
            data-testid="main-chat-return-to-latest"
            aria-label="Return to latest"
            title="Return to latest"
            onClick={returnToLatest}
            style={{
              position: "absolute",
              right: 16,
              bottom: 10,
              zIndex: 3,
              width: 32,
              height: 32,
              display: "grid",
              placeItems: "center",
              borderRadius: "50%",
              border: `1px solid ${colors.border}`,
              background: colors.panel,
              color: colors.text,
              boxShadow: "0 7px 18px rgba(0,0,0,0.28)",
              cursor: "pointer",
            }}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 5v14" />
              <path d="m19 12-7 7-7-7" />
            </svg>
          </button>
        ) : null}
      </div>
      <div className="px-4 pb-4">
        {pendingRequest ? (
          <MainChatRequestPanel
            colors={colors}
            request={pendingRequest}
            onApproval={onApproval}
            onClarify={onClarify}
            onCancel={onRequestCancel}
          />
        ) : null}
        {imageError || error || voiceError || voicePhase === 'requesting' ? (
          <div
            data-testid="main-chat-error"
            role="status"
            style={{
              color: "#FF9B9B",
              fontSize: 12,
              lineHeight: 1.35,
              padding: "0 6px 8px",
              overflowWrap: "anywhere",
            }}
          >
            {safeText(imageError || error || voiceError || 'Waiting for microphone access from this browser.')}
          </div>
        ) : null}
        {files.length ? (
          <div data-testid="main-chat-files" className="main-chat-composer"
            style={{ display: "flex", flexWrap: "wrap", gap: 8, padding: "5px 5px 8px" }}>
            {files.map((file, index) => (
              <span key={`${file.name}:${index}`} style={{
                display: "inline-flex", alignItems: "center", gap: 6, padding: "4px 9px",
                borderRadius: 9, border: `1px solid ${colors.border}`, fontSize: 12, color: colors.text,
              }}>
                <span>{file.name}</span>
                <button type="button" aria-label={`Remove ${file.name}`} disabled={interactionDisabled}
                  onClick={() => { setFiles((current) => current.filter((_, itemIndex) => itemIndex !== index)); setImageError(null); }}
                  style={{ border: 0, background: "transparent", color: colors.text, cursor: "pointer" }}>
                  ×
                </button>
              </span>
            ))}
          </div>
        ) : null}
        {images.length ? (
          <div data-testid="main-chat-images" className="main-chat-composer"
            style={{ display: "flex", flexWrap: "wrap", gap: 8, padding: "5px 5px 8px", maxHeight: 144, overflowY: "auto" }}>
            {images.map((image, index) => (
              <div key={`${image.name}:${index}`} style={{ position: "relative", width: 64, height: 64 }}>
                <img src={image.dataUrl} alt={image.name} style={{ width: "100%", height: "100%", objectFit: "cover", borderRadius: 9 }} />
                <button type="button" aria-label={`Remove ${image.name}`} disabled={interactionDisabled}
                  onClick={() => { setImages((current) => current.filter((_, itemIndex) => itemIndex !== index)); setImageError(null); }}
                  style={{ position: "absolute", top: -5, right: -5, width: 22, height: 22, borderRadius: "50%", background: colors.panel, border: `1px solid ${colors.border}`, color: colors.text }}>
                  ×
                </button>
              </div>
            ))}
          </div>
        ) : null}
        <div
          ref={composerRef}
          className="main-chat-input-row flex items-end gap-2"
          style={{
            position: "relative",
            borderRadius: 15,
            background: "rgba(22,24,28,.68)",
            border: "1px solid rgba(255,255,255,.11)",
            boxShadow: "inset 0 1px 0 rgba(255,255,255,.055)",
            padding: "5px 6px 5px 7px",
          }}
        >
          <UploadAttachment
            knowledgeProjectId={knowledgeProjectId}
            disabled={!knowledgeProjectId}
            imageTypes={COMPOSER_IMAGE_TYPES}
            onImages={(picked) => { void attachImages(picked); }}
            onTextFiles={(picked) => { void attachTextFiles(picked); }}
          />
          {onCaptureChange && <button type="button" aria-label="Automatic Think capture" aria-pressed={captureEnabled ?? 'mixed'}
            disabled={interactionDisabled || busy} title="Change automatic Think capture for this Main conversation"
            onClick={() => onCaptureChange(captureEnabled === false)}>
            {savingCapture ? 'Saving…' : captureEnabled === false ? 'Thinks off' : captureEnabled ? 'Thinks on' : 'Pause Thinks'}
          </button>}
          <textarea
            ref={inputRef}
            rows={1}
            data-testid="main-chat-input"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onPaste={(event) => {
              const pastedImages = Array.from(event.clipboardData.items || [])
                .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
                .map((item) => item.getAsFile())
                .filter((file): file is File => file !== null);
              if (!pastedImages.length) return;
              event.preventDefault();
              void attachImages(pastedImages);
            }}
            disabled={interactionDisabled}
            placeholder={value === '' && deepthoughtQuestion ? deepthoughtQuestion : undefined}
            onKeyDown={(e) => {
              if (e.key === "Tab" && addressSuggestions.length > 0) {
                e.preventDefault();
                completeAddress();
                return;
              }
              if (e.key === "Tab" && !e.shiftKey && value === "" && deepthoughtQuestion) {
                e.preventDefault();
                setValue(deepthoughtQuestion);
                return;
              }
              if (e.key === "ArrowDown" && addressSuggestions.length > 1) {
                e.preventDefault();
                setSelectedAddressIndex((current) => (current + 1) % addressSuggestions.length);
                return;
              }
              if (e.key === "ArrowUp" && addressSuggestions.length > 1) {
                e.preventDefault();
                setSelectedAddressIndex((current) => (
                  (current - 1 + addressSuggestions.length) % addressSuggestions.length
                ));
                return;
              }
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void send();
              }
            }}
            aria-label="Message"
            className="main-chat-composer flex-1"
            style={{
              boxSizing: "border-box",
              minWidth: 0,
              width: "100%",
              minHeight: 40,
              resize: "none",
              overflowX: "hidden",
              whiteSpace: "pre-wrap",
              overflowWrap: "anywhere",
              background: "transparent",
              border: "none",
              outline: "none",
              padding: "10px 7px",
              color: colors.text,
              fontSize: 14,
              lineHeight: 1.25,
            }}
          />
          {addressSuggestions.length > 0 ? (
            <div
              data-testid="main-chat-address-suggestions"
              role="listbox"
              aria-label="Available agents"
              style={{
                position: "absolute",
                left: 48,
                right: 52,
                bottom: "calc(100% + 7px)",
                zIndex: 20,
                padding: 5,
                borderRadius: 11,
                background: "rgba(20,22,26,0.98)",
                border: `1px solid ${colors.border}`,
                boxShadow: "0 12px 32px rgba(0,0,0,0.42)",
              }}
            >
              {addressSuggestions.map((agent, index) => (
                <button
                  key={agent.profile}
                  type="button"
                  role="option"
                  aria-selected={index === boundedAddressIndex}
                  data-testid={`main-chat-address-${agent.address}`}
                  onMouseDown={(event) => {
                    event.preventDefault();
                    completeAddress(index);
                  }}
                  style={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                    padding: "8px 10px",
                    border: 0,
                    borderRadius: 8,
                    background: index === boundedAddressIndex
                      ? "rgba(79,162,173,0.18)" : "transparent",
                    color: colors.text,
                    cursor: "pointer",
                    textAlign: "left",
                  }}
                >
                  <span style={{ fontWeight: 700 }}>@{agent.address}</span>
                  <span style={{ color: colors.neutral, fontSize: 11 }}>{agent.title}</span>
                </button>
              ))}
            </div>
          ) : null}
          {onVoiceStart && onVoiceStop ? (
            <button
              type="button"
              data-testid="main-chat-voice"
              aria-label={voicePhase === "idle" || voicePhase === "error"
                ? "Start voice"
                : voicePhase === "listening"
                  ? "Stop and transcribe voice"
                  : "Stop voice"}
              title={voicePhase === "idle" || voicePhase === "error"
                ? "Start voice"
                : voicePhase === "requesting"
                  ? "Waiting for browser microphone access"
                : voicePhase === "listening"
                  ? "Listening"
                  : voicePhase === "processing"
                    ? "Processing voice"
                    : "Speaking"}
              onClick={() => {
                if (voicePhase !== "idle" && voicePhase !== "error") { onVoiceStop(); return; }
                const voiceDraft = value;
                const voiceImages = images;
                const voiceFiles = files;
                const epoch = imageReadEpochRef.current;
                void Promise.resolve(onVoiceStart(voiceDraft, { images: voiceImages, ...(voiceFiles.length ? { files: voiceFiles } : {}) })).then((accepted) => {
                  if (accepted !== true || epoch !== imageReadEpochRef.current) return;
                  if (inputRef.current?.value === voiceDraft) setValue("");
                  setImages((current) => current === voiceImages ? [] : current);
                  setFiles((current) => current === voiceFiles ? [] : current);
                });
              }}
              disabled={interactionDisabled || ((voicePhase === "idle" || voicePhase === "error") && (readingImages || readingFiles))}
              className="rounded-full flex items-center justify-center"
              style={{
                width: 34,
                height: 34,
                flex: "0 0 auto",
                border: voicePhase === "listening"
                  ? "1px solid rgba(255,130,130,0.72)"
                  : `1px solid ${colors.border}`,
                background: voicePhase === "idle"
                  ? "transparent"
                  : voicePhase === "error"
                    ? "rgba(255,105,105,0.10)"
                    : "rgba(79,162,173,0.14)",
                color: voicePhase === "listening" ? "#FF9B9B" : colors.text,
                cursor: interactionDisabled ? "not-allowed" : "pointer",
                opacity: interactionDisabled ? 0.45 : 1,
                boxShadow: voicePhase === "listening"
                  ? "0 0 0 4px rgba(255,130,130,0.08)"
                  : "none",
              }}
            >
              <svg
                width="17"
                height="17"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.9"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <rect x="9" y="3" width="6" height="11" rx="3" />
                <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0" />
                <path d="M12 18v3" />
                <path d="M9 21h6" />
              </svg>
            </button>
          ) : null}
          <button
            type="button"
            data-testid={stopActive ? "main-chat-stop" : "main-chat-submit"}
            data-state={submitState}
            onPointerDown={(event) => event.stopPropagation()}
            onClick={(event) => {
              event.stopPropagation();
              if (stopActive) {
                onStop?.();
                return;
              }
              if (resumeActive) {
                onResumeQueue?.();
                return;
              }
              void send();
            }}
            disabled={!stopActive && !sendEnabled && !resumeActive}
            aria-label={stopActive ? "Stop" : resumeActive ? "Resume queue" : "Send"}
            title={resumeActive ? "Resume queue" : undefined}
            className="rounded-full flex items-center justify-center"
            style={{
              width: 40,
              height: 40,
              background: stopActive ? submitColor : "rgba(20,24,28,.52)",
              border: `1px solid ${submitColor}`,
              boxShadow: stopActive
                ? "0 8px 18px rgba(0,0,0,0.18), inset 0 1px 0 rgba(255,255,255,0.14)"
                : "inset 0 1px 0 rgba(255,255,255,0.10)",
              cursor: stopActive || sendEnabled || resumeActive ? "pointer" : "not-allowed",
              opacity: submitState === "inactive" ? 0.72 : 1,
            }}
          >
            {stopActive ? (
              <span
                aria-hidden="true"
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: 1.5,
                  background: "#FFFFFF",
                }}
              />
            ) : resumeActive ? (
              <span aria-hidden="true" style={{ width: 0, height: 0, borderTop: '6px solid transparent',
                borderBottom: '6px solid transparent', borderLeft: `9px solid ${submitColor}` }} />
            ) : (
              <svg
                width="19"
                height="19"
                viewBox="0 0 24 24"
                fill="none"
                stroke={submitColor}
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M12 19V5" />
                <path d="M5 12l7-7 7 7" />
              </svg>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
