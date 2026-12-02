<script lang="ts">
	import { onMount, tick } from 'svelte';
	import RefreshCw from '@lucide/svelte/icons/refresh-cw';
	import { Button } from '$lib/components/ui/button/index.js';
	import Page from '$lib/components/Page.svelte';
	import { api } from '$lib/api.js';

	let lines = $state<string[]>([]);
	let busy = $state(false);
	let box: HTMLPreElement | undefined = $state();

	async function load() {
		busy = true;
		try {
			const r = await api.log();
			lines = Array.isArray(r.lines) ? r.lines : String(r.lines ?? '').split('\n');
			await tick();
			box?.scrollTo({ top: box.scrollHeight });
		} catch (e) {
			lines = [`Cannot read the log: ${(e as Error).message}`];
		} finally {
			busy = false;
		}
	}
	onMount(load);
</script>

<Page title="Node log" subtitle="xkrd · last lines">
	{#snippet actions()}
		<Button variant="ghost" size="icon" onclick={load} disabled={busy} aria-label="Reload"><RefreshCw class={busy ? 'animate-spin' : ''} /></Button>
	{/snippet}
	<pre bind:this={box} class="selectable border-border bg-card h-[calc(100dvh-14rem)] overflow-auto rounded-xl border p-4 font-mono text-xs leading-relaxed md:h-[calc(100dvh-8.5rem)]">{#each lines as l}<span class={/error|fail/i.test(l) ? 'text-destructive' : /warn/i.test(l) ? 'text-warning' : ''}>{l}</span>
{/each}</pre>
</Page>
