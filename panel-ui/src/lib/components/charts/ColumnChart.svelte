<!--
  Columns from one baseline: at most 24 px wide with a 2 px gap, 4 px rounded tops, square at the
  baseline. An optional reference line (a solid hairline, labelled) marks the expected value.
  Each column is its own hover/focus target with a tooltip.
-->
<script lang="ts">
	let {
		bars,
		format,
		label,
		reference = undefined,
		referenceLabel = '',
		height = 132
	}: {
		bars: { label: string; v: number | null }[];
		format: (v: number) => string;
		label: string;
		reference?: number;
		referenceLabel?: string;
		height?: number;
	} = $props();

	let width = $state(0);
	let hover = $state<number | null>(null);
	const PAD = { l: 36, r: 10, t: 10, b: 20 };

	const top = $derived.by(() => {
		const hi = Math.max(reference ?? 0, ...bars.map((b) => b.v ?? 0), 1);
		const mag = 10 ** Math.floor(Math.log10(hi / 2));
		const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s * 2 >= hi) ?? hi / 2;
		return step * 2;
	});
	const ticks = $derived([0, top / 2, top]);
	// The axis has room for five characters: 400,000 reads 400k.
	const tick = (v: number) => (top >= 10_000 && v ? `${+(v / 1000).toFixed(1)}k` : format(v));
	const iw = $derived(Math.max(1, width - PAD.l - PAD.r));
	const ih = $derived(height - PAD.t - PAD.b);
	const slot = $derived(iw / Math.max(1, bars.length));
	const bw = $derived(Math.max(2, Math.min(24, slot - 2)));
	const y = (v: number) => PAD.t + ih - (v / top) * ih;
	const cx = (i: number) => PAD.l + slot * i + slot / 2;

	// A column with a 4 px rounded top and a square foot.
	function col(i: number, v: number) {
		const x0 = cx(i) - bw / 2, y0 = y(v), base = PAD.t + ih;
		const r = Math.min(4, bw / 2, Math.max(0, base - y0));
		return `M${x0},${base}V${y0 + r}Q${x0},${y0} ${x0 + r},${y0}H${x0 + bw - r}Q${x0 + bw},${y0} ${x0 + bw},${y0 + r}V${base}Z`;
	}
	function key(e: KeyboardEvent) {
		if (!bars.length) return;
		if (e.key === 'ArrowLeft') hover = Math.max(0, (hover ?? bars.length) - 1);
		else if (e.key === 'ArrowRight') hover = Math.min(bars.length - 1, (hover ?? -1) + 1);
		else if (e.key === 'Escape') hover = null;
		else return;
		e.preventDefault();
	}
	const hb = $derived(hover != null ? bars[hover] : null);
</script>

<div class="relative w-full" bind:clientWidth={width}>
	{#if width > 0}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions (role="application": a chart read with the arrow keys) -->
		<svg
			{width}
			{height}
			role="application"
			aria-roledescription="chart"
			aria-label="{label}. Use the arrow keys to read each column."
			tabindex="0"
			class="block touch-none outline-none focus-visible:ring-ring/50 rounded-md focus-visible:ring-2"
			onkeydown={key}
			onblur={() => (hover = null)}
			onpointerleave={() => (hover = null)}
		>
			{#each ticks as v (v)}
				<line x1={PAD.l} x2={PAD.l + iw} y1={y(v)} y2={y(v)} stroke="var(--border)" stroke-width="1" shape-rendering="crispEdges" />
				<text x={PAD.l - 6} y={y(v)} dy="0.32em" text-anchor="end" class="fill-muted-foreground font-mono text-[10px] tabular-nums">{tick(v)}</text>
			{/each}
			{#if bars.length}
				<text x={PAD.l} y={height - 4} class="fill-muted-foreground text-[10px]">{bars[0].label}</text>
				<text x={PAD.l + iw} y={height - 4} text-anchor="end" class="fill-muted-foreground text-[10px]">now</text>
			{/if}

			{#each bars as b, i (i)}
				{#if b.v}
					<path d={col(i, b.v)} fill="var(--primary)" fill-opacity={hover == null || hover === i ? 1 : 0.45} />
				{/if}
				<!-- the hit target: the whole slot, taller than the column -->
				<rect
					x={PAD.l + slot * i}
					y={PAD.t}
					width={slot}
					height={ih}
					fill="transparent"
					role="presentation"
					onpointerenter={() => (hover = i)}
					onpointerdown={() => (hover = i)}
				/>
			{/each}

			{#if reference != null}
				<line x1={PAD.l} x2={PAD.l + iw} y1={y(reference)} y2={y(reference)} stroke="var(--muted-foreground)" stroke-width="1" shape-rendering="crispEdges" pointer-events="none" />
				{#if referenceLabel}
					<text x={PAD.l + iw} y={y(reference) - 4} text-anchor="end" class="fill-muted-foreground text-[10px]" pointer-events="none">{referenceLabel}</text>
				{/if}
			{/if}
		</svg>
		{#if hb && hover != null}
			{@const px = cx(hover)}
			<div
				class="bg-popover text-popover-foreground border-border pointer-events-none absolute top-0 z-10 flex flex-col rounded-md border px-2.5 py-1.5 text-xs shadow-md"
				style="left: {px}px; transform: translateX({px > width / 2 ? 'calc(-100% - 14px)' : '14px'})"
			>
				<span class="text-title font-mono">{hb.v != null ? format(hb.v) : 'no data'}</span>
				<span class="text-muted-foreground">{hb.label}</span>
			</div>
		{/if}
	{/if}
</div>
