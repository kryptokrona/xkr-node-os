<script lang="ts">
	import { toast } from 'svelte-sonner';
	import * as Card from '$lib/components/ui/card/index.js';
	import { Skeleton } from '$lib/components/ui/skeleton/index.js';
	import Page from '$lib/components/Page.svelte';
	import Rows from '$lib/components/Rows.svelte';
	import Copy from '$lib/components/Copy.svelte';
	import Confirm from '$lib/components/Confirm.svelte';
	import Section from '$lib/components/Section.svelte';
	import { api, type Invite } from '$lib/api.js';
	import { local } from '$lib/format.js';
	import { live } from '$lib/live.svelte.js';

	const s = $derived(live.status);
	const priv = $derived(s?.settings.mode === 'private');
	const host = $derived(s ? s.settings.public_name || local(s.hostname) : 'xkr-node.local');
	let invite = $state<Invite | null>(null);

	async function loadInvite() {
		try {
			invite = await api.invite();
		} catch {
			invite = {};
		}
	}

	async function renew() {
		try {
			await api.action('renew-invite');
			toast.success('New invite made');
		} catch (e) {
			toast.error(String((e as Error).message));
		}
		invite = null;
		loadInvite();
	}

	$effect(() => {
		if (priv && !invite) loadInvite();
	});
</script>

<Page title="Connect a wallet" subtitle={priv ? 'private node' : 'public node'}>
	{#if !s}
		<Skeleton class="h-40 w-full rounded-xl" />
	{:else if !priv}
		<p class="text-sm leading-relaxed">
			Your node is a <span class="text-primary">public node</span>: it helps the network, and wallets on your home
			network can use it as their node.
		</p>
		<Card.Root>
			<Card.Content class="flex items-center justify-between gap-4">
				<div class="flex min-w-0 flex-col gap-1">
					<span class="text-muted-foreground text-xs tracking-wide uppercase">Node address</span>
					<span class="text-primary truncate font-mono text-lg">http://{host}:11898</span>
					<span class="text-muted-foreground text-xs">A wallet that asks for host and port separately: {host}, port 11898.</span>
				</div>
				<Copy text="http://{host}:11898" label="Address copied" />
			</Card.Content>
		</Card.Root>
		<Section title="Reach it from outside your home" description="Forward these ports on your router to the node. No ports to open? Choose “Private node” in Settings and scan the invite instead.">
			<Rows
				rows={[
					['11897', 'peers'],
					['11898', 'wallets'],
					...(s.node?.p2pool ? ([['3333', 'p2pool miners'], ['37889', 'p2pool peers']] as [string, string][]) : [])
				]}
			/>
		</Section>
	{:else}
		<p class="text-sm leading-relaxed">
			Scan this in a Kryptokrona wallet, or start the command-line wallet with
			<code class="bg-muted rounded px-1 font-mono text-xs">xkrwallet -r &lt;invite&gt;</code>. Anyone with the invite
			can use your node, so keep it to yourself.
		</p>
		<div class="grid gap-4 md:grid-cols-[auto_1fr]">
			<div class="mx-auto size-56 rounded-xl bg-white p-3 [&_svg]:size-full">
				{#if invite?.node?.qr}{@html invite.node.qr}
				{:else if invite?.node}<p class="flex size-full items-center justify-center p-4 text-center text-xs text-neutral-500">No QR code here: copy the invite below instead.</p>
				{:else}<Skeleton class="size-full" />{/if}
			</div>
			<div class="flex min-w-0 flex-col gap-4">
				{#each [['Wallet invite', invite?.node], ['Hugin app invite', invite?.hugin]] as [label, inv]}
					{#if inv || label === 'Wallet invite'}
						<Section title={label as string}>
							<div class="border-border flex items-start gap-2 rounded-xl border px-4 py-3">
								<code class="selectable min-w-0 flex-1 font-mono text-xs break-all">
									{(inv as Invite['node'])?.text ?? 'waiting for the node to announce itself…'}
								</code>
								{#if inv}<Copy text={(inv as NonNullable<Invite['node']>).text} label="Invite copied" />{/if}
							</div>
						</Section>
					{/if}
				{/each}
				<div>
					<Confirm title="Make a new invite?" text="Wallets that use the old one have to scan the new one." confirm="New invite" onconfirm={renew}>
						New invite
					</Confirm>
				</div>
			</div>
		</div>
	{/if}
</Page>
