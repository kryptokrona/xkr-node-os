<!-- First start: choose the panel password (twice). -->
<script lang="ts">
	import { fade } from 'svelte/transition';
	import Shell from '$lib/components/auth/Shell.svelte';
	import Field from '$lib/components/auth/Field.svelte';
	import { api } from '$lib/api.js';

	let { unit, ondone }: { unit: string; ondone: () => void } = $props();

	let step = $state<'password' | 'repeat'>('password');
	let password = $state('');
	let repeat = $state('');
	let error = $state('');
	let busy = $state(false);
	let shake = $state(false);

	function fail(msg: string) {
		error = msg;
		shake = true;
		setTimeout(() => (shake = false), 400);
	}

	async function finish() {
		if (repeat !== password) {
			repeat = '';
			return fail('The passwords are not the same.');
		}
		busy = true;
		try {
			await api.setup(password);
			ondone();
		} catch (e) {
			fail(String((e as Error).message));
		} finally {
			busy = false;
		}
	}

	const text = {
		password: ['Welcome', 'Your node is running and already holds the whole Kryptokrona blockchain. Choose a password to protect this page (at least 10 characters).'],
		repeat: ['Once more', 'Type the same password again.']
	};
</script>

<Shell {unit}>
	{#key step}
		<div class="flex flex-col items-center gap-2" in:fade={{ duration: 150 }}>
			<h1 class="text-2xl">{text[step][0]}</h1>
			<p class="text-muted-foreground text-sm">{text[step][1]}</p>
		</div>
		{#if step === 'password'}
			<Field bind:value={password} type="password" placeholder="New password" ready={password.length >= 10} {shake}
				onsubmit={() => ((error = ''), (step = 'repeat'))} />
		{:else}
			<Field bind:value={repeat} type="password" placeholder="Repeat password" ready={repeat.length >= 10} {busy} {shake}
				onsubmit={finish} />
		{/if}
	{/key}
	<p class="text-destructive min-h-5 text-sm" role="alert">{error}</p>
	<div class="flex gap-2">
		{#each ['password', 'repeat'] as s}
			<span class="h-1 w-6 rounded-full {s === step ? 'bg-primary' : 'bg-muted'}"></span>
		{/each}
	</div>
	{#if step === 'repeat'}
		<button class="text-muted-foreground hover:text-foreground text-xs" onclick={() => ((step = 'password'), (repeat = ''), (error = ''))}>Back</button>
	{/if}
</Shell>
