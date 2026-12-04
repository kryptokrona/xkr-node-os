// The node's status, fetched every 5 s while logged in.
import { api, type Status } from './api.js';

class Live {
	status = $state<Status | null>(null);
	unreachable = $state(false);
	/** the time in seconds, ticking every second, so "2m 14s ago" counts between status fetches */
	now = $state(Date.now() / 1000);
	#clock = setInterval(() => (this.now = Date.now() / 1000), 1000);
	#timer: ReturnType<typeof setTimeout> | undefined;

	async refresh() {
		try {
			this.status = await api.status();
			this.unreachable = false;
		} catch {
			this.unreachable = true;
		}
	}

	start() {
		this.stop();
		const tick = async () => {
			await this.refresh();
			this.#timer = setTimeout(tick, 5000);
		};
		tick();
	}

	stop() {
		clearTimeout(this.#timer);
	}

	// ok / warn / bad and a short text, used by the rail dot, the header badge and the overview.
	get health(): { state: 'ok' | 'warn' | 'bad' | 'off'; label: string } {
		const n = this.status?.node;
		if (this.unreachable) return { state: 'bad', label: 'Panel unreachable' };
		if (!n) return { state: 'off', label: 'Loading' };
		const b = this.status?.bootstrap;
		if (b && b.state !== 'failed') return { state: 'warn', label: b.state === 'downloading' ? 'Downloading the blockchain' : 'Checking the blockchain' };
		if (n.work) return { state: 'warn', label: n.work.kind === 'packing' ? 'Packing the blockchain' : 'Checking the blockchain' };
		if (n.error) return { state: 'warn', label: 'Node is starting' };
		if (n.state?.mismatch) return { state: 'bad', label: 'Database check failed' };
		if (n.synced) return n.peers?.total ? { state: 'ok', label: 'In sync' } : { state: 'warn', label: 'In sync, no peers' };
		return { state: 'warn', label: `Catching up ${(Math.floor((n.sync_progress || 0) * 1000) / 10).toFixed(1)} %` };
	}
}

export const live = new Live();
