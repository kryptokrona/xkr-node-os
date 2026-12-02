<script lang="ts">
	import Shell from '$lib/components/auth/Shell.svelte';
	import Field from '$lib/components/auth/Field.svelte';
	import { api } from '$lib/api.js';

	let { unit, ondone }: { unit: string; ondone: () => void } = $props();
	let password = $state('');
	let error = $state('');
	let busy = $state(false);
	let shake = $state(false);

	async function login() {
		busy = true;
		try {
			await api.login(password);
			ondone();
		} catch (e) {
			error = String((e as Error).message);
			password = '';
			shake = true;
			setTimeout(() => (shake = false), 400);
		} finally {
			busy = false;
		}
	}
</script>

<Shell {unit}>
	<div class="flex flex-col items-center gap-2">
		<h1 class="text-2xl">Welcome back</h1>
		<p class="text-muted-foreground text-sm">Type your password to open the node panel.</p>
	</div>
	<Field bind:value={password} type="password" placeholder="Password" ready={password.length > 0} {busy} {shake} onsubmit={login} />
	<p class="text-destructive min-h-5 text-sm" role="alert">{error}</p>
	{#snippet foot()}
		<p class="mx-auto max-w-md">Forgot it? Take out the microSD card, put an empty file named <code class="font-mono">RESET</code>
			on its small <code class="font-mono">XKRCONF</code> drive and boot again. You then choose a new password, and the blockchain is kept.</p>
	{/snippet}
</Shell>
