/**
 * Entity: Application Startup
 * Relationship: Builds the client for Hermes or Joomla and keeps development proxies on the approved loopback transports.
 *
 * Entity: WorldView
 * Relationship: Bundles the controlled WorldView mount with CSP-safe Cesium initialization, scopes its styles to the owning pane, and proxies its loopback provider surface.
 */

import { defineConfig, loadEnv, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';
import fs from 'node:fs';
import postcss from 'postcss';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const repoRoot = path.resolve(__dirname, '..');
export const worldviewRoot = path.resolve(repoRoot, 'agent-products/gods-eye-view');
const worldviewStylePath = path.resolve(worldviewRoot, 'style.css');
const vendorRequire = createRequire(path.resolve(worldviewRoot, 'package.json'));
const cesiumPluginModule = vendorRequire('vite-plugin-cesium') as {
  default?: (options?: Record<string, unknown>) => Plugin;
} | ((options?: Record<string, unknown>) => Plugin);
export const cesiumPlugin = typeof cesiumPluginModule === 'function'
  ? cesiumPluginModule
  : cesiumPluginModule.default!;

const WORLDVIEW_CSS_ID = 'virtual:worldview-native-css';
const WORLDVIEW_CSS_RESOLVED_ID = `\0${WORLDVIEW_CSS_ID}`;
const WORLDVIEW_MOUNT_ID = 'virtual:worldview-native-mount';
const WORLDVIEW_MOUNT_RESOLVED_ID = `\0${WORLDVIEW_MOUNT_ID}`;
const WORLDVIEW_BUNDLED_MOUNT_ID = 'virtual:worldview-native-mount-bundled';
const WORLDVIEW_PUBLIC_MOUNT_URL = 'http://127.0.0.1:4174/src/app/mount.js';
const WORLDVIEW_SELECTOR = '#worldview-gods-eye-root';
const CODEFOREST_ASSET = 'assets/codeforest-workbench.js';

function codeForestWorkbenchPlugin(): Plugin {
  const source=path.resolve(process.env.CODEFOREST_HOME||path.resolve(repoRoot,'../../CodeForest'),
    'graph-ui/server/workbench-assets.mjs');
  async function bundle() {
    const {buildWorkbench}=await import(pathToFileURL(source).href) as {
      buildWorkbench:()=>Promise<{outputFiles:Array<{path:string;contents:Uint8Array}>}>;
    };
    const result=await buildWorkbench();
    const file=result.outputFiles.find(item=>item.path.endsWith('workbench.js'));
    if(!file)throw new Error('CodeForest workspace bundle unavailable.');
    return file.contents;
  }
  return {
    name:'codeforest-workbench',
    configureServer(server) {
      server.middlewares.use(async(req,res,next)=>{
        if(!(req.url||'').split('?')[0].endsWith('/'+CODEFOREST_ASSET))return next();
        if(!fs.existsSync(source)){res.statusCode=404;res.end();return;}
        try {
          const bytes=await bundle();
          res.setHeader('content-type','text/javascript; charset=utf-8');
          res.setHeader('cache-control','no-store');
          res.end(bytes);
        } catch { res.statusCode=503;res.end('CodeForest workspace unavailable.'); }
      });
    },
    async generateBundle() {
      if(fs.existsSync(source))this.emitFile({type:'asset',fileName:CODEFOREST_ASSET,source:await bundle()});
    },
  };
}

export function worldviewNativeMountModuleSource(command: 'serve' | 'build'): string {
  const target = command === 'serve'
    ? WORLDVIEW_PUBLIC_MOUNT_URL
    : WORLDVIEW_BUNDLED_MOUNT_ID;
  const ignore = command === 'serve' ? '/* @vite-ignore */ ' : '';
  return `export const importNativeWorldViewMount = () => import(${ignore}${JSON.stringify(target)});`;
}

export function worldviewNativeMountPlugin(command: 'serve' | 'build'): Plugin {
  return {
    name: 'worldview-native-mount-module',
    resolveId(id) {
      if (id === WORLDVIEW_MOUNT_ID) return WORLDVIEW_MOUNT_RESOLVED_ID;
      if (id === WORLDVIEW_BUNDLED_MOUNT_ID) {
        return path.resolve(worldviewRoot, 'src/app/mount.js');
      }
      return null;
    },
    load(id) {
      return id === WORLDVIEW_MOUNT_RESOLVED_ID
        ? worldviewNativeMountModuleSource(command)
        : null;
    },
    transform(source, id) {
      const knockoutPath = path.resolve(worldviewRoot,
        'node_modules/@cesium/widgets/Source/ThirdParty/knockout-3.5.1.js');
      if (path.resolve(id) !== knockoutPath) return null;
      // Cesium's legacy global lookup executes eval on ESM import, even with
      // every Knockout widget disabled. Keep the library and host CSP intact.
      const lookup = 'this||(0,eval)("this")';
      if (source.split(lookup).length !== 2) {
        throw new Error('Cesium Knockout global lookup changed; review CSP compatibility');
      }
      return { code: source.replace(lookup, 'globalThis'), map: null };
    },
  };
}

export function splitSelectors(selectorList: string): string[] {
  const selectors: string[] = [];
  let start = 0;
  let depth = 0;
  let quote = '';
  for (let index = 0; index < selectorList.length; index += 1) {
    const char = selectorList[index];
    if (quote) {
      if (char === quote && selectorList[index - 1] !== '\\') quote = '';
      continue;
    }
    if (char === '"' || char === "'") { quote = char; continue; }
    if (char === '(' || char === '[') depth += 1;
    else if (char === ')' || char === ']') depth = Math.max(0, depth - 1);
    else if (char === ',' && depth === 0) {
      selectors.push(selectorList.slice(start, index));
      start = index + 1;
    }
  }
  selectors.push(selectorList.slice(start));
  return selectors;
}

function scopeWorldviewSelector(rawSelector: string): string {
  const selector = rawSelector.trim();
  if (!selector) return selector;
  if (selector.startsWith(WORLDVIEW_SELECTOR)) return selector;
  if (/^:root(?=$|[.#:\[\s>+~])/.test(selector)) {
    return selector.replace(/^:root/, WORLDVIEW_SELECTOR);
  }
  if (/^html(?=$|[.#:\[\s>+~])/.test(selector)) {
    return selector.replace(/^html/, WORLDVIEW_SELECTOR);
  }
  if (/^body(?=$|[.#:\[\s>+~])/.test(selector)) {
    return selector.replace(/^body/, WORLDVIEW_SELECTOR);
  }
  return `${WORLDVIEW_SELECTOR} ${selector}`;
}

function isInsideKeyframes(rule: { parent?: any }): boolean {
  let parent = rule.parent;
  while (parent) {
    if (parent.type === 'atrule' && /keyframes$/i.test(parent.name || '')) return true;
    parent = parent.parent;
  }
  return false;
}

export function worldviewNativeCssPlugin(): Plugin {
  return {
    name: 'worldview-native-scoped-css',
    resolveId(id) {
      return id === WORLDVIEW_CSS_ID ? WORLDVIEW_CSS_RESOLVED_ID : null;
    },
    async load(id) {
      if (id !== WORLDVIEW_CSS_RESOLVED_ID) return null;
      const source = fs.readFileSync(worldviewStylePath, 'utf8')
        .replace(/url\(\s*(['"]?)\/(?!\/)/g, 'url($1/worldview-native/');
      const result = await postcss([{
        postcssPlugin: 'worldview-native-root-scope',
        Rule(rule) {
          if (isInsideKeyframes(rule)) return;
          rule.selector = splitSelectors(rule.selector)
            .map(scopeWorldviewSelector)
            .join(',\n');
        },
        AtRule(atRule) {
          if (atRule.name === 'media'
            && /\((?:min|max)-(?:width|height)\s*:/.test(atRule.params)
            && !/prefers-|pointer|hover|resolution|orientation/.test(atRule.params)) {
            atRule.name = 'container';
            atRule.params = `worldview-native ${atRule.params}`;
          }
        },
        Declaration(decl) {
          decl.value = decl.value
            .replace(/(-?(?:\d+\.?\d*|\.\d+))vmin\b/g, '$1cqmin')
            .replace(/(-?(?:\d+\.?\d*|\.\d+))vmax\b/g, '$1cqmax')
            .replace(/(-?(?:\d+\.?\d*|\.\d+))vw\b/g, '$1cqw')
            .replace(/(-?(?:\d+\.?\d*|\.\d+))vh\b/g, '$1cqh');
        },
      }]).process(source, { from: worldviewStylePath });
      const mountCss = `
${WORLDVIEW_SELECTOR} {
  all: initial;
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  contain: layout paint style;
  isolation: isolate;
  container: worldview-native / size;
  transform: translateZ(0);
  color-scheme: dark;
  font-family: 'JetBrains Mono', monospace;
  background: #000;
}
${WORLDVIEW_SELECTOR}, ${WORLDVIEW_SELECTOR} * { box-sizing: border-box; }
`;
      return `export default ${JSON.stringify(mountCss + result.css)};`;
    },
  };
}

export default defineConfig(({ mode, command }) => {
  const vendorEnv = loadEnv(mode, worldviewRoot, '');
  const applicationProviderEnv = loadEnv(mode, path.resolve(repoRoot, 'apps/backend'), [
    'GOOGLE_MAPS_API_KEY', 'CESIUM_ION_TOKEN',
  ]);
  const googleMapsApiKey = process.env.GOOGLE_MAPS_API_KEY
    ?? vendorEnv.GOOGLE_MAPS_API_KEY ?? applicationProviderEnv.GOOGLE_MAPS_API_KEY;
  const cesiumIonToken = process.env.CESIUM_ION_TOKEN
    ?? vendorEnv.CESIUM_ION_TOKEN ?? applicationProviderEnv.CESIUM_ION_TOKEN;
  return {
    root: __dirname,
    ...(mode === 'joomla' && {
      base: '/media/com_projectapp/client/',
      build: { manifest: true },
    }),
    envDir: path.resolve(__dirname, '..'),
    plugins: [
      react(),
      worldviewNativeCssPlugin(),
      worldviewNativeMountPlugin(command),
      codeForestWorkbenchPlugin(),
      cesiumPlugin({
        rebuildCesium: true,
        cesiumBuildRootPath: path.resolve(worldviewRoot, 'node_modules/cesium/Build'),
        cesiumBuildPath: path.resolve(worldviewRoot, 'node_modules/cesium/Build/Cesium'),
        cesiumBaseUrl: 'cesium',
      }),
    ],
    define: {
      // The redistributable package must never inherit local provider credentials.
      'import.meta.env.GOOGLE_MAPS_API_KEY': JSON.stringify(mode === 'joomla' ? '' : googleMapsApiKey),
      'import.meta.env.CESIUM_ION_TOKEN': JSON.stringify(mode === 'joomla' ? '' : cesiumIonToken),
      // The installed CodeForest service is the canonical local workspace. Its
      // API is loopback-only and authorized by its own origin check.
      'import.meta.env.VITE_CODEFOREST_REPOSITORY_ROOT': JSON.stringify((process.env.CODEFOREST_REPOSITORY_ROOT || repoRoot).replaceAll('\\', '/')),
      'import.meta.env.VITE_CODEFOREST_API_ORIGIN': JSON.stringify(process.env.CODEFOREST_API_ORIGIN || 'http://127.0.0.1:5288'),
    },
    optimizeDeps: {
      include: [
        'react',
        'react-dom',
        // zustand's ESM traditional entry imports the selector shim as a default
        // export. This package is CommonJS, so it must be optimized before the
        // Agent Builder module graph evaluates; otherwise the graph workspace
        // fails before any of its authority-specific surfaces can mount.
        // Zustand imports the package's explicit `.js` export path. Vite keys
        // optimized dependencies by the exact specifier, so keep the extension
        // here as well; the extensionless entry leaves that live import raw.
        'use-sync-external-store/shim/with-selector.js',
      ],
    },
    resolve: {
      dedupe: [
        'react',
        'react-dom',
      ],
    },
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      fs: { allow: [repoRoot, path.resolve(repoRoot, '../../CodeForest')] },
      proxy: {
        '/cesium-ion': {
          target: 'https://api.cesium.com',
          changeOrigin: true,
          secure: true,
          rewrite: (p) => p.replace(/^\/cesium-ion/, ''),
        },
        // Direct-mounted WorldView still uses the controlled fork's Vite
        // provider middleware for its native data APIs and static models. It
        // renders in this React document; this prefix is transport, not an
        // iframe/runtime page boundary.
        '/worldview-native': {
          target: 'http://127.0.0.1:4174',
          changeOrigin: true,
          secure: false,
          rewrite: (p) => p.replace(/^\/worldview-native/, ''),
        },
        // App backend API
        '/api': {
          target: 'http://127.0.0.1:4000',
          changeOrigin: true,
          secure: false,
          ws: true,
        },
      },
    },
    preview: {
      host: '127.0.0.1',
      proxy: {
        '/cesium-ion': {
          target: 'https://api.cesium.com',
          changeOrigin: true,
          secure: true,
          rewrite: (p) => p.replace(/^\/cesium-ion/, ''),
        },
        '/worldview-native': {
          target: 'http://127.0.0.1:4174',
          changeOrigin: true,
          secure: false,
          rewrite: (p) => p.replace(/^\/worldview-native/, ''),
        },
        '/api': {
          target: 'http://127.0.0.1:4000',
          changeOrigin: true,
          secure: false,
          ws: true,
        },
      },
    },
  };
});
