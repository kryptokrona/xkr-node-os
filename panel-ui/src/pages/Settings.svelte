<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Switch } from '$lib/components/ui/switch/index.js';
	import * as Select from '$lib/components/ui/select/index.js';
	import Page from '$lib/components/Page.svelte';
	import Field from '$lib/components/Field.svelte';
	import Section from '$lib/components/Section.svelte';
	import { api, type Settings } from '$lib/api.js';
	import { live } from '$lib/live.svelte.js';
	import { theme, THEMES } from '$lib/theme.svelte.js';
	import { hashrate, minerState } from '$lib/format.js';

	const COLOURS = [
		['auto', 'Automatic'],
		['teal', 'Teal'],
		['green', 'Green'],
		['blue', 'Blue'],
		['purple', 'Purple'],
		['white', 'White'],
		['off', 'Off']
	];

	let form = $state<Settings | null>(null);
	let saving = $state(false);
	$effect(() => {
		const s = live.status?.settings;
		if (s && !form) form = { ...s, p2pool: s.p2pool ?? s.p2pool_default };
	});
	const dirty = $derived(
		!!form && !!live.status && (['mode', 'hugin', 'p2pool', 'hugin_payout', 'public_name', 'led_brightness', 'led_colour', 'mining', 'mining_threads'] as const)
			.some((k) => (form as any)[k] !== ((live.status!.settings as any)[k] ?? (k === 'p2pool' ? live.status!.settings.p2pool_default : undefined)))
	);

	// p2pool pays every miner on it to the node's payout address: mining needs both.
	const miningBlocked = $derived(
		!form ? '' : !form.p2pool ? 'Turn on p2pool first.' : !form.hugin_payout.trim() ? 'Enter a reward address first.' : ''
	);
	$effect(() => {
		if (form?.mining && miningBlocked) form.mining = false;
	});
	const miner = $derived(live.status?.miner);

	async function save() {
		if (!form) return;
		saving = true;
		try {
			const r = await api.settings({
				mode: form.mode,
				hugin: form.hugin,
				p2pool: !!form.p2pool,
				hugin_payout: form.hugin_payout.trim(),
				public_name: form.public_name.trim(),
				led_brightness: Number(form.led_brightness),
				led_colour: form.led_colour,
				mining: form.mining,
				mining_threads: Number(form.mining_threads)
			});
			toast.success('Saved');
			await live.refresh();
			form = { ...r.settings, p2pool: r.settings.p2pool ?? r.settings.p2pool_default };
		} catch (e) {
			toast.error(String((e as Error).message));
		} finally {
			saving = false;
		}
	}
</script>

