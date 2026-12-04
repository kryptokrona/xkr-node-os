<!-- A page: the 60 px title bar of Aesir and a scrolling body. -->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import Dot from './Dot.svelte';
	import { live } from '$lib/live.svelte.js';
	let {
		title,
		subtitle = '',
		actions,
		children
	}: { title: string; subtitle?: string; actions?: Snippet; children: Snippet } = $props();
</script>

<div class="flex h-full min-w-0 flex-1 flex-col">
	<header
		data-tauri-drag-region
		class="border-border flex min-h-[60px] items-center justify-between gap-4 border-b px-4 sm:px-8"
	>
		<div class="flex min-w-0 items-baseline gap-3">
			<h3 class="text-lg">{title}</h3>
			{#if subtitle}
				<span class="text-muted-foreground font-mono text-xs truncate">{subtitle}</span>
			{/if}
		</div>
		{#if actions}<div class="flex items-center gap-2">{@render actions()}</div>{/if}
	</header>
	<div class="min-h-0 flex-1 overflow-y-auto">
		<div class="mx-auto flex max-w-5xl flex-col gap-6 px-4 py-5 sm:px-8 sm:py-6">
			{#if live.status?.node?.error && title !== 'Node'}
				<a href="#/node" class="bg-card border-border hover:bg-accent flex items-center gap-2.5 rounded-xl border px-4 py-3 text-sm transition-colors">
					<Dot state="warn" pulse />
					<span><span class="text-title">{live.health.label}.</span> <span class="text-muted-foreground">Wallets can’t use the node until it’s ready.</span></span>
				</a>
			{/if}
			{@render children()}
		</div>
	</div>
</div>
