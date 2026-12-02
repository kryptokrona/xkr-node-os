<!-- A button that asks first, in a shadcn dialog. -->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import * as Dialog from '$lib/components/ui/dialog/index.js';
	import { Button, type ButtonVariant } from '$lib/components/ui/button/index.js';
	let {
		title,
		text,
		confirm = 'Continue',
		variant = 'outline',
		danger = false,
		disabled = false,
		onconfirm,
		children
	}: {
		title: string;
		text: string;
		confirm?: string;
		variant?: ButtonVariant;
		danger?: boolean;
		disabled?: boolean;
		onconfirm: () => unknown;
		children: Snippet;
	} = $props();
	let open = $state(false);
	let busy = $state(false);

	async function go() {
		busy = true;
		try {
			await onconfirm();
		} finally {
			busy = false;
			open = false;
		}
	}
</script>

<Dialog.Root bind:open>
	<Dialog.Trigger>
		{#snippet child({ props })}<Button {...props} {variant} size="sm" {disabled}>{@render children()}</Button>{/snippet}
	</Dialog.Trigger>
	<Dialog.Content class="sm:max-w-md">
		<Dialog.Header>
			<Dialog.Title>{title}</Dialog.Title>
			<Dialog.Description>{text}</Dialog.Description>
		</Dialog.Header>
		<Dialog.Footer>
			<Button variant="ghost" onclick={() => (open = false)}>Cancel</Button>
			<Button variant={danger ? 'destructive' : 'default'} onclick={go} disabled={busy}>{confirm}</Button>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
