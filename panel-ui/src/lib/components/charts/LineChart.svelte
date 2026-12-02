<!--
  One series over time: a 2 px line on a 10 % wash, hairline grid, the latest value as an end dot.
  Hover (or arrow keys) moves a crosshair that snaps to the nearest sample; the tooltip shows the
  value and the time. Gaps (null values) break the line instead of bridging it.
-->
<script lang="ts">
	let {
		points: raw,
		format,
		label,
		min = undefined,
		max = undefined,
		height = 132
	}: {
		points: { t: number; v: number | null }[];
		format: (v: number) => string;
		label: string;
		min?: number;
		max?: number;
		height?: number;
	} = $props();

	let width = $state(0);

	// About one point per 3 px: neighbouring samples are averaged (a day of minute samples is
	// more detail than the chart has room for, and reads as noise).
	const points = $derived.by(() => {
		const per = Math.max(1, Math.ceil(raw.length / Math.max(1, (width - 46) / 3)));
		if (per === 1) return raw;
		const out: { t: number; v: number | null }[] = [];
		for (let i = 0; i < raw.length; i += per) {
			const chunk = raw.slice(i, i + per), vs = chunk.map((p) => p.v).filter((v): v is number => v != null);
			out.push({ t: chunk[chunk.length - 1].t, v: vs.length ? vs.reduce((a, b) => a + b, 0) / vs.length : null });
		}
		return out;
	});
	let hover = $state<number | null>(null);
	const PAD = { l: 36, r: 10, t: 10, b: 20 };

	const vals = $derived(points.map((p) => p.v).filter((v): v is number => v != null));
	const t0 = $derived(points.length ? points[0].t : 0);
	const t1 = $derived(points.length ? points[points.length - 1].t : 1);

	// Clean ticks: 3 gridlines on round numbers that cover the data.
	const ticks = $derived.by(() => {
		if (!vals.length) return [0, 1];
		let lo = min ?? Math.min(...vals), hi = max ?? Math.max(...vals);
		if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
		const raw = (hi - lo) / 2;
		const mag = 10 ** Math.floor(Math.log10(raw));
		const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
		const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step;
		const out: number[] = [];
		for (let v = a; v <= b + step / 2; v += step) out.push(+v.toFixed(6));
		return out;
	});
	const y0 = $derived(ticks[0]);
	const y1 = $derived(ticks[ticks.length - 1]);
	const iw = $derived(Math.max(1, width - PAD.l - PAD.r));
	const ih = $derived(height - PAD.t - PAD.b);
	const x = (t: number) => PAD.l + ((t - t0) / Math.max(1, t1 - t0)) * iw;
	const y = (v: number) => PAD.t + ih - ((v - y0) / Math.max(1e-9, y1 - y0)) * ih;

	// Runs of consecutive non-null samples, one path each.
	const runs = $derived.by(() => {
		const out: { t: number; v: number }[][] = [];
		let cur: { t: number; v: number }[] = [];
		for (const p of points) {
			if (p.v == null) { if (cur.length) out.push(cur); cur = []; }
			else cur.push({ t: p.t, v: p.v });
		}
		if (cur.length) out.push(cur);
		return out;
	});
	const line = (r: { t: number; v: number }[]) => r.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join('');
	const area = (r: { t: number; v: number }[]) =>
		`${line(r)}L${x(r[r.length - 1].t).toFixed(1)},${PAD.t + ih}L${x(r[0].t).toFixed(1)},${PAD.t + ih}Z`;

	const last = $derived.by(() => {
		for (let i = points.length - 1; i >= 0; i--) if (points[i].v != null) return i;
		return -1;
	});
	const hours = $derived(Math.round((t1 - t0) / 3600));
	const clock = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

	function nearest(px: number) {
		if (!points.length) return null;
		const t = t0 + ((px - PAD.l) / iw) * (t1 - t0);
		let lo = 0, hi = points.length - 1;
		while (hi - lo > 1) { const m = (lo + hi) >> 1; if (points[m].t < t) lo = m; else hi = m; }
		return Math.abs(points[lo].t - t) <= Math.abs(points[hi].t - t) ? lo : hi;
	}
	function move(e: PointerEvent) {
		const r = (e.currentTarget as SVGElement).getBoundingClientRect();
		hover = nearest(e.clientX - r.left);
	}
	function key(e: KeyboardEvent) {
		if (!points.length) return;
		const step = Math.max(1, Math.round(points.length / 48)); // half an hour on a day of samples
		if (e.key === 'ArrowLeft') hover = Math.max(0, (hover ?? last) - step);
		else if (e.key === 'ArrowRight') hover = Math.min(points.length - 1, (hover ?? last) + step);
		else if (e.key === 'Escape') hover = null;
		else return;
		e.preventDefault();
	}
	const hp = $derived(hover != null ? points[hover] : null);
</script>

<div class="relative w-full" bind:clientWidth={width}>
	{#if width > 0}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions (role="application": a chart read with the arrow keys) -->
		<svg
			{width}
			{height}
			role="application"
			aria-roledescription="chart"
			aria-label="{label}, last {hours} hours{last >= 0 ? `, now ${format(points[last].v as number)}` : ''}. Use the arrow keys to read values."
			tabindex="0"
			class="block touch-none outline-none focus-visible:ring-ring/50 rounded-md focus-visible:ring-2"
			onpointermove={move}
			onpointerdown={move}
			onpointerleave={() => (hover = null)}
			onkeydown={key}
			onblur={() => (hover = null)}
		>
			{#each ticks as v (v)}
				<line x1={PAD.l} x2={PAD.l + iw} y1={y(v)} y2={y(v)} stroke="var(--border)" stroke-width="1" shape-rendering="crispEdges" />
				<text x={PAD.l - 6} y={y(v)} dy="0.32em" text-anchor="end" class="fill-muted-foreground font-mono text-[10px] tabular-nums">{format(v)}</text>
			{/each}
			<text x={PAD.l} y={height - 4} class="fill-muted-foreground text-[10px]">{hours} h ago</text>
			<text x={PAD.l + iw} y={height - 4} text-anchor="end" class="fill-muted-foreground text-[10px]">now</text>

			{#each runs as r, i (i)}
				<path d={area(r)} fill="var(--primary)" fill-opacity="0.1" />
				<path d={line(r)} fill="none" stroke="var(--primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
			{/each}

			{#if hp && hp.v != null}
				<line x1={x(hp.t)} x2={x(hp.t)} y1={PAD.t} y2={PAD.t + ih} stroke="var(--muted-foreground)" stroke-width="1" shape-rendering="crispEdges" />
				<circle cx={x(hp.t)} cy={y(hp.v)} r="4" fill="var(--primary)" stroke="var(--background)" stroke-width="2" />
			{:else if last >= 0}
				<circle cx={x(points[last].t)} cy={y(points[last].v as number)} r="4" fill="var(--primary)" stroke="var(--background)" stroke-width="2" />
			{/if}
		</svg>
		{#if hp}
			{@const px = x(hp.t)}
			<div
				class="bg-popover text-popover-foreground border-border pointer-events-none absolute top-0 z-10 flex flex-col rounded-md border px-2.5 py-1.5 text-xs shadow-md"
				style="left: {px}px; transform: translateX({px > width / 2 ? 'calc(-100% - 10px)' : '10px'})"
			>
				<span class="text-title font-mono">{hp.v != null ? format(hp.v) : 'no data'}</span>
				<span class="text-muted-foreground">{clock(hp.t)}</span>
			</div>
		{/if}
	{/if}
</div>
