// The node panel: a static single-page app. The build goes straight into the panel's static/
// folder; server.py serves index.html at / and the rest under /static/.
import tailwindcss from '@tailwindcss/vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig, type Plugin } from 'vite';
import { fileURLToPath } from 'node:url';
import { readdirSync, rmSync } from 'node:fs';
import { join } from 'node:path';

const API = process.env.XKR_PANEL_API || 'http://127.0.0.1:8080';   // dev: the panel's server.py (dev/run-dev.sh)

// The output folder is kept and only stale build files are removed: emptying the folder makes
// OneDrive (and similar sync tools) rename the recreated folders ("assets 2").
const pruneStale = (): Plugin => {
	let out = '';
	return {
		name: 'xkr-prune-stale',
		apply: 'build',
		configResolved(c) {
			out = c.build.outDir;
		},
		writeBundle(_, bundle) {
			const fresh = new Set(Object.keys(bundle));
			const dir = join(out, 'assets');
			for (const f of readdirSync(dir)) if (!fresh.has(`assets/${f}`)) rmSync(join(dir, f));
		}
	};
};

export default defineConfig({
	base: '/static/',
	plugins: [tailwindcss(), svelte(), pruneStale()],
	resolve: { alias: { $lib: fileURLToPath(new URL('./src/lib', import.meta.url)) } },
	build: {
		outDir: process.env.XKR_PANEL_OUT || '../rootfs/usr/local/lib/xkr-node/panel/static',
		emptyOutDir: false,
		assetsDir: 'assets',
		target: 'es2022'
	},
	server: { proxy: { '/api': { target: API, changeOrigin: false } } }
});
