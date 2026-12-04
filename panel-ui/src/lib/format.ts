export const int = (n: number | null | undefined) => (n == null ? '–' : Math.round(n).toLocaleString('en-US'));

/** 312.4 -> "312 H/s", 1520 -> "1.52 kH/s" */
export function hashrate(h: number | null | undefined) {
	if (h == null) return '–';
	return h >= 1000 ? `${(h / 1000).toFixed(2)} kH/s` : `${Math.round(h)} H/s`;
}

/** What the miner is doing, in words. */
export function minerState(m: { state: string; reason?: string } | null | undefined) {
	if (!m) return 'off';
	const why: Record<string, string> = {
		hot: 'paused: too warm, resumes when cooler',
		syncing: 'paused until the node is synchronized',
		p2pool: 'waiting for p2pool to start'
	};
	if (m.state === 'paused') return why[m.reason ?? ''] ?? 'paused';
	if (m.state === 'waiting') return m.reason || 'waiting for p2pool';
	if (m.state === 'error') return `stopped: ${m.reason || 'see Logs'}`;
	return m.state;
}

export function bytes(n: number | null | undefined) {
	if (n == null) return '–';
	const u = ['B', 'KB', 'MB', 'GB', 'TB'];
	let i = 0;
	while (n >= 1000 && i < u.length - 1) {
		n /= 1000;
		i++;
	}
	return `${n.toFixed(n < 10 && i ? 1 : 0)} ${u[i]}`;
}

export function duration(s: number | null | undefined) {
	if (s == null) return '–';
	s = Math.max(0, Math.round(s));
	const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
	if (d) return `${d}d ${h}h`;
	if (h) return `${h}h ${m}m`;
	if (m) return `${m}m ${s % 60}s`;
	return `${s}s`;
}

/** A rough time in words, for estimates: "25 minutes", "3½ hours", "2 days" */
export function roughly(s: number) {
	const m = s / 60, h = m / 60;
	if (m < 1.5) return 'a minute';
	if (m < 10) return `${Math.round(m)} minutes`;
	if (m < 57.5) return `${Math.round(m / 5) * 5} minutes`;
	if (h < 1.25) return 'an hour';
	if (h < 4.75) {
		const half = Math.round(h * 2);
		return `${Math.floor(half / 2)}${half % 2 ? '½' : ''} hours`;
	}
	if (h < 47.5) return `${Math.round(h)} hours`;
	return `${Math.round(h / 24)} days`;
}

export const ago = (ts: number | null | undefined, now = Date.now() / 1000) => (ts ? `${duration(now - ts)} ago` : '–');
// Rounded down, so 99.97 % reads 99.9 % rather than a finished-looking 100.0 %.
export const percent = (p: number | null | undefined, digits = 1) =>
	p == null ? '–' : `${(Math.floor(Math.min(1, p) * 100 * 10 ** digits) / 10 ** digits).toFixed(digits)} %`;

export const local = (host: string | undefined) => (!host ? 'xkr-node.local' : /\.local$/.test(host) ? host : `${host}.local`);

/** What the node is doing while it gives no figures, in a few words. */
export function workTitle(w: { kind: string | null; percent: number | null } | undefined) {
	if (w?.kind === 'restarting') return 'Restarting';
	if (w?.kind === 'checking') return `Checking the database${w.percent != null ? `: ${w.percent} %` : ''}`;
	if (w?.kind === 'packing') return 'Packing the database';
	if (w?.kind === 'running') return 'Not answering';
	return 'Starting';
}
