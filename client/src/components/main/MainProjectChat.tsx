/**
 * Entity: Main Chat
 * Relationship: Keeps Main and direct replies in the conversation and exposes original worker messages by agent, originating turn and mission above the composer.
 * Entity: Trading Workbench
 * Relationship: Renders assistant-authored analytical view links against the current Project's existing workspace routes.
 * Entity: Agent Messaging
 * Relationship: This file offers @Card completion only from Main's server-supplied authorized roster without rewriting submitted text or replies.
 * Entity: Main Attachments
 * Relationship: Validates image type, filename, size, and count, then sends unchanged user text and image records through the Hermes conversation callback while allowing new drafts during active work.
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
import { ProfessionalGlyph } from '../../features/agentbuilder/core/AgentBuilderRail';
import type { ProfessionalIcon } from '../../features/agentbuilder/rail/railVisibility';
import type { HermesChatMessage } from '../../features/hermes/useHermesMainChat';

import UploadAttachment from "../knowledge/UploadAttachment";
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

type DirectChatTarget = {
  cardId: string;
  title: string;
  address: string;
  icon?: ProfessionalIcon;
  profile?: string;
};

type MainChatRunInput = {
  images?: ComposerImage[];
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

function safeText(value: unknown): string {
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

const replyAgent = (row: MainProjectChatMessage) => row.deliveryProfile || row.speaker || 'Agent';
const replyTurn = (row: MainProjectChatMessage) => row.worker?.turn?.id || 'unassigned';
const replyMission = (row: MainProjectChatMessage) => row.worker?.mission || 'unassigned';

function shouldRenderMessage(message: MainProjectChatMessage): boolean {
  return Boolean(safeText(message.text).trim());
}

type ComposerImage = { name: string; mediaType: string; dataUrl: string; kind: "user-upload" };
const COMPOSER_IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];
const MAX_COMPOSER_IMAGE_BYTES = 2 * 1024 * 1024;
const MESSAGE_LANE_MAX_WIDTH = 760;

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
): ReactNode[] {
  const segments = (role === 'assistant' || role === 'user')
    ? entityMatcher?.segmentMessage(role, text) || [{ text }]
    : [{ text }];
  return segments.map((segment, index) => segment.target && onEntityFocus ? (
    <button
      key={`${keyPrefix}:entity:${index}`}
      type="button"
      aria-label={`Open ${segment.text} in graph`}
      onClick={() => onEntityFocus(segment.target!)}
      style={CANONICAL_ENTITY_LINK_STYLE}
    >
      {segment.text}
    </button>
  ) : <Fragment key={`${keyPrefix}:text:${index}`}>{segment.text}</Fragment>);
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
function renderChatMarkdown(
  text: string,
  role: MainProjectChatMessage["role"],
  entityMatcher: CanonicalEntityMatcher | null | undefined,
  onEntityFocus: ((target: CanonicalEntityFocusTarget) => void) | undefined,
): ReactNode {
  function render(tokens: Token[], prefix: string, inLink = false): ReactNode[] {
    return tokens.map((token, i) => {
      const key = prefix + ':' + i;
      const nested = 'tokens' in token ? token.tokens : undefined;
      const children = () => render(nested ?? [], key, inLink);
      const plain = (value: string) => inLink ? value
        : linkedChatText(value, role, entityMatcher, onEntityFocus, key);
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
          const ref = !inLink && role === 'assistant' ? entityMatcher?.segmentMessage(role, token.text) : null;
          return ref?.length === 1 && ref[0].target && ref[0].text !== token.text
            ? <Fragment key={key}>{plain(token.text)}</Fragment> : <code key={key}>{token.text}</code>;
        }
        case 'link': {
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
          return <div className="main-table" role="region" aria-label="Message table" tabIndex={0} key={key}>
            <table><thead><tr>{table.header.map((cell, j) =>
              <th scope="col" key={j}>{render(cell.tokens, key + 'h' + j)}</th>)}</tr></thead>
              <tbody>{table.rows.map((row, n) => <tr key={n}>{row.map((cell, j) =>
                <td key={j} style={{ textAlign: cell.align || undefined }}>{render(cell.tokens, key + n + ':' + j)}</td>)}</tr>)}</tbody>
            </table>
          </div>;
        }
        case 'text': return <Fragment key={key}>{nested ? children() : plain(token.text)}</Fragment>;
        case 'escape': return token.text;
        default: return token.raw;
      }
    });
  }
  return <div className="main-prose">{render(marked.lexer(text, { gfm: true, breaks: true }), 'body')}</div>;
}

function MainProjectChatMessageBubble({
  colors,
  laneWidth,
  message,
  entityMatcher,
  onEntityFocus,
  onEvidenceFocus,
  icon,
}: {
  icon?: ProfessionalIcon;
  colors: MainProjectChatColors;
  laneWidth: number | null;
  message: MainProjectChatMessage;
  entityMatcher?: CanonicalEntityMatcher | null;
  onEntityFocus?: (target: CanonicalEntityFocusTarget) => void;
  onEvidenceFocus?: (episodeId: string) => void;
}) {
  const text = safeText(message.text);
  const [expanded,setExpanded]=useState(false);
  const savedReply = Boolean(message.deliveryId || message.worker);
  const isUser = message.role === "user";
  const horizontalPadding = isUser ? 30 : 32;
  const maximumBubbleWidth = laneWidth == null
    ? null
    : Math.max(
        horizontalPadding + 1,
        Math.min(isUser ? 560 : 640, laneWidth * (isUser ? 0.82 : 0.92)),
      );
  const measurementEnabled = laneWidth != null;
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
          maxWidth: isUser ? "min(82%, 560px)" : "min(92%, 640px)",
          width: measuredBubbleWidth == null ? "fit-content" : measuredBubbleWidth,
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
          {savedReply && (message.worker?.turn || message.worker?.mission) && (
            <div className="main-reply-origin" title={message.worker.turn?.label}>
              {[message.worker.turn?.label, message.worker.mission].filter(Boolean).join(' · ')}
            </div>
          )}
          {savedReply ? (
            <button type="button" aria-expanded={expanded} className="main-agent-reply" onClick={()=>setExpanded(open=>!open)}>
              <span style={{display:'inline-flex', alignItems:'center', gap:6}}>{icon && <ProfessionalGlyph icon={icon} size={15}/>}@{message.speaker}</span>
              <span>{expanded ? 'Hide reply' : 'Read reply'}</span>
              <svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" style={{transform:expanded?'rotate(180deg)':undefined}}>
                <path d="m3 6 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
              </svg>
            </button>
          ) : !isUser && message.speaker && message.speaker.toLowerCase() !== 'main' ? (
            <div data-testid="main-chat-message-speaker">@{message.speaker}</div>
          ) : null}
          {isUser ? text : savedReply && !expanded ? null
            : renderChatMarkdown(text, message.role, entityMatcher, onEntityFocus)}
          {!isUser && (!savedReply || expanded) && message.linkedEvidenceIds?.length && onEvidenceFocus ? (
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

export default function MainProjectChat({
  messages,
  captureEnabled, onCaptureChange, savingCapture,
  directChatTargets = [],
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
  directChatTargets?: DirectChatTarget[];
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
  const [imageError, setImageError] = useState<string | null>(null);
  const [readingImages, setReadingImages] = useState(false);
  const [submissionPending, setSubmissionPending] = useState(false);
  const imageInputRef = useRef<HTMLInputElement>(null);
  const imageReadRef = useRef(false);
  const imageReadEpochRef = useRef(0);
  const submissionRef = useRef(false);
  const interactionDisabled = Boolean(historyLoading || submissionPending || savingCapture);
  useEffect(() => {
    imageReadEpochRef.current += 1;
    imageReadRef.current = false;
    submissionRef.current = false;
    setSubmissionPending(false);
    setReadingImages(false);
    setImages([]);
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
  const value = draft === undefined ? localDraft : draft;
  const stopActive = busy && !value.trim() && images.length === 0 && Boolean(onStop);
  const composerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const resizeComposer = useCallback(() => {
    const input = inputRef.current;
    if (!input) return;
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
    : directChatTargets.filter((agent) => (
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
  const [agentRepliesOnly, setAgentRepliesOnly] = useState(false);
  const [byAgent, setByAgent] = useState('');
  const [byTurn, setByTurn] = useState('');
  const [byMission, setByMission] = useState('');
  const [readReplies, setReadReplies] = useState<Set<string>>(() => new Set());
  useEffect(() => {
    setAgentRepliesOnly(false);
    setByAgent('');
    setByTurn('');
    setByMission('');
    setReadReplies(new Set());
  }, [knowledgeProjectId]);

  const { conversation, replies } = useMemo(() => {
    const conversation: MainProjectChatMessage[] = [];
    const replies: MainProjectChatMessage[] = [];
    const seen = new Set<string>();
    for (const row of messages) {
      if (!shouldRenderMessage(row)) continue;
      // Direct Bot Mode answers can share a speaker with a worker. Only
      // transport attribution belongs here, never a name or a prose match.
      if (!row.worker && !row.deliveryId) {
        conversation.push(row);
        continue;
      }
      const id = row.worker?.id ?? row.deliveryId;
      if (id && seen.has(id)) continue;
      if (id) seen.add(id);
      replies.push(row);
    }
    return { conversation, replies };
  }, [messages]);
  const showReplies = agentRepliesOnly && replies.length > 0;
  const fresh = replies.flatMap(({ worker }) => worker?.fresh && worker.id && !readReplies.has(worker.id) ? [worker.id] : []);
  const speakers = new Map(replies.map(row => [replyAgent(row), row.speaker || 'Agent']));
  const turns = new Map(replies.map(row => [replyTurn(row), row.worker?.turn?.label || 'No recorded turn']));
  const missions = new Map(replies.map(row => [replyMission(row), row.worker?.mission || 'No recorded mission']));
  const agent = speakers.has(byAgent) ? byAgent : '';
  const turn = turns.has(byTurn) ? byTurn : '';
  const mission = missions.has(byMission) ? byMission : '';
  const renderableMessages = !showReplies ? conversation : replies.filter(row =>
    (!agent || agent === replyAgent(row)) && (!turn || turn === replyTurn(row)) && (!mission || mission === replyMission(row)));

  useEffect(() => {
    const viewport = messageViewportRef.current;
    if (!viewport || typeof ResizeObserver !== "function") return;
    const syncWidth = () => {
      // Pretext needs the actual text lane width. This observes the one
      // continuously-resizable chat viewport; Virtuoso remains the sole row
      // height/scroll measurement owner.
      const nextWidth = Math.max(
        0,
        Math.min(MESSAGE_LANE_MAX_WIDTH, viewport.clientWidth - 40),
      );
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
        maxWidth: MESSAGE_LANE_MAX_WIDTH + 40,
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
        icon={directChatTargets.find(agent=>message.deliveryProfile
          ? agent.profile===message.deliveryProfile : agent.title===message.speaker)?.icon}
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
    directChatTargets,
  ]);

  const returnToLatest = useCallback(() => {
    virtuosoRef.current?.scrollToIndex({
      index: "LAST",
      align: "end",
      behavior: "smooth",
    });
  }, []);

  const send = async () => {
    if (!value.trim() || interactionDisabled || imageReadRef.current || submissionRef.current) return;
    submissionRef.current = true;
    setSubmissionPending(true);
    try {
      const submission = images.length ? onSend(value, { images }) : onSend(value);
      const accepted = submission && typeof (submission as Promise<unknown>).then === 'function'
        ? await submission
        : submission;
      if (accepted === false) return;
      setAgentRepliesOnly(false);
      setImages([]);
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
          .main-prose :is(p,pre,blockquote,ol,ul,[role=heading],.main-table) {margin:.65em 0}
          .main-prose > :first-child {margin-top:0}
          .main-prose > :last-child {margin-bottom:0}
          .main-prose :is(strong,[role=heading]) {font-weight:600}
          .main-prose [role=heading] {font-size:1.1em}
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
          .main-agent-reply { display:flex; align-items:center; gap:7px; padding:0; width:100%; cursor:pointer; border:0; background:none; color:#c4eff4; text-align:left; font-size:13px; font-weight:600; }
          .main-agent-reply span:nth-child(2) { margin-left:auto; white-space:nowrap; color:#a5cbd6; font-size:11px; font-weight:400; }
          .main-agent-reply[aria-expanded="true"] { margin-bottom:10px; }
          .main-reply-origin { color:#b4c7cc; font-size:11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; margin-bottom:4px; }
          .main-reply-filters { display:flex; gap:5px; margin-bottom:6px; }
          .main-reply-filters select { min-width:0; flex:1; background:#212c32; color:#d8e7eb; font-size:11.5px; border-radius:5px; padding:4px 2px; }
          .main-agent-reply:hover { color:white; }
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
          key={showReplies ? JSON.stringify([agent, turn, mission]) : 'conversation'}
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
          followOutput={showReplies ? false : followLatestOutput}
          atBottomStateChange={setIsAtBottom}
          computeItemKey={(index,row) => row.worker?.id ?? row.deliveryId ??
            (row.directId ? row.role + '-' + row.directId : row.rowId != null ? 'row-' + row.rowId : index)}
          itemContent={renderMessage}
        />
        {showReplies && !renderableMessages.length && (
          <p role="status" style={{position:'absolute',top:16,left:20,fontSize:12,color:'#c2d3d9'}}>No replies match these filters.</p>
        )}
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
        {showReplies && <div className="main-reply-filters">
          <select value={agent} aria-label="Filter replies by agent" onChange={event => setByAgent(event.target.value)}>
            <option value="">All agents</option>
            {[...speakers].map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
          <select value={turn} aria-label="Filter replies by conversation" onChange={event => setByTurn(event.target.value)}>
            <option value="">All conversations</option>
            {[...turns].reverse().map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
          <select value={mission} aria-label="Filter replies by mission" onChange={event => setByMission(event.target.value)}>
            <option value="">All missions</option>
            {[...missions].map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </div>}
        {replies.length>0 && <button type="button" aria-pressed={showReplies}
          onClick={() => {
            if (fresh.length) setReadReplies(new Set(replies.flatMap(({worker}) => worker?.fresh && worker.id ? [worker.id] : [])));
            setAgentRepliesOnly(!showReplies);
          }}
          style={{display:'flex',alignItems:'center',gap:7,background:'none',border:0,color:'#a6dfe8',
            padding:'2px 6px 9px',cursor:'pointer',fontSize:12}}>
          <svg aria-hidden="true" width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5">
            <path d={showReplies?'M16 10H4m6-6-6 6 6 6':'M3 3h14v10H9l-5 4v-4H3zM6 7h8m-8 3h5'} strokeLinejoin="round" strokeLinecap="round"/>
          </svg>
          {showReplies ? 'Back to conversation' :
            'Agent replies · ' + (fresh.length ? fresh.length + ' new · ' : '') + replies.length + ' saved'}
        </button>}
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
          className="flex items-end gap-2"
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
          />
          {onCaptureChange && <button type="button" aria-label="Automatic Think capture" aria-pressed={captureEnabled ?? 'mixed'}
            disabled={interactionDisabled || busy} title="Change automatic Think capture for this Main conversation"
            onClick={() => onCaptureChange(captureEnabled === false)}>
            {savingCapture ? 'Saving…' : captureEnabled === false ? 'Thinks off' : captureEnabled ? 'Thinks on' : 'Pause Thinks'}
          </button>}
          <input ref={imageInputRef} type="file" multiple accept={COMPOSER_IMAGE_TYPES.join(",")}
            aria-label="Image files" style={{ display: "none" }}
            onChange={(event) => {
              const files = Array.from(event.target.files || []);
              event.target.value = "";
              void attachImages(files);
            }} />
          <button type="button" aria-label="Attach images" title="Attach images"
            disabled={interactionDisabled || readingImages}
            onClick={() => imageInputRef.current?.click()}
            style={{ width: 30, height: 40, flex: "0 0 auto", border: 0, background: "transparent", color: colors.text, opacity: readingImages ? 0.5 : 1 }}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <rect x="3" y="3" width="18" height="18" rx="3" />
              <circle cx="8" cy="8" r="1.5" />
              <path d="m3 16 5-5 4 4 4-5 5 6" />
            </svg>
          </button>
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
            onKeyDown={(e) => {
              if (e.key === "Tab" && addressSuggestions.length > 0) {
                e.preventDefault();
                completeAddress();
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
                  key={agent.cardId}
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
                const epoch = imageReadEpochRef.current;
                void Promise.resolve(onVoiceStart(voiceDraft, { images: voiceImages })).then((accepted) => {
                  if (accepted !== true || epoch !== imageReadEpochRef.current) return;
                  if (inputRef.current?.value === voiceDraft) setValue("");
                  setImages((current) => current === voiceImages ? [] : current);
                });
              }}
              disabled={interactionDisabled}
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
            onPointerDown={(event) => event.stopPropagation()}
            onClick={(event) => {
              event.stopPropagation();
              if (stopActive) {
                onStop?.();
                return;
              }
              void send();
            }}
            disabled={stopActive ? false : interactionDisabled || readingImages}
            aria-label={stopActive ? "Stop" : "Send"}
            className="rounded-full flex items-center justify-center"
            style={{
              width: 40,
              height: 40,
              background: stopActive
                ? colors.primary
                : interactionDisabled
                  ? colors.neutral
                  : colors.primary,
              border: "1px solid rgba(79,162,173,0.36)",
              boxShadow: "0 8px 18px rgba(79,162,173,0.10), inset 0 1px 0 rgba(255,255,255,0.14)",
              cursor: stopActive
                ? "pointer"
                : interactionDisabled
                  ? "not-allowed"
                  : "pointer",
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
            ) : (
              <svg
                width="19"
                height="19"
                viewBox="0 0 24 24"
                fill="none"
                stroke="#FFFFFF"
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
