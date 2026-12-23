/**
 * Entity: Agent Messaging
 * Relationship: Resolves @agent names against the Project's current Bot roster and composes Hermes Desktop's agent-only mention note for api_text.
 */

export type HermesMentionTarget = {
  address: string;
  title: string;
  profile: string;
};

const MENTION_NOTE_LEAD = '[@mentions resolved from the Bot Mode roster';
const MENTION_RE = /(^|\s)@([a-z0-9][a-z0-9_-]*)/gi;
const RESERVED_MENTIONS = new Set(['all', 'everyone', 'user', 'default', 'hermes']);

function mentionNameForms(value: string | undefined): string[] {
  const name = String(value || '').trim().toLowerCase();
  if (!name) return [];
  const slug = name.replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '');
  const collapsed = name.replace(/[^a-z0-9_-]+/g, '');
  return [...new Set([slug, collapsed])].filter(
    form => /^[a-z0-9][a-z0-9_-]*$/.test(form) && !RESERVED_MENTIONS.has(form),
  );
}

export function resolveHermesMentions(
  text: string,
  targets: readonly HermesMentionTarget[] | null | undefined,
  activeProfile: string,
): HermesMentionTarget[] {
  const prose = String(text || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`[^`\n]*`/g, ' ');
  const byForm = new Map<string, HermesMentionTarget | null>();

  for (const target of targets || []) {
    if (!target?.profile || target.profile.toLowerCase() === activeProfile.toLowerCase()) continue;
    const forms = new Set<string>([
      target.profile.toLowerCase(),
      ...mentionNameForms(target.title),
      ...mentionNameForms(target.address),
    ]);
    for (const form of forms) {
      if (!form) continue;
      const existing = byForm.get(form);
      if (existing && existing.profile !== target.profile) {
        byForm.set(form, null);
      } else if (!existing) {
        byForm.set(form, target);
      }
    }
  }

  const mentioned: HermesMentionTarget[] = [];
  const seen = new Set<string>();
  for (const match of prose.matchAll(MENTION_RE)) {
    const target = byForm.get(match[2].toLowerCase());
    if (!target || seen.has(target.profile)) continue;
    seen.add(target.profile);
    mentioned.push(target);
  }
  return mentioned;
}

export function hermesMentionApiText(
  text: string,
  targets: readonly HermesMentionTarget[] | null | undefined,
  activeProfile: string,
): string | undefined {
  if (!text || text.includes(MENTION_NOTE_LEAD)) return undefined;
  const mentioned = resolveHermesMentions(text, targets, activeProfile);
  if (!mentioned.length) return undefined;
  const lines = mentioned.map(target => {
    const handle = mentionNameForms(target.title)[0] || target.profile.toLowerCase();
    const title = target.title.trim();
    return `@${handle} = agent profile "${target.profile}"${title ? ` ("${title}")` : ''}`
      + (handle !== target.profile ? ` (message_agent target: "${target.profile}")` : '');
  });
  return text + `\n\n${MENTION_NOTE_LEAD} — the user is referring to: ${lines.join('; ')}. `
    + 'If they want one of these agents contacted, compose your own message and send it with your message_agent tool; '
    + 'never forward the user’s text verbatim. '
    + 'If this session has no message_agent tool, agent messaging is unavailable here — say so.]';
}
