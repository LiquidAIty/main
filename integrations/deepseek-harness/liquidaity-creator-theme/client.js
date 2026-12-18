// Entity: Development Harness
// Relationship: Applies LiquidAIty's shared dark/blue/orange color tokens to DSH Creator through the official ThemeRuntime override service, with no layout or control changes.

window.__ModuleLoader__.load({
  id: '@local/liquidaity-creator-theme',
  factory() {
    const tokens = {
      '--dsw-alias-bg-base': { light: '#F0F4FB', dark: '#0B0E12' },
      '--dsw-alias-bg-layer-1': { light: '#FFFFFF', dark: '#11161D' },
      '--dsw-alias-bg-layer-2': { light: '#F8F9FA', dark: '#161E25' },
      '--dsw-alias-bg-overlay': { light: '#FFFFFF', dark: '#11161D' },
      '--dsw-alias-border-l1': { light: '#DEE2E6', dark: 'rgba(167, 176, 186, 0.24)' },
      '--dsw-alias-border-l2': { light: '#CDCDCD', dark: 'rgba(167, 176, 186, 0.32)' },
      '--dsw-alias-brand-primary': { light: '#2A69B8', dark: '#22B8C7' },
      '--dsw-alias-label-primary': { light: '#212529', dark: '#F5F7FA' },
      '--dsw-alias-label-secondary': { light: '#495057', dark: '#A7B0BA' },
      '--dsw-alias-border-selected': { light: '#C97C2A', dark: '#F2A64A' },
      '--dsw-alias-appearance-selected-border': { light: '#C97C2A', dark: '#F2A64A' },
      '--dsw-alias-appearance-selected-fill': { light: 'rgba(201, 124, 42, 0.12)', dark: 'rgba(242, 166, 74, 0.14)' },
      '--dsw-alias-button-ghost-active-border': { light: '#C97C2A', dark: '#F2A64A' },
      '--dsw-specific-sidebar-fill': { light: '#FFFFFF', dark: '#11161D' },
    };
    return {
      inject: ['theme'],
      apply(ctx) {
        ctx.effect(
          () => ctx.theme.overrideTokens('liquidaity-creator', tokens),
          'liquidaity-creator: shared dark/blue/orange color tokens',
        );
      },
    };
  },
});
