<!-- The first-start guide, right after the password: one question per page, in plain words.
     Everything here can be changed later in Settings. Finishing (or skipping) sets guide_done. -->
<script lang="ts">
	import { fly } from 'svelte/transition';
	import { toast } from 'svelte-sonner';
	import Check from '@lucide/svelte/icons/check';
	import Globe from '@lucide/svelte/icons/globe';
	import Lock from '@lucide/svelte/icons/lock';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Switch } from '$lib/components/ui/switch/index.js';
	import Logo from '$lib/components/Logo.svelte';
	import Rows from '$lib/components/Rows.svelte';
	import { api, type Settings } from '$lib/api.js';
	import { live } from '$lib/live.svelte.js';
	import { local } from '$lib/format.js';

	let { ondone }: { ondone: (go?: string) => void } = $props();

	const st = live.status!;
	const s = st.settings;
	const nano = !s.p2pool_default; // the 1 GB board: p2pool is off by default there
	let mode = $state<Settings['mode']>(s.mode);
	let hugin = $state(s.hugin);
	let p2pool = $state(s.p2pool ?? s.p2pool_default);
	let payout = $state(s.hugin_payout);
	let colour = $state(s.led_colour);
	let brightness = $state(s.led_brightness);
	let autoUpdate = $state(s.auto_update);
	let saving = $state(false);

	const ADDRESS = /^(SEKR|Xkr)[1-9A-HJ-NP-Za-km-z]{80,110}$/;
	const payoutOk = $derived(!payout.trim() || ADDRESS.test(payout.trim()));

	type Step = 'type' | 'extras' | 'rewards' | 'light' | 'updates' | 'done';
	const steps = $derived<Step[]>(['type', 'extras', ...(hugin || p2pool ? (['rewards'] as Step[]) : []), 'light', 'updates', 'done']);
	let i = $state(0);
	const step = $derived(steps[Math.min(i, steps.length - 1)]);
	const canNext = $derived(step !== 'rewards' || payoutOk);

	const COLOURS: [string, string, string][] = [
		['auto', 'Automatic', 'conic-gradient(#5ad1c8, #5a8bdb, #e3b75f, #5ad1c8)'],
		['teal', 'Teal', '#2dd4bf'],
		['green', 'Green', '#22c55e'],
		['blue', 'Blue', '#3b82f6'],
		['purple', 'Purple', '#a855f7'],
		['white', 'White', '#f5f5f5'],
		['off', 'Off', 'transparent']
	];
	const host = local(st.hostname);

	async function save(done: boolean) {
		saving = true;
		try {
			await api.settings(
				done
					? { mode, hugin, p2pool, hugin_payout: payout.trim(), led_colour: colour, led_brightness: Number(brightness), auto_update: autoUpdate, guide_done: true }
					: { guide_done: true }
			);
			await live.refresh();
			return true;
		} catch (e) {
			toast.error(String((e as Error).message));
			return false;
		} finally {
			saving = false;
		}
	}

	async function finish(go?: string) {
		if (await save(true)) {
			toast.success('Your node is ready');
			ondone(go);
		}
	}
	async function skip() {
		if (await save(false)) ondone();
	}
</script>

