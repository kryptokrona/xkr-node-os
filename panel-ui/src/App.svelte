<script lang="ts">
	import { onMount } from 'svelte';
	import { Toaster } from '$lib/components/ui/sonner/index.js';
	import * as Tooltip from '$lib/components/ui/tooltip/index.js';
	import Nav from '$lib/components/Nav.svelte';
	import Logo from '$lib/components/Logo.svelte';
	import { api, setUnauthorizedHandler, type State } from '$lib/api.js';
	import { live } from '$lib/live.svelte.js';
	import { router } from '$lib/router.svelte.js';
	import Setup from './pages/Setup.svelte';
	import Login from './pages/Login.svelte';
	import Guide from './pages/Guide.svelte';
	import Node from './pages/Node.svelte';
	import Connect from './pages/Connect.svelte';
	import Settings from './pages/Settings.svelte';
	import System from './pages/System.svelte';
	import Logs from './pages/Logs.svelte';

	let st = $state<State | null>(null);
	let failed = $state(false);
	const authed = $derived(!!st && !st.setup_needed && st.logged_in);
	const view = $derived(
		!st ? 'loading'
		: st.setup_needed ? 'setup'
		: !st.logged_in ? 'login'
		: !live.status && !live.unreachable ? 'loading'
		: live.status && !live.status.settings.guide_done ? 'guide'
		: 'app'
	);

	async function load() {
		try {
			st = await api.state();
			failed = false;
		} catch {
			failed = true;
		}
	}

	setUnauthorizedHandler(() => {
		if (st) st = { ...st, logged_in: false };
	});

	$effect(() => {
		if (authed) live.start();
		else live.stop();
	});

	onMount(load);
</script>

<Toaster position="top-center" />
<Tooltip.Provider delayDuration={200}>
	{#if view === 'loading'}
		<div class="text-primary flex h-dvh items-center justify-center">
			{#if failed}
				<p class="text-muted-foreground text-sm">The node does not answer. Is it switched on?</p>
			{:else}
				<Logo size={40} class="blink" />
			{/if}
		</div>
	{:else if view === 'setup'}
		<Setup unit={st!.unit} ondone={load} />
	{:else if view === 'login'}
		<Login unit={st!.unit} ondone={load} />
	{:else if view === 'guide'}
		<Guide ondone={(go) => (location.hash = `#/${go ?? 'node'}`)} />
	{:else}
		<div class="flex h-dvh flex-col-reverse md:flex-row">
			<Nav onlogout={load} />
			<main class="flex min-h-0 min-w-0 flex-1">
				{#key router.route}
					{#if router.route === 'node'}<Node />
					{:else if router.route === 'connect'}<Connect />
					{:else if router.route === 'settings'}<Settings />
					{:else if router.route === 'system'}<System />
					{:else}<Logs />{/if}
				{/key}
			</main>
		</div>
	{/if}
</Tooltip.Provider>
