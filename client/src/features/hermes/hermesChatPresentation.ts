/**
 * Entity: Main Chat
 * Relationship: Admits native human and Main reply rows and projects their image attachments.
 */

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

export type HermesDisplayProjection = {
  role: 'user' | 'assistant';
  text: string;
  images?: { name: string; path?: string; dataUrl?: string }[];
};

export function projectHermesDisplayRow(row: {
  role: string;
  text?: string | null;
  content?: unknown;
  display_kind?: string | null;
  display_metadata?: unknown;
}): HermesDisplayProjection | null {
  if (row.role !== 'user' && row.role !== 'assistant') return null;
  const metadata = hermesDisplayMetadata(row.display_metadata);
  if (metadata.model_only === true || metadata.notification_category || isHermesBotDelivery(metadata)) return null;
  if (row.display_kind && row.display_kind !== 'skill_invocation' && row.display_kind !== 'steer') return null;
  // Canonical human admissions carry a submission ID. A gateway-owned input
  // without that identity is a synthetic wake, even if its display kind is absent.
  if (row.role === 'user' && metadata.gateway_input_owner && !metadata.submission_id
    && !Array.isArray(metadata.submission_ids)) return null;
  const content = typeof row.text === 'string' ? row.text
    : typeof row.content === 'string' ? row.content : '';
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