{#snippet option(on: boolean, onclick: () => void, title: string, text: string, Icon?: typeof Globe, badge?: string)}
	<button
		{onclick}
		class="bg-card flex w-full gap-3 rounded-xl border p-4 text-left transition-colors {on ? 'border-primary' : 'border-border hover:bg-accent'}"
	>
		{#if Icon}<Icon class="mt-0.5 size-5 shrink-0 {on ? 'text-primary' : 'text-muted-foreground'}" strokeWidth={1.6} />{/if}
		<span class="flex min-w-0 flex-1 flex-col gap-1">
			<span class="text-title flex items-center gap-2 text-sm">
				{title}{#if badge}<span class="bg-primary/15 text-primary rounded px-1.5 py-0.5 text-[10px] tracking-wide uppercase">{badge}</span>{/if}
			</span>
			<span class="text-muted-foreground text-sm leading-relaxed">{text}</span>
		</span>
		<span class="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border {on ? 'border-primary bg-primary text-primary-foreground' : 'border-border'}">
			{#if on}<Check class="size-3.5" strokeWidth={3} />{/if}
		</span>
	</button>
{/snippet}

{#snippet toggle(title: string, text: string, note: string, checked: boolean, set: (v: boolean) => void)}
	<div class="bg-card border-border flex flex-col gap-2 rounded-xl border p-4">
		<div class="flex items-center justify-between gap-4">
			<span class="text-title text-sm">{title}</span>
			<Switch {checked} onCheckedChange={set} />
		</div>
		<p class="text-muted-foreground text-sm leading-relaxed">{text}</p>
		{#if note}<p class="text-warning text-xs leading-relaxed">{note}</p>{/if}
	</div>
{/snippet}

<div class="flex min-h-dvh flex-col">
	<header class="border-border flex h-[60px] shrink-0 items-center justify-between border-b px-4 sm:px-8">
		<span class="text-primary flex items-center gap-3"><Logo size={26} /><span class="text-foreground text-sm">First start</span></span>
		<span class="text-muted-foreground font-mono text-xs">{Math.min(i, steps.length - 1) + 1} / {steps.length}</span>
	</header>

	<main class="mx-auto flex w-full max-w-xl flex-1 flex-col gap-6 px-4 py-8 sm:px-6">
		{#key step}
			<div class="flex flex-col gap-6" in:fly={{ x: 24, duration: 200 }}>
				{#if step === 'type'}
					<div class="flex flex-col gap-2">
						<h1 class="text-2xl">What kind of node?</h1>
						<p class="text-muted-foreground text-sm leading-relaxed">
							Your node keeps its own copy of the Kryptokrona blockchain, so your wallet doesn't have to trust anyone
							else's. The question is who else may use it.
						</p>
					</div>
					<div class="flex flex-col gap-3">
						{@render option(mode === 'public', () => (mode = 'public'), 'Public node', 'Helps the whole network: other people’s wallets can use it too. Wallets on your home network connect straight away. To use it away from home, you open two ports on your router (the Connect page shows how).', Globe)}
						{@render option(mode === 'private', () => (mode = 'private'), 'Private node', 'Only for you and the people you give an invite to. Nothing to set up on your router: your wallet scans an invite (a QR code) and connects from anywhere. It doesn’t serve strangers’ wallets.', Lock)}
					</div>
					<p class="text-muted-foreground text-xs leading-relaxed">
						Not sure? Choose <b>Private</b> if the node is only for your own wallet, <b>Public</b> if you want to support
						the network. You can switch at any time in Settings.
					</p>
				{:else if step === 'extras'}
					<div class="flex flex-col gap-2">
						<h1 class="text-2xl">Extra services</h1>
						<p class="text-muted-foreground text-sm leading-relaxed">Your node can do more than keep the blockchain. Both are optional.</p>
					</div>
					{@render toggle('Hugin message relay', 'Hugin is Kryptokrona’s private messenger. A relay passes encrypted messages on for other people; it can’t read them. It uses very little power and earns small fees.', '', hugin, (v) => (hugin = v))}
					{@render toggle('p2pool (mining pool)', 'A mining pool without a company in the middle: your own miners connect to this node and share rewards with other miners. It is also how relay fees are paid out.', nano ? 'Not recommended on the Nano: it has 1 GB of memory, and p2pool needs more. Leave it off unless you know you need it.' : '', p2pool, (v) => (p2pool = v))}
				{:else if step === 'rewards'}
					<div class="flex flex-col gap-2">
						<h1 class="text-2xl">Where should rewards go?</h1>
						<p class="text-muted-foreground text-sm leading-relaxed">
							Paste your Kryptokrona wallet address (it starts with <span class="font-mono">SEKR</span>). Find it in your
							wallet under “Receive”. Leave it empty to give the rewards to the Hugin developers instead.
						</p>
					</div>
					<div class="flex flex-col gap-2">
						<Input bind:value={payout} placeholder="SEKR…" spellcheck="false" autocapitalize="none" class="h-11 font-mono text-xs"
							aria-invalid={!payoutOk} />
						{#if !payoutOk}
							<p class="text-destructive text-xs">That doesn’t look like a Kryptokrona address. Copy it again from your wallet.</p>
						{:else if payout.trim()}
							<p class="text-primary text-xs">Looks good.</p>
						{/if}
					</div>
					{#if hugin && !p2pool}
						<p class="text-warning text-xs leading-relaxed">
							Relay fees are paid through p2pool, which you left off, so they won’t arrive for now. The address is kept for
							when you turn p2pool on.
						</p>
					{/if}
				{:else if step === 'light'}
					<div class="flex flex-col gap-2">
						<h1 class="text-2xl">The light</h1>
						<p class="text-muted-foreground text-sm leading-relaxed">
							<b>Automatic</b> shows how the node is doing: blue while it catches up, an amber ring that fills while it checks its data, teal when all is well, amber or red if
							something needs attention. A fixed colour replaces the teal; problems still show in amber or red.
						</p>
					</div>
					<div class="grid grid-cols-4 gap-3 sm:grid-cols-7">
						{#each COLOURS as [id, label, bg]}
							<button onclick={() => (colour = id)} class="flex flex-col items-center gap-1.5" aria-pressed={colour === id}>
								<span class="flex size-11 items-center justify-center rounded-full border-2 {colour === id ? 'border-primary' : 'border-border'}">
									<span class="size-8 rounded-full {id === 'off' ? 'border-muted-foreground border border-dashed' : ''}" style="background: {bg}"></span>
								</span>
								<span class="text-xs {colour === id ? 'text-primary' : 'text-muted-foreground'}">{label}</span>
							</button>
						{/each}
					</div>
					{#if colour !== 'off'}
						<label class="bg-card border-border flex items-center justify-between gap-4 rounded-xl border p-4">
							<span class="text-title text-sm">Brightness <span class="text-muted-foreground font-mono text-xs">{brightness} %</span></span>
							<input type="range" min="5" max="100" step="5" bind:value={brightness} class="accent-primary w-40" />
						</label>
					{/if}
				{:else if step === 'updates'}
					<div class="flex flex-col gap-2">
						<h1 class="text-2xl">Updates</h1>
						<p class="text-muted-foreground text-sm leading-relaxed">
							The system installs security fixes by itself every day. New versions of the node software can install by
							themselves too, at night.
						</p>
					</div>
					<div class="flex flex-col gap-3">
						{@render option(autoUpdate, () => (autoUpdate = true), 'Install updates automatically', 'Recommended. Every update is signed and checked. If a new version doesn’t start, the node goes back to the old one by itself.', undefined, 'recommended')}
						{@render option(!autoUpdate, () => (autoUpdate = false), 'Ask me first', 'The panel shows when an update is available, and you press Install.')}
					</div>
				{:else}
					<div class="flex flex-col gap-2">
						<h1 class="text-2xl">All set</h1>
						<p class="text-muted-foreground text-sm leading-relaxed">This is how your node will run. You can change all of it later in Settings.</p>
					</div>
					<Rows
						rows={[
							['Node', mode === 'private' ? 'Private' : 'Public'],
							['Hugin relay', hugin ? 'on' : 'off'],
							['p2pool', p2pool ? 'on' : 'off'],
							...(hugin || p2pool ? ([['Rewards to', payout.trim() ? `${payout.trim().slice(0, 8)}…${payout.trim().slice(-6)}` : 'Hugin developers']] as [string, string][]) : []),
							['Light', `${COLOURS.find((c) => c[0] === colour)?.[1]}${colour === 'off' ? '' : ` · ${brightness} %`}`],
							['Updates', autoUpdate ? 'automatic' : 'ask first']
						]}
					/>
					<div class="bg-card border-border flex flex-col gap-1 rounded-xl border p-4">
						<span class="text-title text-sm">Next: connect your wallet</span>
						<span class="text-muted-foreground text-sm leading-relaxed">
							{#if mode === 'private'}
								The Connect page shows the invite QR code to scan in your wallet.
							{:else}
								In your wallet, set the node to <span class="text-primary font-mono">http://{host}:11898</span>. The Connect page has the details.
							{/if}
						</span>
					</div>
				{/if}
			</div>
		{/key}

		<div class="mt-auto flex items-center justify-between gap-3 pt-4">
			{#if i === 0}
				<Button variant="ghost" onclick={skip} disabled={saving}>Skip guide</Button>
			{:else}
				<Button variant="ghost" onclick={() => i--} disabled={saving}>Back</Button>
			{/if}
			{#if step === 'done'}
				<div class="flex gap-2">
					<Button variant="outline" onclick={() => finish()} disabled={saving}>Dashboard</Button>
					<Button onclick={() => finish('connect')} disabled={saving}>Connect a wallet</Button>
				</div>
			{:else}
				<Button onclick={() => i++} disabled={!canNext}>Next</Button>
			{/if}
		</div>
	</main>
</div>
