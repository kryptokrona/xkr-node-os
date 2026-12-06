// The node panel's own API (server.py). POSTs carry X-XKR so another site cannot send them.
export class ApiError extends Error {
	constructor(public status: number, message: string, public data: any = {}) {
		super(message);
	}
}

let onUnauthorized: () => void = () => {};
export const setUnauthorizedHandler = (f: () => void) => (onUnauthorized = f);

async function call<T>(path: string, body?: unknown): Promise<T> {
	const r = await fetch(path, {
		method: body === undefined ? 'GET' : 'POST',
		credentials: 'same-origin',
		headers: body === undefined ? {} : { 'Content-Type': 'application/json', 'X-XKR': '1' },
		body: body === undefined ? undefined : JSON.stringify(body)
	});
	let data: any = {};
	try {
		data = await r.json();
	} catch {
		// empty or not JSON
	}
	if (r.status === 401 && path !== '/api/login') onUnauthorized();
	if (!r.ok) throw new ApiError(r.status, data.error || data.output || `${r.status} ${r.statusText}`, data);
	return data as T;
}

export type Settings = {
	mode: 'public' | 'private';
	hugin: boolean;
	p2pool: boolean | null;
	p2pool_default: boolean;
	hugin_payout: string;
	public_name: string;
	led_brightness: number;
	led_colour: string;
	auto_update: boolean;
	guide_done?: boolean;
	mining: boolean;
	mining_threads: number;
	mining_max_threads: number;
};

/** Mining with spare power into this node's p2pool: state from xkr-miner-guard, numbers from xkrd's p2pool. */
export type MinerInfo = {
	state: 'starting' | 'waiting' | 'mining' | 'paused' | 'error';
	reason?: string;
	temp_c?: number | null;
	/** this board's miner, its own measurement (updated every 10 s) */
	hashrate?: number | null;
	/** shares p2pool's stratum accepted from this board's miner since it started */
	accepted?: number;
	rejected?: number;
	/** p2pool-chain shares found by all miners on this node since xkrd started: the ones that pay */
	node_shares?: number;
	node_blocks?: number;
};

export type NodeInfo = {
	error?: string;
	sync_progress: number;
	synced: boolean;
	height: number;
	network_height: number;
	top_block_timestamp: number;
	download?: { active: boolean; blocks_per_second: number };
	/** seconds until the sync is done, from the last 15 minutes; null while there is too little to go by */
	sync_left?: number | null;
	peers?: { total: number; legacy_outgoing: number; legacy_incoming: number; hyper: number | null };
	/** the Hugin relay, null while it is off */
	hugin?: { clients?: number; messages?: number; nodes?: number; p2pool?: { connected?: boolean } } | null;
	/** the built-in p2pool, null while it is off */
	p2pool?: { state?: string; stratum_miners?: number; miners?: number; shares_found?: number; blocks_found?: number } | null;
	/** with `error`: what the node is busy with; `part` of 3 while packing, `percent` while checking */
	work?: { kind: 'restarting' | 'starting' | 'checking' | 'packing' | 'running' | null; part: number | null; percent: number | null; seconds: number | null };
	/** seconds since xkrd started */
	uptime?: number;
	/** bytes of the chain database */
	db_size?: number;
	version?: string;
	state?: { mismatch?: boolean };
};

/** One sample a minute for the last 24 hours, kept by the panel in memory (the Node page's graphs). */
export type HistoryPoint = { t: number; height?: number; peers?: number; hugin?: number | null; temp?: number; mem?: number };
export type History = { interval: number; points: HistoryPoint[] };

/** xkr-bootstrap: the chain being fetched from a bootstrap server (only on a card without one) */
export type BootstrapInfo = {
	state: 'starting' | 'downloading' | 'checking' | 'verifying' | 'failed';
	source?: string;
	height?: number;
	total?: number;
	bytes?: number;
	speed?: number;
	reason?: string | null;
};

export type Status = {
	node: NodeInfo;
	system: {
		temp_c: number | null;
		mem_total: number;
		mem_avail: number;
		disk?: { total: number; free: number };
		uptime: number;
		addresses: string[];
	};
	settings: Settings;
	miner: MinerInfo | null;
	bootstrap?: BootstrapInfo | null;
	unit: string;
	board: string;
	image: string;
	hostname: string;
};

export type UpdateInfo = {
	checked?: number | null;
	check_error?: string | null;
	current?: string;
	latest?: string;
	notes?: string;
	available?: boolean | null;
	failed?: string[];
	last_result?: string | null;
	reboot_required?: boolean;
	reboot_packages?: string[];
	auto_update?: boolean;
	/** node software: the panel, scripts and services (a signed package, like xkrd) */
	node_current?: string | null;
	node_latest?: string | null;
	node_available?: boolean | null;
	node_notes?: string | null;
	node_failed?: string[];
	/** "installing" while an update runs (the panel restarts during it) */
	node_state?: 'installing' | null;
};

export type State = {
	setup_needed: boolean;
	logged_in: boolean;
	unit: string;
	board: string;
	image: string;
	hostname: string;
};

export type Invite = { node?: { text: string; qr: string }; hugin?: { text: string; qr: string } };

export type SshInfo = {
	on?: boolean;
	keys?: number;
	type?: string;
	name?: string;
	fingerprint?: string;
	keep?: boolean; // SSH stays on even without the panel's key (install-existing)
	error?: string;
};

export const api = {
	state: () => call<State>('/api/state'),
	setup: (password: string) => call('/api/setup', { password }),
	login: (password: string) => call('/api/login', { password }),
	logout: () => call('/api/logout', {}),
	status: () => call<Status>('/api/status'),
	history: () => call<History>('/api/history'),
	invite: () => call<Invite>('/api/invite'),
	log: () => call<{ lines: string[] | string }>('/api/log'),
	update: () => call<UpdateInfo>('/api/update'),
	ssh: () => call<SshInfo>('/api/ssh'),
	settings: (s: Partial<Settings>) => call<{ ok: boolean; settings: Settings }>('/api/settings', s),
	password: (old: string, nw: string) => call('/api/password', { old, new: nw }),
	action: (action: string, extra: Record<string, unknown> = {}) =>
		call<{ ok?: boolean; output?: string; update?: UpdateInfo }>('/api/action', { action, ...extra })
};
