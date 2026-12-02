<!-- Aesir's 80 px icon rail on wide screens; a bottom tab bar on phones (the box-card QR opens the
     panel on a phone). -->
<script lang="ts">
	import * as Tooltip from '$lib/components/ui/tooltip/index.js';
	import ServerIcon from '@lucide/svelte/icons/server';
	import QrIcon from '@lucide/svelte/icons/qr-code';
	import SlidersIcon from '@lucide/svelte/icons/sliders-horizontal';
	import WrenchIcon from '@lucide/svelte/icons/wrench';
	import ScrollIcon from '@lucide/svelte/icons/scroll-text';
	import LogOutIcon from '@lucide/svelte/icons/log-out';
	import Logo from './Logo.svelte';
	import Dot from './Dot.svelte';
	import { live } from '$lib/live.svelte.js';
	import { router, type Route } from '$lib/router.svelte.js';
	import { api } from '$lib/api.js';

	let { onlogout }: { onlogout: () => void } = $props();

	const links: { id: Route; label: string; icon: typeof ServerIcon }[] = [
		{ id: 'node', label: 'Node', icon: ServerIcon },
		{ id: 'connect', label: 'Connect', icon: QrIcon },
		{ id: 'settings', label: 'Settings', icon: SlidersIcon },
		{ id: 'system', label: 'System', icon: WrenchIcon },
		{ id: 'logs', label: 'Log', icon: ScrollIcon }
	];

	async function logout() {
		try {
			await api.logout();
		} finally {
			onlogout();
		}
	}
</script>

{#snippet item(link: (typeof links)[number])}
	{@const on = router.route === link.id}
	<Tooltip.Root>
		<Tooltip.Trigger>
			{#snippet child({ props })}
				<a
					{...props}
					href="#/{link.id}"
					aria-label={link.label}
					aria-current={on ? 'page' : undefined}
					class="flex size-12 flex-col items-center justify-center gap-0.5 rounded-lg transition-colors duration-150
						{on ? 'bg-accent text-primary' : 'text-foreground hover:bg-accent'}"
				>
					<link.icon class="size-[22px]" strokeWidth={1.6} />
					<span class="text-[10px] md:hidden">{link.label}</span>
				</a>
			{/snippet}
		</Tooltip.Trigger>
		<Tooltip.Content side="right" class="max-md:hidden">{link.label}</Tooltip.Content>
	</Tooltip.Root>
{/snippet}

<!-- desktop rail -->
<nav class="border-border hidden h-full w-20 shrink-0 flex-col items-center justify-between border-r pt-8 pb-4 md:flex">
	<div class="flex flex-col items-center gap-2">
		<a href="#/node" class="text-primary mb-4" aria-label="XKR Node"><Logo size={30} /></a>
		{#each links as link}{@render item(link)}{/each}
	</div>
	<div class="flex flex-col items-center gap-2">
		<Tooltip.Root>
			<Tooltip.Trigger>
				{#snippet child({ props })}
					<button {...props} onclick={logout} aria-label="Log out"
						class="text-foreground hover:bg-accent flex size-12 items-center justify-center rounded-lg">
						<LogOutIcon class="size-[20px]" strokeWidth={1.6} />
					</button>
				{/snippet}
			</Tooltip.Trigger>
			<Tooltip.Content side="right">Log out</Tooltip.Content>
		</Tooltip.Root>
		<Tooltip.Root>
			<Tooltip.Trigger>
				{#snippet child({ props })}
					<a {...props} href="#/node" class="flex size-12 items-center justify-center" aria-label={live.health.label}>
						<Dot state={live.health.state} pulse={live.health.state === 'warn'} />
					</a>
				{/snippet}
			</Tooltip.Trigger>
			<Tooltip.Content side="right">{live.health.label}</Tooltip.Content>
		</Tooltip.Root>
	</div>
</nav>

<!-- phone tab bar -->
<nav class="border-border bg-background flex shrink-0 justify-around border-t px-2 pt-1 pb-[max(0.25rem,env(safe-area-inset-bottom))] md:hidden">
	{#each links as link}
		{@const on = router.route === link.id}
		<a href="#/{link.id}" aria-current={on ? 'page' : undefined}
			class="flex h-14 flex-1 flex-col items-center justify-center gap-1 rounded-lg {on ? 'text-primary' : 'text-muted-foreground'}">
			<link.icon class="size-[22px]" strokeWidth={1.6} />
			<span class="text-[11px]">{link.label}</span>
		</a>
	{/each}
</nav>
