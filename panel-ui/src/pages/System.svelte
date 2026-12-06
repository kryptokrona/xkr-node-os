<script lang="ts">
	import { onMount } from 'svelte';
	import { toast } from 'svelte-sonner';
	import RefreshCw from '@lucide/svelte/icons/refresh-cw';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Switch } from '$lib/components/ui/switch/index.js';
	import { Textarea } from '$lib/components/ui/textarea/index.js';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import Page from '$lib/components/Page.svelte';
	import Field from '$lib/components/Field.svelte';
	import Section from '$lib/components/Section.svelte';
	import Confirm from '$lib/components/Confirm.svelte';
	import { api, ApiError, type UpdateInfo, type SshInfo } from '$lib/api.js';
	import { live } from '$lib/live.svelte.js';
	import { ago } from '$lib/format.js';
	import { XKR_SOURCE, NODE_OS_SOURCE, LICENSE_URL } from '$lib/about.js';

	let up = $state<UpdateInfo | null>(null);
	let checking = $state(false);
	let installing = $state(false);
	let autoUpdate = $state<boolean | null>(null);
	let pw = $state({ old: '', new: '' });
	let sshKey = $state('');
	let sshInfo = $state<SshInfo | null>(null);
	let sshReplace = $state(false);
	let sshBusy = $state(false);
	const sshHasKey = $derived(!!sshInfo?.keys);
	const sshCmd = $derived(`ssh xkr-admin@${location.hostname}`);
	let resetPw = $state('');

	// a restart in the middle of a check begins it again
	const again = $derived.by(() => {
		const k = live.status?.node?.work?.kind;
		return k === 'checking' ? 'The node is checking its database, and this starts the check over. It is better to wait.' : k === 'packing' ? 'The node is packing its database, and this interrupts it. It is better to wait.' : '';
	});
	const err = (e: unknown) => toast.error(String((e as Error).message));
	// a failed check (502) or install still sends the update state along
	const keep = (e: unknown) => {
		if (e instanceof ApiError && e.data?.update) up = e.data.update;
		err(e);
	};
	const failedBefore = $derived(!!up?.latest && !!up.failed?.includes(up.latest));
	const nodeFailedBefore = $derived(!!up?.node_latest && !!up.node_failed?.includes(up.node_latest));
	const nodeInstalling = $derived(up?.node_state === 'installing');

	// A node-software update restarts the panel itself, so the install runs on its own and the page
	// asks every few seconds how it went (a refused request just means the panel is restarting).
	async function waitNode() {
		const from = up?.node_current, to = up?.node_latest;
		for (let i = 0; i < 100; i++) {
			await new Promise((r) => setTimeout(r, 3000));
			try {
				const u = await api.update();
				if (u.node_state === 'installing') continue;
				up = u;
				if (u.node_current === to && u.node_current !== from) {
					toast.success(`Node software ${to} installed`);
					setTimeout(() => location.reload(), 1500); // load the new panel
				} else toast.error('The update did not come up, so the old version is back. See Logs.');
				return;
			} catch {
				/* restarting */
			}
		}
		toast.error('No answer from the node after 5 minutes. Reload the page.');
	}
	async function installNode() {
		try {
			up = (await api.action('node-update-apply')).update ?? up;
			waitNode();
		} catch (e) {
			keep(e);
		}
	}

	onMount(async () => {
		api.ssh().then((r) => (sshInfo = r), () => (sshInfo = { error: 'could not read' }));
		try {
			up = await api.update();
		} catch {
			up = {};
		}
		if (up.node_state === 'installing') waitNode();
	});
	$effect(() => {
		if (autoUpdate === null && live.status) autoUpdate = !!live.status.settings.auto_update;
	});

	async function check() {
		checking = true;
		try {
			up = (await api.action('update-check')).update ?? up;
		} catch (e) {
			keep(e);
		} finally {
			checking = false;
		}
	}
	async function install() {
		installing = true;
		try {
			up = (await api.action('update-apply')).update ?? up;
			toast.success('Update installed');
		} catch (e) {
			keep(e);
		} finally {
			installing = false;
		}
	}
	async function setAuto(v: boolean) {
		autoUpdate = v;
		try {
			await api.settings({ auto_update: v });
		} catch (e) {
			autoUpdate = !v;
			err(e);
		}
	}
	async function act(a: string, done: string) {
		try {
			await api.action(a);
			toast.success(done);
		} catch (e) {
			err(e);
		}
	}
	async function changePassword(e: SubmitEvent) {
		e.preventDefault();
		try {
			await api.password(pw.old, pw.new);
			pw = { old: '', new: '' };
			toast.success('Password changed');
		} catch (e) {
			err(e);
		}
	}
	async function ssh(enable: boolean) {
		sshBusy = true;
		try {
			const r = (await api.action('ssh', enable ? { enable, key: sshKey.trim() } : { enable })) as { ssh?: SshInfo };
			sshKey = '';
			sshReplace = false;
			sshInfo = r.ssh ?? (await api.ssh());
			toast.success(enable ? 'SSH is on' : 'SSH is off');
		} catch (e) {
			err(e);
		} finally {
			sshBusy = false;
		}
	}
	async function reset() {
		try {
			await api.action('factory-reset', { password: resetPw });
			location.reload();
		} catch (e) {
			err(e);
		}
	}
