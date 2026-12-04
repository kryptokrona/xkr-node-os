<script lang="ts">
	import { toast } from 'svelte-sonner';
	import RotateCw from '@lucide/svelte/icons/rotate-cw';
	import Wallet from '@lucide/svelte/icons/wallet';
	import MessagesSquare from '@lucide/svelte/icons/messages-square';
	import Waypoints from '@lucide/svelte/icons/waypoints';
	import Pickaxe from '@lucide/svelte/icons/pickaxe';
	import Thermometer from '@lucide/svelte/icons/thermometer';
	import MemoryStick from '@lucide/svelte/icons/memory-stick';
	import HardDrive from '@lucide/svelte/icons/hard-drive';
	import ChevronRight from '@lucide/svelte/icons/chevron-right';
	import { Progress } from '$lib/components/ui/progress/index.js';
	import Page from '$lib/components/Page.svelte';
	import Rows from '$lib/components/Rows.svelte';
	import Section from '$lib/components/Section.svelte';
	import Confirm from '$lib/components/Confirm.svelte';
	import Dot from '$lib/components/Dot.svelte';
	import LineChart from '$lib/components/charts/LineChart.svelte';
	import ColumnChart from '$lib/components/charts/ColumnChart.svelte';
	import { api, type History } from '$lib/api.js';
	import { live } from '$lib/live.svelte.js';
	import { int, bytes, duration, roughly, ago, percent, local, hashrate, minerState, workTitle } from '$lib/format.js';

	const s = $derived(live.status);
	const n = $derived(s?.node);
	const sys = $derived(s?.system);
	const h = $derived(live.health);
	const plural = (k: number | undefined, one: string, many: string) => `${int(k ?? 0)} ${(k ?? 0) === 1 ? one : many}`;

	// The headline: what the owner needs to know, in one sentence and one line under it.
	const boot = $derived(live.status?.bootstrap ?? null);
	const headline = $derived.by(() => {
		if (live.unreachable) return { title: 'Can’t reach your node', text: 'Check that it has power and is on your network.' };
		if (!n) return { title: 'Loading…', text: '' };
		if (boot && boot.state !== 'failed') {
			if (boot.state === 'downloading' && boot.total) {
				const left = boot.speed ? (boot.total - (boot.bytes ?? 0)) / boot.speed : null;
				return {
					title: `Downloading the blockchain: ${percent((boot.bytes ?? 0) / boot.total, 0)}`,
					text: `${bytes(boot.bytes ?? 0)} of ${bytes(boot.total)} from ${boot.source}${left != null ? `, about ${duration(left)} left` : ''}. Much faster than syncing it block by block.`
				};
			}
			if (boot.state === 'checking' || boot.state === 'verifying')
				return { title: 'Checking the downloaded blockchain', text: 'Making sure it is complete and genuine before the node uses it. This takes a few minutes.' };
			return { title: 'Getting the blockchain', text: `Asking ${boot.source} for a copy.` };
		}
		if (n.state?.mismatch)
			return { title: 'The blockchain data needs attention', text: 'It does not match what the node expects. Restart the node; if this stays, look at the Log.' };
		if (n.error) {
			const w = n.work, t = w?.seconds ?? 0, so = t >= 90 ? ` It has taken ${roughly(t)} so far.` : '';
			const left = w?.percent && w.percent >= 5 && w.percent < 99 && t >= 30 ? ` About ${roughly((t / w.percent) * (120 - w.percent))} left.` : '';
			const step = ['', 'Step 1 of 3: reading all of it.', 'Step 2 of 3: tidying the indexes.', 'Step 3 of 3: making the file smaller.'][w?.part ?? 0];
			const text =
				w?.kind === 'restarting' ? 'The node is closing its database. This can take up to two minutes.'
				: w?.kind === 'checking' ? `The node did not stop cleanly last time, so it checks its data first.${w.percent === 99 ? ' Almost done.' : left} Leave it on.`
				: w?.kind === 'packing' ? `${step}${so} This happens once, after the first sync, and saves space. Leave the node on; wallets can use it again afterwards.`.trim()
				: w?.kind === 'running' ? 'The node is running but busy. If this lasts, it restarts by itself.'
				: t >= 90 ? `The node is opening its database.${so} That is longer than usual, but it can happen. Leave it on.`
				: 'The node is opening its database. This usually takes less than a minute, but sometimes much longer. Leave it on.';
			return { title: workTitle(w), text };
		}
		if (n.synced && !n.peers?.total) return { title: 'Up to date, looking for other nodes', text: 'It has no connections right now. Check the network cable or Wi-Fi.' };
		if (n.synced) return { title: 'Your node is running', text: `Up to date with the Kryptokrona network. The last block arrived ${ago(n.top_block_timestamp, live.now)}.` };
		const left = Math.max(0, (n.network_height ?? 0) - (n.height ?? 0));
		const todo = `${int(left)} blocks to go`;
		return {
			title: `Syncing the blockchain: ${percent(n.sync_progress ?? 0)}`,
			text:
				!n.download?.active ? `${todo}. Waiting for other nodes to send them.`
				: n.sync_left != null ? `${todo}, about ${roughly(n.sync_left)} left.`
				: `${todo}. Working out how long it will take.`
		};
	});

	const temp = $derived.by(() => {
		const t = sys?.temp_c;
		if (t == null) return null;
		return { value: `${Math.round(t)} °C`, word: t >= 75 ? 'Hot' : t >= 60 ? 'Warm' : 'Cool', level: t >= 75 ? 'bad' : t >= 60 ? 'warn' : 'ok' } as const;
	});
	const mem = $derived(sys?.mem_total ? (sys.mem_total - sys.mem_avail) / sys.mem_total : null);
	const disk = $derived(sys?.disk ? (sys.disk.total - sys.disk.free) / sys.disk.total : null);

	const services = $derived.by(() => {
		const st = s?.settings;
		const list = [
			{
				icon: Wallet,
				title: 'Wallets',
				on: !n?.error,
				text: n?.error ? 'Wallets can’t connect until the node is ready.' : st?.mode === 'private' ? 'Private: only wallets you give an invite can connect.' : 'Public: any wallet can use your node.',
				href: '#/connect'
			},
			{
				icon: MessagesSquare,
				title: 'Hugin messages',
				on: !!n?.hugin,
				text: n?.error && st?.hugin ? 'On. Waits until the node is ready.' : n?.hugin ? `Passing on messages for Hugin apps · ${plural(n.hugin.clients, 'app', 'apps')} connected` : 'Off. Turn it on in Settings to help Hugin apps.',
				href: '#/settings'
			},
			{
				icon: Waypoints,
				title: 'p2pool',
				on: !!n?.p2pool,
				text: n?.p2pool
					? n.p2pool.state === 'running'
						? `Mining pool running · ${plural(miners, 'miner', 'miners')} connected`
						: 'Starts once the node is up to date.'
					: n?.error && st?.p2pool ? 'On. Waits until the node is ready.' : 'Off.',
				href: '#/settings'
			}
		];
		if (s?.miner)
			list.push({
				icon: Pickaxe,
				title: 'Mining',
				on: true,
				text: s.miner.state === 'mining' ? `Mining with spare power · ${hashrate(s.miner.hashrate)}` : `Mining ${minerState(s.miner)}`,
				href: '#/settings'
			});
		return list;
	});

	// Graphs: the panel keeps one sample a minute for 24 hours; fetch it once a minute.
	let history = $state<History | null>(null);
	$effect(() => {
		const load = () => api.history().then((h) => (history = h)).catch(() => {});
		load();
		const id = setInterval(load, 60_000);
		return () => clearInterval(id);
	});
	const pts = $derived(history?.points ?? []);
	const enough = $derived(pts.length >= 3);
	// The node's own Hugin relay logs in to the pool too; it isn't a miner.
	const miners = $derived(Math.max(0, (n?.p2pool?.stratum_miners ?? 0) - (n?.hugin?.p2pool?.connected ? 1 : 0)));
	const series = (k: 'peers' | 'temp' | 'hugin' | 'mem') => pts.map((p) => ({ t: p.t, v: p[k] ?? null }));
	const hasHugin = $derived(pts.some((p) => p.hugin != null));

	// One entry per hour, oldest first, ending now: blocks the node added, and averages for the table.
	const hourly = $derived.by(() => {
		if (!enough) return [];
		const now = pts[pts.length - 1].t, first = pts[0].t;
		const out: { label: string; start: number; blocks: number | null; peers: number | null; temp: number | null }[] = [];
		const heightAt = (t: number) => {
			let h: number | undefined;
			for (const p of pts) { if (p.t > t) break; if (p.height != null) h = p.height; }
			return h;
		};
		const avg = (a: (number | null | undefined)[]) => {
			const v = a.filter((x): x is number => x != null);
			return v.length ? v.reduce((x, y) => x + y, 0) / v.length : null;
		};
		const n = Math.min(24, Math.ceil((now - first) / 3600));
		for (let i = n; i >= 1; i--) {
			const end = now - (i - 1) * 3600, start = end - 3600;
			const a = heightAt(start), b = heightAt(end);
			const inside = pts.filter((p) => p.t > start && p.t <= end);
			const clock = new Date(start * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
			out.push({
				label: i === n ? `${n} h ago` : clock,
				start,
				blocks: a != null && b != null && start >= first ? Math.max(0, b - a) : null,
				peers: avg(inside.map((p) => p.peers)),
				temp: avg(inside.map((p) => p.temp))
			});
		}
		return out;
	});
	const nowOf = (k: 'peers' | 'temp' | 'hugin') => {
		for (let i = pts.length - 1; i >= 0; i--) if (pts[i][k] != null) return pts[i][k] as number;
		return null;
	};
	const hourLabel = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

	async function restart() {
		try {
			await api.action('restart-node');
			toast.success('Node restarting');
		} catch (e) {
			toast.error(String((e as Error).message));
		}
		live.refresh();
	}
</script>

{#snippet meter(Icon: typeof Thermometer, label: string, value: string, sub: string, frac: number | null, level: 'ok' | 'warn' | 'bad' = 'ok')}
	<div class="bg-card border-border flex min-w-0 flex-col gap-2 rounded-xl border px-4 py-3">
		<div class="text-muted-foreground flex items-center gap-2 text-xs"><Icon class="size-3.5" />{label}</div>
		<div class="flex items-baseline justify-between gap-2">
			<span class="text-title font-mono text-lg">{value}</span>
			<span class="truncate text-xs {level === 'bad' ? 'text-destructive' : level === 'warn' ? 'text-warning' : 'text-muted-foreground'}">{sub}</span>
		</div>
		{#if frac != null}
			<div class="bg-muted h-1 overflow-hidden rounded-full">
				<div class="h-full rounded-full {level === 'bad' ? 'bg-destructive' : level === 'warn' ? 'bg-warning' : 'bg-primary'}" style="width: {Math.min(100, Math.max(2, frac * 100))}%"></div>
			</div>
		{/if}
	</div>
{/snippet}

{#snippet chartCard(title: string, value: string, text: string, body: import('svelte').Snippet)}
	<div class="bg-card border-border flex min-w-0 flex-col gap-2 rounded-xl border px-4 pt-3 pb-2">
		<div class="flex items-baseline justify-between gap-3">
			<span class="text-title text-sm">{title}</span>
			<span class="text-title font-mono text-sm">{value}</span>
		</div>
		<p class="text-muted-foreground -mt-1 text-xs">{text}</p>
		{@render body()}
	</div>
{/snippet}

<Page title="Node">
	{#snippet actions()}
		<Confirm title="Restart the node?" text="It is back within a minute." confirm="Restart" variant="ghost" onconfirm={restart}>
			<RotateCw /><span class="sr-only">Restart node</span>
		</Confirm>
	{/snippet}

	<!-- How the node is doing, in words -->
	<section class="bg-card border-border flex min-w-0 flex-col gap-3 rounded-xl border p-5">
		<div class="flex items-center gap-2.5">
			<Dot state={h.state} pulse={h.state === 'warn'} />
			<h2 class="text-title text-lg">{headline.title}</h2>
		</div>
		{#if headline.text}<p class="text-muted-foreground text-sm">{headline.text}</p>{/if}
		{#if boot?.state === 'downloading' && boot.total}
			<div class="flex flex-col gap-1.5">
				<Progress value={((boot.bytes ?? 0) / boot.total) * 100} max={100} class="h-1.5" />
				<span class="text-muted-foreground font-mono text-xs">{percent((boot.bytes ?? 0) / boot.total, 1)}{boot.speed ? ` · ${bytes(boot.speed)}/s` : ''}</span>
			</div>
		{:else if boot?.state === 'failed'}
			<p class="text-warning text-xs">Fetching the blockchain did not work ({boot.reason}), so the node syncs it from the network instead. That takes longer.</p>
		{/if}
		{#if n?.work?.percent != null}<Progress value={n.work.percent} max={100} class="h-1.5" />{/if}
		{#if n && !n.error && !n.synced && !(boot && boot.state !== 'failed')}
			<div class="flex flex-col gap-1.5">
				<Progress value={(n.sync_progress ?? 0) * 100} max={100} class="h-1.5" />
			</div>
		{/if}
		{#if n && !n.error}
			<div class="text-muted-foreground flex flex-wrap gap-x-5 gap-y-1 text-xs">
				<span>{plural(n.peers?.total, 'connection', 'connections')} to other nodes</span>
				{#if n.uptime != null}<span>Running for {duration(n.uptime)}</span>{/if}
			</div>
		{/if}
	</section>

	<!-- What it does for the owner and the network -->
	<Section title="What your node does">
		<div class="grid gap-3 sm:grid-cols-2">
			{#each services as svc (svc.title)}
				<a
					href={svc.href}
					class="bg-card border-border hover:bg-accent group flex min-w-0 items-start gap-3 rounded-xl border px-4 py-3 transition-colors"
				>
					<svc.icon class="mt-0.5 size-4 shrink-0 {svc.on ? 'text-primary' : 'text-muted-foreground'}" />
					<div class="flex min-w-0 flex-1 flex-col gap-0.5">
						<span class="text-title text-sm">{svc.title}</span>
						<span class="text-muted-foreground text-xs">{svc.text}</span>
					</div>
					<ChevronRight class="text-muted-foreground mt-0.5 size-4 shrink-0 opacity-0 transition-opacity group-hover:opacity-100" />
				</a>
			{/each}
		</div>
	</Section>

	<!-- The last 24 hours -->

	<Section title="Last 24 hours">
		{#if !enough}
			<p class="bg-card border-border text-muted-foreground rounded-xl border px-4 py-6 text-center text-sm">
				The graphs fill in while the node runs: one point a minute, the first ones within a few minutes.
			</p>
		{:else}
			<div class="grid gap-3 lg:grid-cols-2">
				{#snippet blocksChart()}
					<ColumnChart
						label="Blocks added per hour"
						bars={hourly.map((h) => ({ label: h.label, v: h.blocks }))}
						format={(v) => int(v)}
						reference={40}
					/>
				{/snippet}
				{@render chartCard('Blocks per hour', hourly.length ? int(hourly[hourly.length - 1].blocks ?? 0) : '–', 'New blocks your node received and checked. The line is the normal pace: about 40 an hour, one every 90 seconds.', blocksChart)}

				{#snippet peersChart()}
					<LineChart label="Connections to other nodes" points={series('peers')} format={(v) => int(v)} min={0} />
				{/snippet}
				{@render chartCard('Connections', int(nowOf('peers')), 'Other nodes yours talks to. More is sturdier; it changes all the time.', peersChart)}

				{#snippet tempChart()}
					<LineChart label="Temperature" points={series('temp')} format={(v) => `${Math.round(v)} °C`} />
				{/snippet}
				{@render chartCard('Temperature', nowOf('temp') != null ? `${Math.round(nowOf('temp') as number)} °C` : '–', 'Below 60 °C is cool. The board slows itself down above about 80 °C.', tempChart)}

				{#if hasHugin}
					{#snippet huginChart()}
						<LineChart label="Hugin apps connected" points={series('hugin')} format={(v) => int(v)} min={0} />
					{/snippet}
					{@render chartCard('Hugin apps', int(nowOf('hugin')), 'Hugin messaging apps using your node to send and receive.', huginChart)}
				{:else}
					{#snippet memChart()}
						<LineChart label="Memory in use" points={series('mem')} format={(v) => percent(v, 0)} min={0} max={1} />
					{/snippet}
					{@render chartCard('Memory', mem != null ? percent(mem, 0) : '–', 'How much of the memory is in use.', memChart)}
				{/if}
			</div>
			<details class="group">
				<summary class="text-muted-foreground hover:text-foreground flex cursor-pointer list-none items-center gap-1.5 text-xs select-none">
					<ChevronRight class="size-3.5 transition-transform group-open:rotate-90" />Show as a table
				</summary>
				<div class="border-border mt-2 overflow-x-auto rounded-xl border">
					<table class="w-full text-xs">
						<thead class="text-muted-foreground">
							<tr class="border-border border-b">
								<th class="px-3 py-2 text-left font-normal">Hour from</th>
								<th class="px-3 py-2 text-right font-normal">Blocks</th>
								<th class="px-3 py-2 text-right font-normal">Connections (avg)</th>
								<th class="px-3 py-2 text-right font-normal">Temperature (avg)</th>
							</tr>
						</thead>
						<tbody class="font-mono tabular-nums">
							{#each [...hourly].reverse() as h (h.start)}
								<tr class="border-border border-b last:border-0">
									<td class="px-3 py-1.5">{hourLabel(h.start)}</td>
									<td class="px-3 py-1.5 text-right">{h.blocks ?? '–'}</td>
									<td class="px-3 py-1.5 text-right">{h.peers != null ? Math.round(h.peers) : '–'}</td>
									<td class="px-3 py-1.5 text-right">{h.temp != null ? `${h.temp.toFixed(1)} °C` : '–'}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</details>
		{/if}
	</Section>

	<!-- The device itself -->
	<Section title="Device">
		<div class="grid gap-3 sm:grid-cols-3">
			{@render meter(Thermometer, 'Temperature', temp?.value ?? '–', temp?.word ?? '', null, temp?.level ?? 'ok')}
			{@render meter(MemoryStick, 'Memory', mem != null ? percent(mem, 0) : '–', sys?.mem_total ? `${bytes(sys.mem_total - sys.mem_avail)} of ${bytes(sys.mem_total)}` : '', mem, (mem ?? 0) > 0.9 ? 'warn' : 'ok')}
			{@render meter(HardDrive, 'Storage', disk != null ? percent(disk, 0) : '–', sys?.disk ? `${bytes(sys.disk.free)} free` : '', disk, (disk ?? 0) > 0.9 ? 'bad' : (disk ?? 0) > 0.8 ? 'warn' : 'ok')}
		</div>
	</Section>

	<!-- For the curious: the raw figures -->
	<details class="group">
		<summary class="text-muted-foreground hover:text-foreground flex cursor-pointer list-none items-center gap-1.5 text-sm select-none">
			<ChevronRight class="size-4 transition-transform group-open:rotate-90" />Details
		</summary>
		<div class="mt-3">
			<Rows
				rows={[
					['Block height', n ? `${int(n.height)} of ${int(n.network_height)}` : null],
					['Connections', n?.peers ? `${n.peers.legacy_outgoing} out · ${n.peers.legacy_incoming} in · ${int(n.peers.hyper ?? 0)} Hyperswarm` : null],
					['Blockchain size', n?.db_size ? bytes(n.db_size) : null],
					['Device uptime', sys?.uptime != null ? duration(sys.uptime) : null],
					['Address', sys?.addresses?.join(', ') || local(s?.hostname)],
					['Software', n?.version ? `xkrd ${n.version} · image ${s?.image}` : null],
					['Unit', s?.unit]
				]}
			/>
		</div>
	</details>
</Page>
