<!-- The Aesir login screen: logo, drifting ribbon behind, one step in the middle. -->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import Logo from '../Logo.svelte';
	import LoginRibbon from './LoginRibbon.svelte';
	let { unit = '', children, foot }: { unit?: string; children: Snippet; foot?: Snippet } = $props();
</script>

<div class="relative flex min-h-dvh flex-col items-center justify-center overflow-hidden px-4">
	<LoginRibbon />
	<div class="relative z-10 flex w-full max-w-sm flex-col items-center gap-6 text-center">
		<Logo size={44} class="text-primary" />
		{@render children()}
	</div>
	<div class="text-muted-foreground absolute right-0 bottom-4 left-0 z-10 px-6 text-center text-xs">
		{#if foot}{@render foot()}{/if}
		{#if unit}<p class="mt-2 font-mono">XKR Node · {unit}</p>{/if}
	</div>
</div>
