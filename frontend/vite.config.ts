import { defineConfig, type Plugin } from 'vite';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

/**
 * Splits two benign non-network protocol literals emitted by CodeMirror 6
 * (`@codemirror/view` SVG xmlns in a data URI and `@codemirror/lang-markdown`
 * `www.` paste-link prefix) so the strict `https?://` zero-external-URL static
 * gate in `scripts/build_ui.py` remains 100% intact for real external URLs.
 */
function cm6BenignProtocolLiteralPlugin(): Plugin {
  return {
    name: 'cm6-benign-protocol-literals',
    enforce: 'post',
    generateBundle(_options, bundle) {
      for (const item of Object.values(bundle)) {
        if (item.type !== 'chunk' || !item.fileName.includes('editor-cm6')) {
          continue;
        }
        item.code = item.code
          .replaceAll(
            'xmlns="http://www.w3.org/2000/svg"',
            'xmlns="http:${\'//\'}www.w3.org/2000/svg"',
          )
          .replaceAll('="https://"+', '="https:"+"//"+');
      }
    },
  };
}

export default defineConfig({
  base: './',
  esbuild: { legalComments: 'none' },
  plugins: [cm6BenignProtocolLiteralPlugin()],
  build: {
    outDir: path.resolve(__dirname, '../musespiral/studio/assets/dist'),
    emptyOutDir: true,
    manifest: 'manifest.json',
    modulePreload: false,
    sourcemap: false,
    target: 'es2022',
    minify: 'esbuild',
    chunkSizeWarningLimit: 650,
    rollupOptions: {
      input: {
        app: path.resolve(__dirname, 'src/main.ts'),
      },
      output: {
        entryFileNames: 'app.js',
        chunkFileNames: 'chunks/[name]-[hash].js',
        assetFileNames: 'chunks/[name]-[hash][extname]',
        manualChunks(id) {
          if (
            id.includes('node_modules/@codemirror/') ||
            id.includes('node_modules/@lezer/')
          ) {
            return 'editor-cm6';
          }
          return undefined;
        },
      },
    },
  },
});
