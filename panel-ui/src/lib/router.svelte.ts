// Hash routes (#/node, #/connect …), so the panel works as plain static files.
export const ROUTES = ['node', 'connect', 'settings', 'system', 'logs'] as const;
export type Route = (typeof ROUTES)[number];

const read = (): Route => {
	const h = location.hash.replace(/^#\/?/, '') as Route;
	return ROUTES.includes(h) ? h : 'node';
};

class Router {
	route = $state<Route>(read());
	constructor() {
		window.addEventListener('hashchange', () => (this.route = read()));
	}
}

export const router = new Router();
