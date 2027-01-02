/**
 * Entity: Main Chat
 * Relationship: Projects Hermes display rows, including native image references, hidden rows, and attributed machine notices.
 */

// Kept in the same order and shape as Hermes Desktop's chat-message hydration.
export const HERMES_MACHINE_NOTICE_DISPLAY_KINDS = new Set<string>([
  'model_switch',
  'async_delegation_complete',
  'process_complete',
  'auto_continue',
  'personality_switch',
  'failed_turn',
  'content_refused',
  'plugin_card',
  'internal_notification',
]);

// Hermes Desktop user-message.tsx: an agent delivery arrives on the user role
// but is a compact attributed timeline notice, not the human speaking.
export const HERMES_AGENT_MESSAGE_RE =
  /^(?:Message from (?:🤖\s*)?([^:\n(]{1,64}?)(?:\s*\(@([a-z0-9][a-z0-9_-]{0,63})(?:@[a-zA-Z0-9][a-zA-Z0-9_-]{0,63})?\))?:\s*|\[Message from agent '([^']{1,64})'\]\s*)([\s\S]*)$/u;

// Hermes Desktop content.ts / user-message.tsx.
export const HERMES_PROCESS_NOTIFICATION_RE = /^\[IMPORTANT: Background process [\s\S]*\]$/;

// Hermes Desktop hydration.ts.
const LEGACY_HEARTBEAT_ROW_RE = /^\[Background process \S+ heartbeat #\d+ /;
const BATCHED_USER_LABEL = '[User message]\n';
const BATCHED_INTERNAL_LABEL = '[Internal notification, not user input]\n';

export type HermesAgentMessage = {
  sender: string;
  handle: string;
  body: string;
};

export type HermesProcessNotification = {
  headline: string;
  detail: string;
};

export function parseHermesAgentMessage(value: string): HermesAgentMessage | null {
  const match = HERMES_AGENT_MESSAGE_RE.exec(value.trim());
  if (!match) return null;
  const sender = (match[1] || match[3] || 'agent').trim();
  const handle = (match[2] || match[3] || sender).trim();
  return { sender, handle, body: (match[4] || '').trim() };
}

export function parseHermesProcessNotification(value: string): HermesProcessNotification | null {
  const trimmed = value.trim();
  if (!HERMES_PROCESS_NOTIFICATION_RE.test(trimmed)) return null;
  const body = trimmed.replace(/^\[IMPORTANT:\s*/, '').replace(/\]$/, '');
  const newline = body.indexOf('\n');
  return {
    headline: (newline === -1 ? body : body.slice(0, newline)).trim(),
    detail: newline === -1 ? '' : body.slice(newline + 1).trim(),
  };
}

export function hermesDisplayMetadata(value: unknown): Record<string, unknown> {
  if (typeof value === 'string') {
    try {
      const parsed = JSON.parse(value);
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
        ? parsed as Record<string, unknown> : {};
    } catch {
      return {};
    }
  }
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : {};
}

export function isHermesBotDelivery(metadata: Record<string, unknown>): boolean {
  const author = hermesDisplayMetadata(metadata.turn_author);
  return author.is_bot === true || (typeof author.id === 'string' && author.id.startsWith('bot:'));
}

// Hermes' gateway batches a queued prompt with automation notices when the
// session is busy. Its mixed batch uses these exact labels. They belong to the
// model request, not to the person's bubble.
export function hermesVisibleUserText(content: string): string {
  if (!content.includes(BATCHED_USER_LABEL) || !content.includes(BATCHED_INTERNAL_LABEL)) return content;
  const blocks = content.split(/\n\n(?=\[User message\]\n|\[Internal notification, not user input\]\n)/);
  if (blocks.length < 2
      || !blocks.some(block => block.startsWith(BATCHED_USER_LABEL))
      || !blocks.some(block => block.startsWith(BATCHED_INTERNAL_LABEL))) return content;
  return blocks
    .filter(block => block.startsWith(BATCHED_USER_LABEL))
    .map(block => block.slice(BATCHED_USER_LABEL.length))
    .join('\n\n');
}

function timelineDisplayText(metadata: Record<string, unknown>): string | undefined {
  const value = metadata.display_text;
  return typeof value === 'string' && value.trim() ? value : undefined;
}

function timelineTaskCount(metadata: Record<string, unknown>): number | undefined {
  const count = metadata.task_count;
  return typeof count === 'number' ? count : undefined;
}

export function hermesTimelineDisplayText(
  displayKind: string,
  content: string,
  metadata: Record<string, unknown>,
): string {
  if (displayKind === 'internal_notification') {
    return timelineDisplayText(metadata) ?? content;
  }
  if (displayKind === 'model_switch') return 'model changed';
  if (displayKind === 'auto_continue') return 'resumed interrupted turn';
  if (displayKind === 'personality_switch') return 'personality changed';
  if (displayKind === 'async_delegation_complete') {
    const count = timelineTaskCount(metadata);
    return timelineDisplayText(metadata)
      ?? (count === undefined ? 'background agent work finished'
        : `${count} background agent${count === 1 ? '' : 's'} finished`);
  }
  if (displayKind === 'process_complete') {
    return timelineDisplayText(metadata) ?? 'background process finished';
  }
  if (displayKind === 'plugin_card') {
    return timelineDisplayText(metadata) ?? content;
  }
  return content;
}

// Hermes Desktop's asyncResultBody: only producer-owned boundaries become the
// collapsed report; a model's task preamble is never parsed.
export function hermesAsyncResultBody(content: string): string | undefined {
  let bodies = [content];
  if (content.startsWith('[IMPORTANT: ')) {
    bodies = content
      .split(/\n\n(?=\[IMPORTANT: )/)
      .map(block => block.replace(/^\[IMPORTANT:\s*/, '').replace(/\]$/, ''))
      .filter(block => !/^\d+ background processes completed\./.test(block));
  } else if (content.startsWith('[ASYNC DELEGATION')) {
    if (content.startsWith('[ASYNC DELEGATION BATCH COMPLETE')) {
      bodies = content.split(/^--- [✓✗⚠] TASK \d+\/\d+(?:: [\s\S]*?)? {2}\(status=[^\n]*\) ---\r?\n/gm).slice(1);
    } else {
      const result = content.match(/^--- (?:RESULT|ERROR) ---\r?\n/m);
      bodies = result ? [content.slice(result.index! + result[0].length)] : [];
    }
  }
  return bodies
    .map(body => {
      const output = body.startsWith('Cron job ')
        ? body.match(/^--- JOB OUTPUT ---\r?\n/m) : null;
      const result = output ? body.slice(output.index! + output[0].length) : body;
      return result.replace(/\nFull live transcript \(complete tool\/assistant trace\): [^\n]*\n*$/, '').trim();
    })
    .filter(Boolean)
    .join('\n\n') || undefined;
}

export type HermesDisplayProjection = {
  role: string;
  text: string;
  images?: { name: string; path?: string; dataUrl?: string }[];
  displayKind?: string;
  asyncResult?: string;
};

/**
 * The display adapter for persisted and in-flight Hermes rows. It owns no
 * semantics beyond the rules the Hermes Desktop renderer applies.
 */
export function projectHermesDisplayRow(row: {
  role: string;
  text?: string | null;
  content?: unknown;
  display_kind?: string | null;
  display_metadata?: unknown;
}): HermesDisplayProjection | null {
  const metadata = hermesDisplayMetadata(row.display_metadata);
  if (metadata.model_only === true || metadata.notification_category) return null;
  // Gateway-owned automation wakes are not human messages. Keep them out of
  // the ordinary transcript; their own activity surfaces retain the record.
  if (row.role === 'user' && metadata.gateway_input_owner && !metadata.submission_id
    && !Array.isArray(metadata.submission_ids)) return null;
  const displayKind = typeof row.display_kind === 'string' ? row.display_kind.trim().toLowerCase() : '';
  if (displayKind === 'hidden') return null;
  const rawContent = typeof row.text === 'string' ? row.text
    : typeof row.content === 'string' ? row.content : '';
  const content = row.role === 'user' ? hermesVisibleUserText(rawContent) : rawContent;
  // Hermes batches a person's prompt with automation notices in one row when the
  // session is busy. The row keeps the prompt's submission id, so a machine-notice
  // display kind on that row must never turn the person's own words into a system
  // notice (which would then replace their message in the transcript).
  const humanBatch = row.role === 'user' && content !== rawContent;
  if (row.role === 'user' && LEGACY_HEARTBEAT_ROW_RE.test(content.trim())) return null;
  const images: NonNullable<HermesDisplayProjection['images']> = [];
  // Hermes emits a full directive line, with optional quotes around a path containing spaces.
  const caption = row.role === 'user' ? content.replace(
    /^@image:(?:`([^`\r\n]+)`|"([^"\r\n]+)"|'([^'\r\n]+)'|([^\s`"']+))[ \t]*\r?$(?:\n)?/gm,
    (_line, backtick, doubleQuote, singleQuote, bare) => {
      const path = backtick ?? doubleQuote ?? singleQuote ?? bare;
      images.push({ path, name: path.split(/[\\/]/).at(-1) || 'Image attachment' });
      return '';
    },
  ) : content;
  if (!content.trim() && !images.length) return null;
  const machineNotice = HERMES_MACHINE_NOTICE_DISPLAY_KINDS.has(displayKind) && !humanBatch;
  if (!machineNotice && row.role !== 'user' && row.role !== 'assistant' && row.role !== 'system') {
    return null;
  }
  const text = machineNotice ? hermesTimelineDisplayText(displayKind, content, metadata)
    : images.length ? caption.replace(/^\[screenshot\]\r?(?:\n|$)/gm, '').trimEnd() : content;
  const asyncResult = !machineNotice ? undefined
    : displayKind === 'process_complete' || displayKind === 'async_delegation_complete'
      ? hermesAsyncResultBody(content)
      : displayKind === 'internal_notification' && timelineDisplayText(metadata) !== undefined
        ? content.trim() || undefined
        : undefined;
  return {
    role: machineNotice ? 'system' : row.role,
    text,
    ...(images.length ? { images } : {}),
    ...(machineNotice && displayKind ? { displayKind } : {}),
    ...(asyncResult ? { asyncResult } : {}),
  };
}