</script>

<Page title="System" subtitle={live.status ? `${live.status.unit} · ${live.status.board}` : ''}>
	<Section title="Software updates" description="The system keeps itself up to date. xkr and node software updates are checked now and then.">
		{#if up?.reboot_required}
			<Alert.Root><Alert.Title>System updates installed: restart pending</Alert.Title>
				<Alert.Description>
					It happens by itself at 04:30.
					{#if up.reboot_packages?.length}<span class="font-mono text-xs">({up.reboot_packages.join(', ')})</span>{/if}
				</Alert.Description></Alert.Root>
		{/if}
		<div class="border-border divide-border divide-y rounded-xl border">
			<Field
				title={up?.available ? `xkr ${up.latest} is available` : up?.current ? `xkr ${up.current}` : 'xkr'}
				description={up?.check_error ? `Check failed: ${up.check_error}` : up?.checked ? `Checked ${ago(up.checked)}${up.available ? '' : ' · up to date'}` : 'Not checked yet'}
			>
				{#if up?.available}<Badge variant={failedBefore ? 'outline' : 'default'}>{failedBefore ? 'failed here once' : 'new'}</Badge>{/if}
				<Button variant="ghost" size="icon-sm" onclick={check} disabled={checking} aria-label="Check now">
					<RefreshCw class={checking ? 'animate-spin' : ''} />
				</Button>
				{#if up?.available}
					<Confirm title="Install the update?" text="The node restarts; if the new version does not come up it goes back to the old one."
						confirm="Install" variant="default" disabled={installing} onconfirm={install}>Install</Confirm>
				{/if}
			</Field>
			{#if up?.available && failedBefore}
				<p class="text-warning px-4 py-3 text-xs">This version did not come up on this node before, so the nightly run skips it. You can still install it by hand.</p>
			{/if}
			{#if up?.last_result}
				<p class="text-muted-foreground px-4 py-3 font-mono text-xs">Last run: {ago(Number(up.last_result.split(' ')[0]))} · {up.last_result.split(' ').slice(1).join(' ')}</p>
			{/if}
			{#if up?.available && up.notes}
				<p class="text-muted-foreground px-4 py-3 text-xs whitespace-pre-line">{up.notes}</p>
			{/if}
			<Field
				title={nodeInstalling ? `Installing node software ${up?.node_latest ?? ''}…` : up?.node_available ? `Node software ${up.node_latest} is available` : `Node software ${up?.node_current ?? ''}`}
				description={nodeInstalling ? 'The panel restarts during the update; this page reloads when it is done.' : 'This panel, the system services and their settings.'}
			>
				{#if nodeInstalling}
					<RefreshCw class="text-muted-foreground size-4 animate-spin" />
				{:else if up?.node_available}
					<Badge variant={nodeFailedBefore ? 'outline' : 'default'}>{nodeFailedBefore ? 'failed here once' : 'new'}</Badge>
					<Confirm title="Install the node software update?" text="The panel restarts for a moment. If something does not come up afterwards, the old version goes back."
						confirm="Install" variant="default" onconfirm={installNode}>Install</Confirm>
				{/if}
			</Field>
			{#if up?.node_available && up.node_notes && !nodeInstalling}
				<p class="text-muted-foreground px-4 py-3 text-xs whitespace-pre-line">{up.node_notes}</p>
			{/if}
			<Field title="Install updates automatically" description="Nightly, xkr and node software. Goes back to the old version if the new one fails.">
				<Switch checked={!!autoUpdate} onCheckedChange={setAuto} />
			</Field>
		</div>
	</Section>

	<Section title="Power">
		<div class="border-border divide-border divide-y rounded-xl border">
			<Field title="Node service" description="Restarts xkrd only.">
				<Confirm title="Restart the node service?" text={again || 'It is back within a minute.'} confirm="Restart" onconfirm={() => act('restart-node', 'Node service restarting')}>Restart</Confirm>
			</Field>
			<Field title="Device">
				<Confirm title="Reboot the device?" text={again || 'The panel is back in about a minute.'} confirm="Reboot" onconfirm={() => act('reboot', 'Rebooting')}>Reboot</Confirm>
				<Confirm title="Shut down?" text="{again} You need to unplug and replug the power to start it again." confirm="Shut down" danger onconfirm={() => act('poweroff', 'Shutting down')}>Shut down</Confirm>
			</Field>
		</div>
	</Section>

	<section class="grid gap-6 lg:grid-cols-2">
		<Section title="Change password">
			<form class="border-border flex flex-col gap-3 rounded-xl border p-4" onsubmit={changePassword}>
				<Input type="password" placeholder="Current password" autocomplete="current-password" bind:value={pw.old} />
				<Input type="password" placeholder="New password (10+ characters)" autocomplete="new-password" bind:value={pw.new} />
				<div><Button type="submit" size="sm" disabled={!pw.old || pw.new.length < 10}>Change</Button></div>
			</form>
		</Section>
		<Section title="SSH access" description="Off by default. Key login only, as user xkr-admin.">
			<div class="border-border flex flex-col gap-3 rounded-xl border p-4">
				{#if !sshInfo}
					<p class="text-muted-foreground text-sm">Reading…</p>
				{:else if sshInfo.error}
					<p class="text-muted-foreground text-sm">Could not read the SSH state: {sshInfo.error}</p>
				{:else}
					<div class="flex flex-wrap items-center gap-2">
						<Badge variant={sshInfo.on ? 'default' : 'outline'}>{sshInfo.on ? 'On' : 'Off'}</Badge>
						{#if sshInfo.on && sshHasKey}
							<code class="bg-muted rounded px-1.5 py-0.5 text-xs select-all">{sshCmd}</code>
						{:else if sshInfo.on}
							<span class="text-muted-foreground text-sm">The SSH server is on, but no key is set here.</span>
						{/if}
					</div>
					{#if sshHasKey}
						<div class="text-sm">
							<div>
								<span class="text-muted-foreground">Key:</span>
								{sshInfo.name || 'no name'}
								<span class="text-muted-foreground">({sshInfo.type?.replace(/^ssh-|-sha2-nistp256$/g, '')})</span>
							</div>
							{#if sshInfo.fingerprint}
								<div class="text-muted-foreground font-mono text-xs break-all">{sshInfo.fingerprint}</div>
							{/if}
						</div>
					{/if}
				{/if}
				{#if sshInfo && !sshInfo.error && (!sshHasKey || sshReplace)}
					<Textarea rows={2} placeholder="ssh-ed25519 AAAA… you@laptop" bind:value={sshKey} class="font-mono text-xs" spellcheck="false" />
				{/if}
				<div class="flex gap-2">
					{#if !sshHasKey || sshReplace}
						<Button size="sm" disabled={!sshKey.trim() || sshBusy} onclick={() => ssh(true)}>{sshHasKey ? 'Use this key' : 'Enable with this key'}</Button>
						{#if sshReplace}<Button size="sm" variant="ghost" onclick={() => ((sshReplace = false), (sshKey = ''))}>Cancel</Button>{/if}
					{:else}
						<Button size="sm" variant="outline" onclick={() => (sshReplace = true)}>Replace key</Button>
					{/if}
					{#if sshHasKey && !sshReplace}
						<Button size="sm" variant="ghost" disabled={sshBusy} onclick={() => ssh(false)}>Turn off</Button>
					{/if}
				</div>
			</div>
		</Section>
	</section>

	<Section title="Open source" description="This node runs free software. You may study, change and share it under the GNU GPL version 3.">
		<div class="border-border divide-border divide-y rounded-xl border">
			<Field title="xkr (the node, Hugin relay, p2pool)">
				<a class="text-primary text-sm hover:underline" href={XKR_SOURCE} target="_blank" rel="noopener noreferrer">Source</a>
			</Field>
			{#if NODE_OS_SOURCE}
				<Field title="XKR Node OS and this panel">
					<a class="text-primary text-sm hover:underline" href={NODE_OS_SOURCE} target="_blank" rel="noopener noreferrer">Source</a>
				</Field>
			{/if}
			<Field title="Licence" description="GNU General Public License, version 3">
				<a class="text-primary text-sm hover:underline" href={LICENSE_URL} target="_blank" rel="noopener noreferrer">Read</a>
			</Field>
		</div>
	</Section>

	<Section title="Factory reset" description="Removes your password and settings and makes a new node identity. The blockchain stays. Afterwards the panel asks for a new password.">
		<div class="border-destructive/40 flex flex-col gap-3 rounded-xl border p-4 sm:flex-row">
			<Input type="password" placeholder="Password" bind:value={resetPw} class="sm:max-w-xs" />
			<Confirm title="Reset this node?" text="Your password and settings are removed; the blockchain stays." confirm="Reset" variant="destructive" danger disabled={!resetPw} onconfirm={reset}>Factory reset</Confirm>
		</div>
	</Section>
</Page>
