/**
 * Entity: Main Chat
 * Relationship: Projects conversational Hermes rows and their native image references.
 */

const BATCHED_USER_LABEL = '[User message]\n';
const BATCHED_INTERNAL_LABEL = '[Internal notification, not user input]\n';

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

export type HermesDisplayProjection = {
  role: string;
  text: string;
  images?: { name: string; path?: string; dataUrl?: string }[];
};

/**
 * The conversational admission boundary for persisted rows and pending human inputs.
 */
export function projectHermesDisplayRow(row: {
  role: string;
  text?: string | null;
  content?: unknown;
  display_kind?: string | null;
  display_metadata?: unknown;
}): HermesDisplayProjection | null {
  const metadata = hermesDisplayMetadata(row.display_metadata);
  if (row.role !== 'user' && row.role !== 'assistant') return null;
  if (metadata.model_only === true || isHermesBotDelivery(metadata)) return null;
  const kind = typeof row.display_kind === 'string' ? row.display_kind.trim() : '';
  const rawContent = typeof row.text === 'string' ? row.text
    : typeof row.content === 'string' ? row.content : '';
  const hasSubmission = typeof metadata.submission_id === 'string' && metadata.submission_id !== '';
  // Only a native mixed admission has a viewer submission list and the gateway's
  // batch envelope. Decode that framing without classifying ordinary chat text.
  const content = row.role === 'user' && hasSubmission && Array.isArray(metadata.submission_ids)
    ? hermesVisibleUserText(rawContent) : rawContent;
  const humanBatch = content !== rawContent;
  if (kind === 'hidden' || (!humanBatch && (kind || metadata.notification_category || metadata.error_surface))) return null;
  if (row.role === 'user' && (metadata.gateway_input_owner || metadata.notification_origin)
    && !hasSubmission) return null;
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
  return {
    role: row.role,
    text: images.length ? caption.replace(/^\[screenshot\]\r?(?:\n|$)/gm, '').trimEnd() : content,
    ...(images.length ? { images } : {}),
  };
}