<Page title="Settings">
	{#snippet actions()}
		<Button size="sm" disabled={!dirty || saving} onclick={save}>{saving ? 'Saving…' : 'Save'}</Button>
	{/snippet}

	{#if form}
		<Section title="Node type">
			<div class="grid gap-3 sm:grid-cols-2">
				{#each [['public', 'Public node', 'Helps the network. Wallets connect by address; open ports to reach it from outside.'], ['private', 'Private node', 'Only for you. Wallets connect with an invite, no ports to open.']] as [id, label, text]}
					<button
						class="bg-card flex flex-col gap-1 rounded-xl border px-4 py-3 text-left transition-colors
							{form.mode === id ? 'border-primary' : 'border-border hover:bg-accent'}"
						onclick={() => (form!.mode = id as Settings['mode'])}
					>
						<span class="text-title flex items-center gap-2 text-sm">
							<span class="size-2 rounded-full {form.mode === id ? 'bg-primary' : 'bg-muted'}"></span>{label}
						</span>
						<span class="text-muted-foreground text-xs">{text}</span>
					</button>
				{/each}
			</div>
		</Section>

		<Section title="Services">
			<div class="border-border divide-border divide-y rounded-xl border">
				<Field title="Hugin message relay" description="Carries Hugin messages for others and earns relay fees.">
					<Switch bind:checked={form.hugin} />
				</Field>
				<Field title="p2pool" description="A decentralised mining pool your miners can join.">
					<Switch checked={!!form.p2pool} onCheckedChange={(v) => (form!.p2pool = v)} />
				</Field>
				<div class="flex flex-col gap-2 px-4 py-3">
					<span class="text-title text-sm">Reward address</span>
					<span class="text-muted-foreground text-xs">For relay fees and p2pool. Empty: they go to the Hugin developers.</span>
					<Input bind:value={form.hugin_payout} placeholder="SEKR…" spellcheck="false" class="font-mono" />
				</div>
				<div class="flex flex-col gap-2 px-4 py-3">
					<span class="text-title text-sm">Public name</span>
					<span class="text-muted-foreground text-xs">Optional: a (dynamic) DNS name that points to your router.</span>
					<Input bind:value={form.public_name} placeholder="mynode.example.com" spellcheck="false" autocapitalize="none" class="font-mono" />
				</div>
			</div>
		</Section>

		<Section
			title="Mining"
			description="Mines with spare power into this node's p2pool. Rewards go to the reward address. This board earns very little: think of it as supporting the network, not income."
		>
			<div class="border-border divide-border divide-y rounded-xl border">
				<Field title="Mine with spare power" description={miningBlocked || 'Pauses while the node syncs and when it runs warm (70 °C).'}>
					<Switch bind:checked={form.mining} disabled={!!miningBlocked} />
				</Field>
				<Field title="Threads" description="More threads: a little more hashrate, more heat. The node always comes first.">
					<div class="flex gap-1">
						{#each Array.from({ length: form.mining_max_threads ?? 1 }, (_, i) => i + 1) as t}
							<Button
								size="sm"
								variant={Number(form.mining_threads) === t ? 'default' : 'outline'}
								disabled={!form.mining}
								onclick={() => (form!.mining_threads = t)}>{t}</Button
							>
						{/each}
					</div>
				</Field>
				{#if live.status?.settings.mining}
					<Field title="Now" description={minerState(miner)}>
						<span class="font-mono text-sm">{miner?.state === 'mining' ? hashrate(miner.hashrate) : '–'}</span>
					</Field>
					<Field title="Accepted shares" description="Work this board's miner handed to p2pool since it started{miner?.rejected ? ` · ${miner.rejected} rejected` : ''}.">
						<span class="font-mono text-sm">{miner?.accepted ?? 0}</span>
					</Field>
					<Field
						title="p2pool shares"
						description="Found by {live.status?.settings.mode === 'public' ? 'all miners on this node (a public node takes miners from the network)' : 'this node'} since it started. Each one earns a part of the next blocks p2pool finds. Rare on this board."
					>
						<span class="font-mono text-sm">{miner?.node_shares ?? 0}</span>
					</Field>
				{/if}
			</div>
		</Section>

		<Section title="Light">
			<div class="border-border divide-border divide-y rounded-xl border">
				<Field title="Colour" description="Automatic: the colour shows the node's state.">
					<Select.Root type="single" bind:value={form.led_colour}>
						<Select.Trigger class="w-36">{COLOURS.find((c) => c[0] === form!.led_colour)?.[1] ?? form.led_colour}</Select.Trigger>
						<Select.Content>
							{#each COLOURS as [v, l]}<Select.Item value={v} label={l} />{/each}
						</Select.Content>
					</Select.Root>
				</Field>
				<Field title="Brightness" description="{form.led_brightness} %">
					<input type="range" min="0" max="100" step="5" bind:value={form.led_brightness} class="accent-primary w-40" />
				</Field>
			</div>
		</Section>
	{/if}

	<Section title="Theme" description="Kept in this browser only.">
		<div class="grid grid-cols-3 gap-3">
			{#each THEMES as t}
				<button
					class="flex flex-col items-center gap-2 rounded-xl border p-3 transition-colors {theme.current === t.id ? 'border-primary' : 'border-border hover:bg-accent'}"
					onclick={() => theme.set(t.id)}
				>
					<span class="flex h-10 w-full items-center justify-center rounded-lg" style="background: {t.bg}">
						<span class="size-4 rounded-full" style="background: {t.swatch}"></span>
					</span>
					<span class="text-xs">{t.label}</span>
				</button>
			{/each}
		</div>
	</Section>
</Page>
