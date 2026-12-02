<script lang="ts">
	import type { Snippet } from 'svelte';
	let { title, description = '', children }: { title: string; description?: string; children: Snippet } = $props();
</script>

<section class="flex min-w-0 flex-col gap-2">
	<div class="flex flex-col gap-0.5">
		<h4 class="text-sm">{title}</h4>
		{#if description}<p class="text-muted-foreground text-xs">{description}</p>{/if}
	</div>
	{@render children()}
</section>
